import { chordToMidiNotes } from './chord-engine.js';

function writeVarLen(value) {
  const bytes = [value & 0x7f];
  let v = value >> 7;
  while (v > 0) {
    bytes.unshift((v & 0x7f) | 0x80);
    v >>= 7;
  }
  return bytes;
}

function encodeTrack(events) {
  events.sort((a, b) => a.tick - b.tick || a.order - b.order);
  const body = [];
  let lastTick = 0;
  for (const ev of events) {
    const delta = Math.max(0, ev.tick - lastTick);
    lastTick = ev.tick;
    body.push(...writeVarLen(delta), ...ev.bytes);
  }
  // End of track
  body.push(0x00, 0xff, 0x2f, 0x00);

  const len = body.length;
  return [
    0x4d, 0x54, 0x72, 0x6b, // MTrk
    (len >> 24) & 0xff,
    (len >> 16) & 0xff,
    (len >> 8) & 0xff,
    len & 0xff,
    ...body,
  ];
}

export function exportScoreToMidiBlob(score, options = {}) {
  const {
    bpm = score.defaultBpm || 72,
    transpose = 0,
    chordBackingEnabled = true,
    chordVolume = 0.65,
  } = options;

  const ppq = 480;
  const anySolo = score.parts.some((p) => p.solo);
  const tracks = [];

  // Tempo track
  const usPerBeat = Math.round(60000000 / Math.max(25, bpm));
  const tempoEvents = [
    {
      tick: 0,
      order: 0,
      bytes: [0xff, 0x51, 0x03, (usPerBeat >> 16) & 0xff, (usPerBeat >> 8) & 0xff, usPerBeat & 0xff],
    },
  ];
  tracks.push(encodeTrack(tempoEvents));

  // Part tracks
  score.parts.forEach((part, idx) => {
    const isAudible = anySolo ? part.solo : !part.muted;
    if (!isAudible) return;
    const ch = Math.min(14, idx === 9 ? 10 : idx);
    const velScale = part.volume ?? 1;
    const events = [];

    // Program change: 53 Voice Oohs for vocal, 0 Acoustic Piano for piano
    const program = part.role === 'vocal' ? 53 : 0;
    events.push({ tick: 0, order: 0, bytes: [0xc0 | ch, program] });

    part.notes.forEach((n) => {
      const midi = Math.max(0, Math.min(127, n.midi + transpose));
      const startTick = Math.round(n.startBeat * ppq);
      const endTick = Math.max(startTick + 20, Math.round((n.startBeat + n.durationBeats) * ppq));
      const vel = Math.max(15, Math.min(127, Math.round(n.velocity * velScale * 100)));
      events.push({ tick: startTick, order: 2, bytes: [0x90 | ch, midi, vel] });
      events.push({ tick: endTick, order: 1, bytes: [0x80 | ch, midi, 0] });
    });

    tracks.push(encodeTrack(events));
  });

  // Chord backing track
  if (chordBackingEnabled) {
    const ch = 15;
    const chordEvents = [{ tick: 0, order: 0, bytes: [0xc0 | ch, 0] }];
    const vel = Math.max(20, Math.min(115, Math.round(chordVolume * 85)));

    score.measures.forEach((m) => {
      const chords = m.chords?.length ? m.chords : m.chord ? [{ ...m.chord, beatOffset: 0 }] : [];
      chords.forEach((chObj, cIdx) => {
        const notes = chordToMidiNotes(chObj, transpose);
        const startBeat = m.startBeat + (chObj.beatOffset || 0);
        const nextOff = cIdx + 1 < chords.length ? chords[cIdx + 1].beatOffset : m.durationBeats;
        const spanDur = Math.max(0.2, nextOff - (chObj.beatOffset || 0));
        const startTick = Math.round(startBeat * ppq);
        const endTick = Math.max(startTick + 60, Math.round((startBeat + spanDur * 0.92) * ppq));
        notes.forEach((midi) => {
          chordEvents.push({ tick: startTick, order: 2, bytes: [0x90 | ch, midi, vel] });
          chordEvents.push({ tick: endTick, order: 1, bytes: [0x80 | ch, midi, 0] });
        });
      });
    });

    tracks.push(encodeTrack(chordEvents));
  }

  const numTracks = tracks.length;
  const header = [
    0x4d, 0x54, 0x68, 0x64, // MThd
    0x00, 0x00, 0x00, 0x06,
    0x00, 0x01, // format 1
    (numTracks >> 8) & 0xff, numTracks & 0xff,
    (ppq >> 8) & 0xff, ppq & 0xff,
  ];

  const allBytes = new Uint8Array([...header, ...tracks.flat()]);
  return new Blob([allBytes], { type: 'audio/midi' });
}
