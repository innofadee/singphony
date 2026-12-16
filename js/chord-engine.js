const SHARP_NAMES = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
const FLAT_NAMES = ['C', 'Db', 'D', 'Eb', 'E', 'F', 'Gb', 'G', 'Ab', 'A', 'Bb', 'B'];

const CHORD_INTERVALS = {
  '': [0, 4, 7],
  m: [0, 3, 7],
  '7': [0, 4, 7, 10],
  maj7: [0, 4, 7, 11],
  m7: [0, 3, 7, 10],
  dim: [0, 3, 6],
  dim7: [0, 3, 6, 9],
  m7b5: [0, 3, 6, 10],
  aug: [0, 4, 8],
  sus4: [0, 5, 7],
  sus2: [0, 2, 7],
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
  const clean = (label || '').trim().replace(/♭/g, 'b').replace(/♯/g, '#');
  const m = clean.match(/^([A-G][#b]?)(maj7|m7b5|m7|m|dim7|dim|aug|sus4|sus2|7|5)?(?:\/([A-G][#b]?))?$/);
  if (!m) return null;
  const [, rootStr, quality = '', bassStr] = m;
  const rootPc = NOTE_TO_PC[rootStr];
  if (typeof rootPc !== 'number') return null;
  const bassPc = bassStr ? NOTE_TO_PC[bassStr] : undefined;
  return { rootPc, quality, bassPc, label: clean };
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
          { deg: 3, quality: 'maj', role: 'III', bias: 0.05 },
          { deg: 5, quality: 'm', role: 'IV', bias: 0.15 },
          { deg: 7, quality: '7', role: 'V', bias: 0.15 },
          { deg: 7, quality: 'm', role: 'v', bias: 0.05 },
          { deg: 8, quality: 'maj', role: 'VI', bias: 0.1 },
          { deg: 10, quality: 'maj', role: 'VII', bias: 0.1 },
        ]
      : [
          { deg: 0, quality: '', role: 'I', bias: 0.25 },
          { deg: 2, quality: 'm', role: 'ii', bias: 0.12 },
          { deg: 4, quality: 'm', role: 'iii', bias: 0.06 },
          { deg: 5, quality: '', role: 'IV', bias: 0.18 },
          { deg: 7, quality: '', role: 'V', bias: 0.16 },
          { deg: 7, quality: '7', role: 'V7', bias: 0.12 },
          { deg: 9, quality: 'm', role: 'vi', bias: 0.15 },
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
      label: pcToName(pc, preferFlat) + q,
      tones: new Set(intervals.map((iv) => (pc + iv) % 12)),
    };
  });
}

export function inferChordsForScore(score) {
  const key = detectKeyProfile(score);
  const candidates = buildDiatonicCandidates(key.rootPc, key.mode, key.preferFlat);

  // Build per-measure weighted pitch-class histogram
  const measureHist = score.measures.map(() => new Array(12).fill(0));
  score.parts.forEach((part) => {
    const roleWeight = part.role === 'vocal' ? 2.0 : 1.0;
    part.notes.forEach((n) => {
      const mIdx = n.measureIndex ?? 0;
      const m = score.measures[mIdx];
      if (!m) return;
      const offsetInMeasure = n.startBeat - m.startBeat;
      const onDownbeat = Math.abs(offsetInMeasure) < 0.15 || Math.abs(offsetInMeasure - 2) < 0.15;
      const w = n.durationBeats * roleWeight * (onDownbeat ? 1.45 : 1.0);
      measureHist[mIdx][n.midi % 12] += w;
    });
  });

  let prevRole = null;
  let scoreChordCount = 0;
  let autoChordCount = 0;

  score.measures.forEach((m, idx) => {
    if (!Array.isArray(m.chords)) m.chords = m.chord ? [{ ...m.chord, beatOffset: 0 }] : [];
    if (m.chords.length > 0 && m.chordSource === 'score') {
      m.chord = m.chords[0];
      scoreChordCount++;
      prevRole = null;
      return;
    }

    const hist = measureHist[idx];
    const totalW = hist.reduce((a, b) => a + b, 0);
    if (totalW <= 0) {
      // Carry previous chord across rest measures
      if (idx > 0 && score.measures[idx - 1].chord) {
        const carried = { ...score.measures[idx - 1].chord, beatOffset: 0 };
        m.chord = carried;
        m.chords = [carried];
        m.chordSource = 'auto';
        autoChordCount++;
      }
      return;
    }

    let best = candidates[0];
    let bestScore = -Infinity;

    candidates.forEach((cand) => {
      let match = 0;
      for (let pc = 0; pc < 12; pc++) {
        if (hist[pc] === 0) continue;
        if (pc === cand.rootPc) match += hist[pc] * 1.35;
        else if (cand.tones.has(pc)) match += hist[pc] * 1.0;
        else match -= hist[pc] * 0.35;
      }

      let s = match / totalW + cand.bias;
      if (idx === 0 && cand.role === 'I') s += 0.3;
      if (idx === score.measures.length - 1 && cand.role === 'I') s += 0.4;
      if (prevRole === 'V' || prevRole === 'V7') {
        if (cand.role === 'I') s += 0.22;
      }
      if (prevRole === cand.role) s -= 0.06; // encourage gentle movement

      if (s > bestScore) {
        bestScore = s;
        best = cand;
      }
    });

    const autoChord = { rootPc: best.rootPc, quality: best.quality, label: best.label, beatOffset: 0 };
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
