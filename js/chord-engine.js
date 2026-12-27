const SHARP_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
const FLAT_NAMES = ['C', 'Db', 'D', 'Eb', 'E', 'F', 'Gb', 'G', 'Ab', 'A', 'Bb', 'B'];

const CHORD_INTERVALS = {
  '': [0, 4, 7],
  m: [0, 3, 7],
  '7': [0, 4, 7, 10],
  maj7: [0, 4, 7, 11],
  maj9: [0, 4, 7, 11, 14],
  m7: [0, 3, 7, 10],
  '6': [0, 4, 7, 9],
  m6: [0, 3, 7, 9],
  '9': [0, 4, 7, 10, 14],
  m9: [0, 3, 7, 10, 14],
  add9: [0, 4, 7, 14],
  add2: [0, 2, 4, 7],
  madd9: [0, 3, 7, 14],
  'm(maj7)': [0, 3, 7, 11],
  dim: [0, 3, 6],
  dim7: [0, 3, 6, 9],
  m7b5: [0, 3, 6, 10],
  aug: [0, 4, 8],
  sus4: [0, 5, 7],
  sus2: [0, 2, 7],
  '7sus4': [0, 5, 7, 10],
  '9sus4': [0, 5, 7, 10, 14],
  '7sus2': [0, 2, 7, 10],
  '5': [0, 7],
};

export function pcToName(pc, preferFlat = false) {
  const idx = ((pc % 12) + 12) % 12;
  return preferFlat ? FLAT_NAMES[idx] : SHARP_NAMES[idx];
}

const NOTE_TO_PC = {
  C: 0, 'C#': 1, Db: 1, D: 2, 'D#': 3, Eb: 3, E: 4,
  F: 5, 'F#': 6, Gb: 6, G: 7, 'G#': 8, Ab: 8, A: 9,
  'A#': 10, Bb: 10, B: 11,
};

export function parseChordLabel(label) {
  const clean = (label || '').trim().replace(/♭/g, 'b').replace(/♯/g, '#').replace(/\s+/g, '');
  const m = clean.match(
    /^([A-G][#b]?)(maj9|maj7|maj|m\(maj7\)|mmaj7|min|m7b5|m9|m7|m6|madd9|m|dim7|dim|aug|7sus4|9sus4|7sus2|sus4|sus2|sus|add9|add2|7|6|9|5)?(?:\/([A-G][#b]?))?$/i
  );
  if (!m) return null;
  const [, rawRoot, rawQual = '', rawBass] = m;
  const rootStr = rawRoot[0].toUpperCase() + rawRoot.slice(1);
  const qLow = rawQual.toLowerCase();
  const quality = qLow === 'maj' ? '' : qLow === 'min' ? 'm' : qLow === 'sus' ? 'sus4' : qLow === 'mmaj7' ? 'm(maj7)' : qLow;
  const rootPc = NOTE_TO_PC[rootStr];
  if (typeof rootPc !== 'number') return null;
  const bassStr = rawBass ? rawBass[0].toUpperCase() + rawBass.slice(1) : undefined;
  const bassPc = bassStr ? NOTE_TO_PC[bassStr] : undefined;
  return { rootPc, quality, bassPc, label: `${rootStr}${quality}${bassStr ? '/' + bassStr : ''}` };
}

export function keyFifthsToRootPc(fifths = 0, mode = 'major') {
  const majorRoot = (((fifths * 7) % 12) + 12) % 12;
  return mode === 'minor' ? (majorRoot + 9) % 12 : majorRoot;
}

export function chordToMidiNotes(chord, transpose = 0) {
  if (!chord) return [];
  const intervals = CHORD_INTERVALS[chord.quality] || CHORD_INTERVALS[''];
  const rootMidi = 48 + (((chord.rootPc + transpose) % 12 + 12) % 12); // C3..B3 range
  const notes = intervals.map((iv) => rootMidi + iv);
  if (typeof chord.bassPc === 'number') {
    const bassMidi = 36 + (((chord.bassPc + transpose) % 12 + 12) % 12);
    if (bassMidi !== notes[0]) notes.unshift(bassMidi);
  }
  return notes;
}

function detectKeyProfile(score) {
  const baseFifths = score.keyFifths || 0;
  const majRoot = keyFifthsToRootPc(baseFifths, 'major');
  const minRoot = (majRoot + 9) % 12;

  const pcWeight = new Array(12).fill(0);
  score.parts.forEach((p) => {
    const w = p.role === 'vocal' ? 2 : 1;
    p.notes.forEach((n) => {
      pcWeight[n.midi % 12] += n.durationBeats * w;
    });
  });

  // Simple heuristic: compare tonic triad weight & final note
  const majScore = pcWeight[majRoot] * 1.4 + pcWeight[(majRoot + 4) % 12] + pcWeight[(majRoot + 7) % 12];
  const minScore = pcWeight[minRoot] * 1.4 + pcWeight[(minRoot + 3) % 12] + pcWeight[(minRoot + 7) % 12];

  const isMinor = score.keyMode === 'minor' || minScore > majScore * 1.15;
  return {
    rootPc: isMinor ? minRoot : majRoot,
    mode: isMinor ? 'minor' : 'major',
    preferFlat: baseFifths < 0,
  };
}

function buildDiatonicCandidates(rootPc, mode, preferFlat) {
  const specs =
    mode === 'minor'
      ? [
          { deg: 0, quality: 'm', role: 'I', bias: 0.25 },
          { deg: 0, quality: 'm7', role: 'i7', bias: 0.06, reqPc: 10 },
          { deg: 2, quality: 'm7b5', role: 'iiø7', bias: 0.02, reqPc: 0 },
          { deg: 3, quality: 'maj', role: 'III', bias: 0.05 },
          { deg: 5, quality: 'm', role: 'IV', bias: 0.15 },
          { deg: 7, quality: '7', role: 'V', bias: 0.15 },
          { deg: 7, quality: '7sus4', role: 'V7sus4', bias: 0.12, isSus: true },
          { deg: 7, quality: 'sus4', role: 'Vsus4', bias: 0.12, isSus: true },
          { deg: 7, quality: 'm', role: 'v', bias: 0.05 },
          { deg: 8, quality: 'maj', role: 'VI', bias: 0.1 },
          { deg: 10, quality: 'maj', role: 'VII', bias: 0.1 },
        ]
      : [
          { deg: 0, quality: '', role: 'I', bias: 0.25 },
          { deg: 0, quality: 'sus4', role: 'Isus4', bias: 0.1, isSus: true },
          { deg: 0, quality: 'add9', role: 'Iadd9', bias: 0.08, reqPc: 2 },
          { deg: 2, quality: 'm', role: 'ii', bias: 0.12 },
          { deg: 2, quality: 'm7', role: 'ii7', bias: 0.06, reqPc: 0 },
          { deg: 4, quality: 'm', role: 'iii', bias: 0.06 },
          { deg: 5, quality: '', role: 'IV', bias: 0.18 },
          { deg: 5, quality: 'add9', role: 'IVadd9', bias: 0.06, reqPc: 7 },
          { deg: 7, quality: '', role: 'V', bias: 0.16 },
          { deg: 7, quality: 'sus4', role: 'Vsus4', bias: 0.12, isSus: true },
          { deg: 7, quality: '7sus4', role: 'V7sus4', bias: 0.08, isSus: true },
          { deg: 7, quality: '7', role: 'V7', bias: 0.12 },
          { deg: 9, quality: 'm', role: 'vi', bias: 0.15 },
          { deg: 9, quality: 'm7', role: 'vi7', bias: 0.06, reqPc: 7 },
          { deg: 10, quality: '', role: 'bVII', bias: -0.05 },
        ];

  return specs.map((s) => {
    const q = s.quality === 'maj' ? '' : s.quality;
    const pc = (rootPc + s.deg) % 12;
    const intervals = CHORD_INTERVALS[q] || CHORD_INTERVALS[''];
    return {
      rootPc: pc,
      quality: q,
      role: s.role,
      bias: s.bias,
      isSus: Boolean(s.isSus),
      reqPc: typeof s.reqPc === 'number' ? (rootPc + s.reqPc) % 12 : null,
      label: pcToName(pc, preferFlat) + q,
      tones: new Set(intervals.map((iv) => (pc + iv) % 12)),
    };
  });
}

export function inferChordsForScore(score) {
  const key = detectKeyProfile(score);
  const baseFifths = score.keyFifths || 0;
  const candCache = new Map();
  const measureKey = (idx) => {
    const m = score.measures[idx];
    const f = m && typeof m.keyFifths === 'number' ? m.keyFifths : baseFifths;
    if (f === baseFifths) return { rootPc: key.rootPc, mode: key.mode, preferFlat: key.preferFlat };
    const mode = m.keyMode === 'minor' ? 'minor' : 'major';
    return { rootPc: keyFifthsToRootPc(f, mode), mode, preferFlat: f < 0 };
  };
  const candidatesFor = (idx) => {
    const k = measureKey(idx);
    const id = `${k.rootPc}:${k.mode}:${k.preferFlat}`;
    if (!candCache.has(id)) candCache.set(id, buildDiatonicCandidates(k.rootPc, k.mode, k.preferFlat));
    return candCache.get(id);
  };

  // Build per-measure weighted pitch-class histogram + half-bar histograms + lowest bass per half
  const measureHist = score.measures.map(() => new Array(12).fill(0));
  const halfHist = score.measures.map(() => [new Array(12).fill(0), new Array(12).fill(0)]);
  const blankBass = () => ({ downbeatMidi: Infinity, lowMidi: Infinity, downbeatPc: null, lowPc: null });
  const measureBass = score.measures.map(() => [blankBass(), blankBass()]);

  score.parts.forEach((part) => {
    const roleWeight = part.role === 'vocal' ? 2.0 : 1.0;
    part.notes.forEach((n) => {
      const mIdx = n.measureIndex ?? 0;
      const m = score.measures[mIdx];
      if (!m) return;
      const offsetInMeasure = n.startBeat - m.startBeat;
      const dur = Math.max(0.25, m.durationBeats || 4);
      const halfPoint = dur / 2;
      const halfIdx = offsetInMeasure < halfPoint - 0.05 ? 0 : 1;
      const onDownbeat = Math.abs(offsetInMeasure) < 0.15 || Math.abs(offsetInMeasure - halfPoint) < 0.15;
      const mult = onDownbeat ? 1.45 : 1.0;
      const w = n.durationBeats * roleWeight * mult;
      const pc = ((n.midi % 12) + 12) % 12;
      measureHist[mIdx][pc] += w;

      if (halfIdx === 0 && offsetInMeasure + n.durationBeats > halfPoint + 0.1) {
        const d0 = Math.max(0.1, halfPoint - offsetInMeasure);
        const d1 = Math.max(0.1, n.durationBeats - d0);
        halfHist[mIdx][0][pc] += d0 * roleWeight * mult;
        halfHist[mIdx][1][pc] += d1 * roleWeight;
      } else {
        halfHist[mIdx][halfIdx][pc] += w;
      }

      const b = measureBass[mIdx][halfIdx];
      const halfStart = halfIdx === 0 ? 0 : dur / 2;
      if (Math.abs(offsetInMeasure - halfStart) < 0.15 && n.midi < b.downbeatMidi) {
        b.downbeatMidi = n.midi;
        b.downbeatPc = pc;
      }
      if (n.midi < b.lowMidi) {
        b.lowMidi = n.midi;
        b.lowPc = pc;
      }
    });
  });

  const pickBestForHist = (hist, idx, totalW, prevR, isStartOrEnd = true) => {
    const candidates = candidatesFor(idx);
    let best = candidates[0];
    let bestScore = -Infinity;
    candidates.forEach((cand) => {
      if (cand.reqPc !== null && hist[cand.reqPc] < totalW * 0.12) return;
      if (cand.isSus) {
        const fourthPc = (cand.rootPc + 5) % 12;
        const thirdPc = (cand.rootPc + 4) % 12;
        if (hist[fourthPc] < totalW * 0.18 || hist[thirdPc] > hist[fourthPc] * 0.85) return;
      }

      let match = 0;
      for (let pc = 0; pc < 12; pc++) {
        if (hist[pc] === 0) continue;
        if (pc === cand.rootPc) match += hist[pc] * 1.35;
        else if (cand.tones.has(pc)) match += hist[pc] * 1.0;
        else match -= hist[pc] * 0.35;
      }

      let s = match / totalW + cand.bias;
      if (cand.isSus) s += (hist[(cand.rootPc + 5) % 12] / totalW) * 0.25;
      if (isStartOrEnd && idx === 0 && cand.role === 'I') s += 0.3;
      if (isStartOrEnd && idx === score.measures.length - 1 && cand.role === 'I') s += 0.4;
      if (prevR === 'V' || prevR === 'V7' || prevR === 'Vsus4' || prevR === 'V7sus4') {
        if (cand.role === 'I') s += 0.22;
      }
      if (prevR === cand.role) s -= 0.06;

      if (s > bestScore) {
        bestScore = s;
        best = cand;
      }
    });
    return { best, bestScore };
  };

  const makeAutoChord = (cand, bInfo, beatOffset, mIdx = 0) => {
    const pf = measureKey(mIdx).preferFlat;
    const bassMidi = bInfo.downbeatPc !== null ? bInfo.downbeatMidi : bInfo.lowMidi;
    const bassCandidatePc = bInfo.downbeatPc !== null ? bInfo.downbeatPc : bInfo.lowPc;
    let bassPc;
    if (
      typeof bassCandidatePc === 'number' &&
      bassMidi < 60 &&
      bassCandidatePc !== cand.rootPc &&
      cand.tones.has(bassCandidatePc)
    ) {
      bassPc = bassCandidatePc;
    }
    const label =
      pcToName(cand.rootPc, pf) +
      cand.quality +
      (typeof bassPc === 'number' ? '/' + pcToName(bassPc, pf) : '');
    return {
      rootPc: cand.rootPc,
      quality: cand.quality,
      ...(typeof bassPc === 'number' ? { bassPc } : {}),
      label,
      beatOffset,
    };
  };

  let prevRole = null;
  let scoreChordCount = 0;
  let autoChordCount = 0;

  score.measures.forEach((m, idx) => {
    if (!Array.isArray(m.chords)) m.chords = m.chord ? [{ ...m.chord, beatOffset: 0 }] : [];
    const hist = measureHist[idx];
    const totalW = hist.reduce((a, b) => a + b, 0);

    if (m.chords.length > 0 && m.chordSource === 'score') {
      // If a measure only has a mid-bar/late chord (e.g. skipped beat 0 clarification), auto-fill beat 0 cleanly
      if ((m.chords[0].beatOffset || 0) >= 1.0 && totalW > 0) {
        const w0 = halfHist[idx][0].reduce((a, b) => a + b, 0);
        const hUse = w0 >= totalW * 0.2 ? halfHist[idx][0] : hist;
        const { best } = pickBestForHist(hUse, idx, w0 >= totalW * 0.2 ? w0 : totalW, prevRole, idx === 0);
        const fillChord = makeAutoChord(best, measureBass[idx][0], 0, idx);
        m.chords = [fillChord, ...m.chords];
        prevRole = best.role;
        autoChordCount++;
      } else {
        prevRole = null;
      }
      m.chord = m.chords[0];
      scoreChordCount++;
      return;
    }

    if (totalW <= 0) {
      if (idx > 0 && score.measures[idx - 1].chord) {
        const carried = { ...score.measures[idx - 1].chord, beatOffset: 0 };
        m.chord = carried;
        m.chords = [carried];
        m.chordSource = 'auto';
        autoChordCount++;
      }
      return;
    }

    const { best, bestScore } = pickBestForHist(hist, idx, totalW, prevRole, true);

    // Check if splitting the measure into two halves yields two clearly distinct harmonies
    const dur = m.durationBeats || 4;
    const h0 = halfHist[idx][0];
    const h1 = halfHist[idx][1];
    const w0 = h0.reduce((a, b) => a + b, 0);
    const w1 = h1.reduce((a, b) => a + b, 0);
    if (dur >= 3.5 && w0 >= totalW * 0.25 && w1 >= totalW * 0.25) {
      const r0 = pickBestForHist(h0, idx, w0, prevRole, idx === 0);
      const r1 = pickBestForHist(h1, idx, w1, r0.best.role, idx === score.measures.length - 1);
      if (r0.best.label !== r1.best.label && (r0.bestScore + r1.bestScore) / 2 > bestScore + 0.08) {
        const halfOffset = Math.max(1, Math.round((dur / 2) * 2) / 2);
        const c0 = makeAutoChord(r0.best, measureBass[idx][0], 0, idx);
        const c1 = makeAutoChord(r1.best, measureBass[idx][1], halfOffset, idx);
        m.chord = c0;
        m.chords = [c0, c1];
        m.chordSource = 'auto';
        prevRole = r1.best.role;
        autoChordCount++;
        return;
      }
    }

    const wholeBass = measureBass[idx][0].downbeatPc !== null || measureBass[idx][0].lowPc !== null
      ? measureBass[idx][0]
      : measureBass[idx][1];
    const autoChord = makeAutoChord(best, wholeBass, 0, idx);
    m.chord = autoChord;
    m.chords = [autoChord];
    m.chordSource = 'auto';
    prevRole = best.role;
    autoChordCount++;
  });

  return {
    keyName: pcToName(key.rootPc, key.preferFlat) + (key.mode === 'minor' ? 'm' : ''),
    scoreChordCount,
    autoChordCount,
  };
}
