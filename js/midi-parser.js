function readVarLen(view, state) {
  let value = 0;
  while (state.offset < view.byteLength) {
    const b = view.getUint8(state.offset++);
    value = (value << 7) | (b & 0x7f);
    if ((b & 0x80) === 0) break;
  }
  return value;
}

function readAscii(view, offset, len) {
  let out = '';
  for (let i = 0; i < len && offset + i < view.byteLength; i++) {
    out += String.fromCharCode(view.getUint8(offset + i));
  }
  return out;
}

export function parseMidi(arrayBuffer, fallbackTitle = 'MIDI 樂譜') {
  const view = new DataView(arrayBuffer);
  if (view.byteLength < 14 || readAscii(view, 0, 4) !== 'MThd') {
    throw new Error('無效的 MIDI 檔案標頭');
  }

  const headerLen = view.getUint32(4, false);
  const numTracks = view.getUint16(10, false);
  const division = view.getUint16(12, false);
  if (division & 0x8000) {
    throw new Error('暫不支援 SMPTE 時間格式的 MIDI');
  }
  const ppq = division || 480;

  let offset = 8 + headerLen;
  let defaultBpm = 90;
  let beats = 4;
  let beatType = 4;
  let keyFifths = 0;
  let keyMode = 'major';
  let maxEndBeat = 0;
  const rawTracks = [];

  for (let t = 0; t < numTracks && offset + 8 <= view.byteLength; t++) {
    const chunkId = readAscii(view, offset, 4);
    const chunkLen = view.getUint32(offset + 4, false);
    const trackStart = offset + 8;
    const trackEnd = Math.min(view.byteLength, trackStart + chunkLen);
    offset = trackEnd;

    if (chunkId !== 'MTrk') continue;

    const state = { offset: trackStart };
    let tick = 0;
    let runningStatus = 0;
    let trackName = '';
    const activeNotes = new Map();
    const notes = [];

    while (state.offset < trackEnd) {
      const delta = readVarLen(view, state);
      tick += delta;
      if (state.offset >= trackEnd) break;

      let status = view.getUint8(state.offset);
      if (status < 0x80) {
        status = runningStatus;
      } else {
        state.offset++;
        if (status < 0xf0) runningStatus = status;
      }

      if (status === 0xff) {
        const metaType = view.getUint8(state.offset++);
        const len = readVarLen(view, state);
        if (metaType === 0x03 && !trackName) {
          trackName = readAscii(view, state.offset, len).trim();
        } else if (metaType === 0x51 && len === 3) {
          const us =
            (view.getUint8(state.offset) << 16) |
            (view.getUint8(state.offset + 1) << 8) |
            view.getUint8(state.offset + 2);
          if (us > 0) defaultBpm = Math.round(60000000 / us);
        } else if (metaType === 0x58 && len >= 2) {
          beats = view.getUint8(state.offset) || 4;
          beatType = 1 << (view.getUint8(state.offset + 1) || 2);
        } else if (metaType === 0x59 && len === 2) {
          keyFifths = view.getInt8(state.offset);
          keyMode = view.getUint8(state.offset + 1) === 1 ? 'minor' : 'major';
        }
        state.offset += len;
        continue;
      }

      if (status === 0xf0 || status === 0xf7) {
        const len = readVarLen(view, state);
        state.offset += len;
        continue;
      }

      const type = status & 0xf0;
      const ch = status & 0x0f;
      if (type === 0xc0 || type === 0xd0) {
        state.offset += 1;
        continue;
      }

      const d1 = view.getUint8(state.offset++);
      const d2 = view.getUint8(state.offset++);

      if (type === 0x90 && d2 > 0) {
        if (ch === 9) continue; // skip percussion channel for singing guide
        const key = `${ch}:${d1}`;
        activeNotes.set(key, {
          midi: d1,
          startBeat: tick / ppq,
          velocity: Math.max(0.25, d2 / 127),
        });
      } else if (type === 0x80 || (type === 0x90 && d2 === 0)) {
        const key = `${ch}:${d1}`;
        const open = activeNotes.get(key);
        if (open) {
          activeNotes.delete(key);
          const endBeat = tick / ppq;
          const durationBeats = Math.max(0.08, endBeat - open.startBeat);
          notes.push({
            midi: open.midi,
            startBeat: open.startBeat,
            durationBeats,
            velocity: open.velocity,
            measureIndex: 0,
          });
          if (open.startBeat + durationBeats > maxEndBeat) {
            maxEndBeat = open.startBeat + durationBeats;
          }
        }
      }
    }

    if (notes.length > 0) {
      rawTracks.push({
        id: `T${rawTracks.length + 1}`,
        name: trackName || `音軌 ${rawTracks.length + 1}`,
        notes,
      });
    }
  }

  if (rawTracks.length === 0) {
    throw new Error('此 MIDI 檔案內沒有可播放的旋律音軌');
  }

  const measureDur = beats * (4 / beatType);
  const numMeasures = Math.max(1, Math.ceil(maxEndBeat / measureDur));
  const measures = [];
  for (let i = 0; i < numMeasures; i++) {
    measures.push({
      index: i,
      number: String(i + 1),
      startBeat: i * measureDur,
      durationBeats: measureDur,
      beats,
      beatType,
      keyFifths,
      keyMode,
      chord: null,
      chords: [],
      chordSource: null,
    });
  }

  const parts = rawTracks.map((tr, idx) => {
    let polyCount = 0;
    tr.notes.sort((a, b) => a.startBeat - b.startBeat);
    for (let i = 1; i < tr.notes.length; i++) {
      if (Math.abs(tr.notes[i].startBeat - tr.notes[i - 1].startBeat) < 0.05) {
        polyCount++;
      }
      tr.notes[i].measureIndex = Math.min(numMeasures - 1, Math.floor(tr.notes[i].startBeat / measureDur));
    }
    tr.notes[0].measureIndex = Math.min(numMeasures - 1, Math.floor(tr.notes[0].startBeat / measureDur));
    const lower = tr.name.toLowerCase();
    const isPiano = /(piano|accomp|chord|bass|guitar|strings|伴奏|鋼琴)/.test(lower) || polyCount > tr.notes.length * 0.25;
    return {
      id: tr.id,
      name: tr.name || `聲部 ${idx + 1}`,
      role: isPiano ? 'piano' : 'vocal',
      volume: 1.0,
      muted: false,
      solo: false,
      notes: tr.notes,
    };
  });

  return {
    title: fallbackTitle.replace(/\.(mid|midi)$/i, ''),
    subtitle: `${parts.length} 聲部 · ${measures.length} 小節`,
    defaultBpm: Math.max(40, Math.min(200, defaultBpm)),
    keyFifths,
    keyMode,
    totalBeats: numMeasures * measureDur,
    measures,
    parts,
  };
}
