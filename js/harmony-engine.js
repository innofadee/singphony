import { chordToMidiNotes, keyFifthsToRootPc } from './chord-engine.js?v=45';

const MAJOR_SCALE = [0, 2, 4, 5, 7, 9, 11];

function activeChordAtBeat(measure, beat) {
  if (!measure) return null;
  const list =
    Array.isArray(measure.chords) && measure.chords.length > 0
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
  const step = direction === 'high' ? 2 : -2;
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

function buildCandidates(melMidi, chordPcs, rootPc, direction, isModern) {
  const isLow = direction === 'low';
  const minRange = isLow ? 53 : 60; // F3..D5 for low, C4..G5 for high
  const maxRange = isLow ? 74 : 79;
  const scaleSet = new Set(MAJOR_SCALE.map((iv) => (rootPc + iv) % 12));
  const chordSet = new Set(chordPcs);

  const cands = [];
  if (chordPcs.length > 0) {
    // Keep intervals close to the melody (no wide 7ths/octaves above);
    // when the melody climbs high (B4+), allow close-below 3rds/4ths or unison so high notes blend instead of screaming.
    const lo = isLow
      ? melMidi - (isModern ? 8 : 7)
      : melMidi >= 71
      ? melMidi - 5
      : melMidi + 2;
    const hi = isLow
      ? melMidi <= 57
        ? melMidi
        : melMidi - 2
      : Math.min(maxRange, melMidi + (isModern ? 7 : 6));
    for (let m = lo; m <= hi; m += 1) {
      if (m === melMidi && melMidi < 72 && !isLow) continue;
      const pc = ((m % 12) + 12) % 12;
      if (chordSet.has(pc)) {
        cands.push({ midi: m, isChordTone: true, pc });
      } else if (isModern && scaleSet.has(pc)) {
        cands.push({ midi: m, isChordTone: false, pc });
      }
    }
  }

  if (cands.length === 0) {
    let fallback = diatonicHarmony(melMidi, rootPc, direction);
    while (fallback < minRange && fallback + 12 < melMidi) fallback += 12;
    while (fallback > maxRange && fallback - 12 >= melMidi - 5) fallback -= 12;
    cands.push({
      midi: fallback,
      isChordTone: chordSet.has(((fallback % 12) + 12) % 12),
      pc: ((fallback % 12) + 12) % 12,
    });
  }
  return cands;
}

function nodeScore(cand, melMidi, rootPc, direction, isModern, isPhraseEnd) {
  const isLow = direction === 'low';
  const minRange = isLow ? 53 : 60;
  const maxRange = isLow ? 74 : 76; // Soft vocal ceiling at E5 (76) for high harmony
  const dist = Math.abs(melMidi - cand.midi);
  const pedalPcs = new Set([rootPc, (rootPc + 7) % 12]);
  let score = 0;

  if (isModern) {
    score += cand.isChordTone ? 3.8 : 1.0;
    if (dist === 3 || dist === 4) score += 9.5;
    else if (dist === 5) score += 7.0;
    else if (dist === 7) score += 5.5;
    else if (dist === 8 || dist === 9) score += 4.0;
    else if (dist === 0) score += melMidi >= 74 ? 0.5 : -2.0;
    else if (dist === 2) score += 1.5;
    else if (dist === 6 || dist === 1) score -= 7.0;
    else score -= 10.0;
    if (!isLow && pedalPcs.has(cand.pc)) score += 1.2;
  } else {
    if (dist === 3 || dist === 4) score += 11.0;
    else if (dist === 5) score += 6.0;
    else if (dist === 8 || dist === 9) score += 4.0;
    else if (dist === 7) score += 3.5;
    else if (dist === 0) score += melMidi >= 74 ? 0.5 : -2.0;
    else if (dist === 6 || dist === 1) score -= 7.0;
    else score -= 10.0;
  }

  // Prefer staying on the intended side unless melody is in the high register (C5+)
  if (!isLow && cand.midi < melMidi && melMidi < 72) score -= 4.5;
  if (isLow && cand.midi > melMidi) score -= 4.5;

  // Phrase-end cadence stability: resolve cleanly on chord tones (avoid lingering on tensions)
  if (isPhraseEnd) {
    if (cand.isChordTone) score += 5.5;
    else score -= 6.0;
    if (dist === 3 || dist === 4 || dist === 8 || dist === 9) score += 2.0;
  }

  if (cand.midi < minRange) score -= (minRange - cand.midi) * 1.8;
  if (cand.midi > maxRange) score -= (cand.midi - maxRange) * (isLow ? 1.8 : 2.8);
  return score;
}

function transitionScore(prevCand, curCand, prevMel, curMel, rootPc, isModern) {
  let score = 0;
  const hMove = curCand.midi - prevCand.midi;
  const mMove = curMel - prevMel;
  const leap = Math.abs(hMove);

  // Smooth voice-leading
  if (isModern) {
    if (leap === 0) score += 2.0;
    else if (leap <= 2) score += 3.2;
    else if (leap <= 4) score += 1.5;
    else score -= (leap - 4) * 1.1;
  } else {
    if (leap === 0) score += 2.2;
    else if (leap <= 2) score += 3.2;
    else if (leap <= 4) score += 1.4;
    else score -= (leap - 4) * 1.2;
  }

  // Anti-parallel 5ths & octaves (classic counterpoint hygiene)
  const prevIv = Math.abs(prevMel - prevCand.midi) % 12;
  const curIv = Math.abs(curMel - curCand.midi) % 12;
  if (hMove !== 0 && mMove !== 0 && Math.sign(hMove) === Math.sign(mMove)) {
    if (prevIv === 7 && curIv === 7) score -= isModern ? 4.5 : 8.0; // parallel 5th
    if (prevIv === 0 && curIv === 0) score -= 9.0; // parallel octave
    // Reward parallel/similar motion in 3rds or 4ths so harmony moves naturally with the melody
    if (curIv === 3 || curIv === 4 || curIv === 5) score += 1.2;
  }

  // Mild bonus for contrary or oblique motion (more independent vocal line)
  if (mMove !== 0 && hMove !== 0 && Math.sign(hMove) !== Math.sign(mMove)) {
    score += 1.0;
  }

  // Tendency-tone resolution bonus (ti -> do, fa -> mi)
  const prevDeg = ((prevCand.pc - rootPc) % 12 + 12) % 12;
  const curDeg = ((curCand.pc - rootPc) % 12 + 12) % 12;
  if (prevDeg === 11 && curDeg === 0 && hMove === 1) score += 2.8; // leading tone up to tonic
  if (prevDeg === 5 && curDeg === 4 && hMove === -1) score += 2.2; // 4th down to 3rd

  return score;
}

/**
 * Generate a musical vocal harmony line using global Viterbi / DP optimization
 * with anti-parallel-5th/8ve hygiene, tendency-tone resolution, and phrase-end stability.
 * @param {object} score Parsed Singphony score
 * @param {'off'|'low'|'high'} direction Harmony direction relative to melody
 * @param {'classic'|'modern'} style Voicing style ('classic' hymn or 'modern' worship)
 * @returns {Array<object>} Harmony notes sharing melody rhythm & lyrics
 */
export function generateHarmonyNotes(score, direction = 'low', style = 'classic') {
  if (!score || !Array.isArray(score.parts) || score.parts.length !== 1) return [];
  if (direction !== 'low' && direction !== 'high') return [];

  const melPart = score.parts[0];
  const notes = melPart.notes || [];
  if (notes.length === 0) return [];
  const measures = score.measures || [];
  const isModern = style === 'modern';

  // Split into phrases separated by rests >= 0.5 beats or end of score
  const phraseStarts = new Set([0]);
  const phraseEnds = new Set([notes.length - 1]);
  for (let i = 0; i < notes.length - 1; i += 1) {
    const gap = notes[i + 1].startBeat - (notes[i].startBeat + notes[i].durationBeats);
    if (gap >= 0.45) {
      phraseEnds.add(i);
      phraseStarts.add(i + 1);
    }
  }

  // Build candidate lists per note
  const ctxList = notes.map((n, i) => {
    const m = measures[n.measureIndex] || null;
    const rootPc = keyFifthsToRootPc(m?.keyFifths ?? score.keyFifths ?? 0);
    const chord = activeChordAtBeat(m, n.startBeat);
    const chordPcs = getChordPcs(chord);
    const isPhraseEnd = phraseEnds.has(i) || n.durationBeats >= 2.0;
    return {
      melMidi: n.midi,
      rootPc,
      isPhraseEnd,
      cands: buildCandidates(n.midi, chordPcs, rootPc, direction, isModern),
    };
  });

  // Run Viterbi DP independently per phrase
  const chosenMidis = new Array(notes.length);
  let start = 0;
  while (start < notes.length) {
    let end = start;
    while (end < notes.length - 1 && !phraseEnds.has(end)) end += 1;

    const dp = [];
    const back = [];
    for (let i = start; i <= end; i += 1) {
      const ctx = ctxList[i];
      const nC = ctx.cands.length;
      const curDp = new Array(nC).fill(-Infinity);
      const curBack = new Array(nC).fill(-1);

      for (let c = 0; c < nC; c += 1) {
        const emit = nodeScore(
          ctx.cands[c],
          ctx.melMidi,
          ctx.rootPc,
          direction,
          isModern,
          ctx.isPhraseEnd
        );
        if (i === start) {
          curDp[c] = emit;
        } else {
          const prevCtx = ctxList[i - 1];
          const prevDp = dp[dp.length - 1];
          for (let p = 0; p < prevCtx.cands.length; p += 1) {
            const total =
              prevDp[p] +
              transitionScore(
                prevCtx.cands[p],
                ctx.cands[c],
                prevCtx.melMidi,
                ctx.melMidi,
                ctx.rootPc,
                isModern
              ) +
              emit;
            if (total > curDp[c]) {
              curDp[c] = total;
              curBack[c] = p;
            }
          }
        }
      }
      dp.push(curDp);
      back.push(curBack);
    }

    // Backtrack optimal path for this phrase
    const lastDp = dp[dp.length - 1];
    let bestC = 0;
    for (let c = 1; c < lastDp.length; c += 1) {
      if (lastDp[c] > lastDp[bestC]) bestC = c;
    }
    for (let k = dp.length - 1; k >= 0; k -= 1) {
      chosenMidis[start + k] = ctxList[start + k].cands[bestC].midi;
      bestC = back[k][bestC];
    }

    start = end + 1;
  }

  return notes.map((n, i) => ({
    ...n,
    midi: chosenMidis[i],
    velocity: Math.min(1, (n.velocity || 0.85) * 0.92),
  }));
}
