import { chordToMidiNotes, keyFifthsToRootPc } from './chord-engine.js?v=45';

const MAJOR_SCALE = [0, 2, 4, 5, 7, 9, 11];

function activeChordAtBeat(measure, beat) {
  if (!measure) return null;
  const list = Array.isArray(measure.chords) && measure.chords.length > 0
    ? measure.chords
    : measure.chord
    ? [measure.chord]
    : [];
  if (list.length === 0) return null;

  const relBeat = beat - measure.startBeat;
  let chosen = list[0];
  for (let i = 0; i < list.length; i += 1) {
    const ch = list[i];
    const off = typeof ch.offsetBeats === 'number' ? ch.offsetBeats : 0;
    if (off <= relBeat + 1e-4) chosen = ch;
    else break;
  }
  return chosen;
}

function getChordPcs(chord) {
  if (!chord) return [];
  const midis = chordToMidiNotes(chord, 0);
  const pcs = new Set();
  midis.forEach((m) => pcs.add(((m % 12) + 12) % 12));
  return Array.from(pcs);
}

function diatonicHarmony(midi, rootPc, direction) {
  const step = direction === 'high' ? 2 : -2; // diatonic 3rd above/below
  const scalePcs = MAJOR_SCALE.map((iv) => (rootPc + iv) % 12);
  const pc = ((midi % 12) + 12) % 12;
  let bestIdx = 0;
  let bestDist = 99;
  scalePcs.forEach((spc, idx) => {
    const d = Math.min((pc - spc + 12) % 12, (spc - pc + 12) % 12);
    if (d < bestDist) {
      bestDist = d;
      bestIdx = idx;
    }
  });
  const targetIdx = bestIdx + step;
  const octShift = Math.floor(targetIdx / 7);
  const normIdx = ((targetIdx % 7) + 7) % 7;
  const targetPc = scalePcs[normIdx];
  const baseOct = Math.floor(midi / 12);
  let cand = (baseOct + octShift) * 12 + targetPc;
  if (direction === 'low' && cand >= midi) cand -= 12;
  if (direction === 'high' && cand <= midi) cand += 12;
  return cand;
}

function pickHarmonyPitch(melMidi, chordPcs, rootPc, direction, prevMidi, style = 'classic') {
  const isLow = direction === 'low';
  const isModern = style === 'modern';
  const minRange = isLow ? 53 : 60; // F3..D5 for low, C4..A5 for high
  const maxRange = isLow ? 74 : 81;
  const scaleSet = new Set(MAJOR_SCALE.map((iv) => (rootPc + iv) % 12));
  const chordSet = new Set(chordPcs);
  const pedalPcs = new Set([rootPc, (rootPc + 7) % 12]);

  const candidates = [];
  if (chordPcs.length > 0) {
    const lo = isLow ? melMidi - (isModern ? 12 : 9) : melMidi + 2;
    const hi = isLow ? melMidi - 2 : melMidi + (isModern ? 12 : 9);
    for (let m = lo; m <= hi; m += 1) {
      const pc = ((m % 12) + 12) % 12;
      if (chordSet.has(pc)) {
        candidates.push({ midi: m, isChordTone: true, pc });
      } else if (isModern && scaleSet.has(pc)) {
        // Allow diatonic color tones (add9 / sus4 / maj7) in modern worship style
        candidates.push({ midi: m, isChordTone: false, pc });
      }
    }
  }

  if (candidates.length === 0) {
    let fallback = diatonicHarmony(melMidi, rootPc, direction);
    while (fallback < minRange && fallback + 12 < melMidi) fallback += 12;
    while (fallback > maxRange && fallback - 12 > melMidi) fallback -= 12;
    return fallback;
  }

  let bestMidi = candidates[0].midi;
  let bestScore = -Infinity;
  candidates.forEach(({ midi: cand, isChordTone, pc }) => {
    const dist = Math.abs(melMidi - cand);
    let score = 0;

    if (isModern) {
      // Contemporary worship / gospel: open intervals (4th/5th/6th), tasteful color tones, pedal holds
      score += isChordTone ? 3.5 : 1.0;
      if (dist === 5 || dist === 7) score += 8.5; // open 4th / 5th
      else if (dist === 8 || dist === 9) score += 8.0; // warm 6th
      else if (dist === 3 || dist === 4) score += 7.0; // 3rd still welcome
      else if (dist === 10 || dist === 11) score += 4.5; // 7th / bright tension
      else if (dist === 12) score += 3.0; // octave open
      else if (dist === 2) score += 2.0; // gentle add9 / sus2 rub
      else if (dist === 6) score -= 5; // avoid harsh tritone
      else score -= 7;

      // Favor tonic/dominant pedal tone in high harmony line for soaring worship feel
      if (!isLow && pedalPcs.has(pc)) score += 3.2;
    } else {
      // Classic hymn / choir: warm close 3rds and 6ths, chord tones only
      if (dist === 3 || dist === 4) score += 10;
      else if (dist === 8 || dist === 9) score += 7.5;
      else if (dist === 5 || dist === 7) score += 4.5;
      else if (dist === 6) score -= 4;
      else score -= 6;
    }

    // Gentle range preference
    if (cand < minRange) score -= (minRange - cand) * 1.6;
    if (cand > maxRange) score -= (cand - maxRange) * 1.6;

    // Smooth voice-leading relative to previous harmony note
    if (prevMidi !== null) {
      const leap = Math.abs(cand - prevMidi);
      if (isModern) {
        if (leap === 0) score += 4.8; // strong preference for oblique / pedal sustain
        else if (leap <= 2) score += 2.4;
        else if (leap <= 4) score += 1.0;
        else score -= (leap - 4) * 0.7;
      } else {
        if (leap === 0) score += 2.2;
        else if (leap <= 2) score += 2.6;
        else if (leap <= 4) score += 1.2;
        else score -= (leap - 4) * 0.9;
      }
    }

    if (score > bestScore) {
      bestScore = score;
      bestMidi = cand;
    }
  });
  return bestMidi;
}

/**
 * Generate a musical vocal harmony line for a single-voice score.
 * @param {object} score Parsed Singphony score
 * @param {'off'|'low'|'high'} direction Harmony direction relative to melody
 * @param {'classic'|'modern'} style Voicing style ('classic' hymn or 'modern' worship)
 * @returns {Array<object>} Harmony notes sharing melody rhythm & lyrics
 */
export function generateHarmonyNotes(score, direction = 'low', style = 'classic') {
  if (!score || !Array.isArray(score.parts) || score.parts.length !== 1) return [];
  if (direction !== 'low' && direction !== 'high') return [];

  const melPart = score.parts[0];
  const measures = score.measures || [];
  let prevMidi = null;
  const out = [];

  for (let i = 0; i < melPart.notes.length; i += 1) {
    const n = melPart.notes[i];
    const m = measures[n.measureIndex] || null;
    const rootPc = keyFifthsToRootPc(m?.keyFifths ?? score.keyFifths ?? 0);
    const chord = activeChordAtBeat(m, n.startBeat);
    const chordPcs = getChordPcs(chord);
    const midi = pickHarmonyPitch(n.midi, chordPcs, rootPc, direction, prevMidi, style);
    prevMidi = midi;
    out.push({
      ...n,
      midi,
      velocity: Math.min(1, (n.velocity || 0.85) * 0.92),
    });
  }
  return out;
}
