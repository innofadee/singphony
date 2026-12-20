const STEP_TO_SEMITONE = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };

const KIND_MAP = {
  major: '',
  minor: 'm',
  dominant: '7',
  'major-seventh': 'maj7',
  'major-ninth': 'maj9',
  'minor-seventh': 'm7',
  'minor-sixth': 'm6',
  'minor-ninth': 'm9',
  'major-minor': 'm(maj7)',
  diminished: 'dim',
  'diminished-seventh': 'dim7',
  'half-diminished': 'm7b5',
  augmented: 'aug',
  'suspended-fourth': 'sus4',
  'suspended-second': 'sus2',
  'major-sixth': '6',
  'dominant-ninth': '9',
  power: '5',
};

const VALID_TEXT_QUALITIES = new Set([
  'maj9', 'maj7', 'm(maj7)', 'm7b5', 'm9', 'm7', 'm6', 'madd9', 'm',
  'dim7', 'dim', 'aug', '7sus4', '9sus4', '7sus2', 'sus4', 'sus2', 'add9', 'add2', '7', '6', '9', '5',
]);

function stepAlterToPc(step, alter = 0) {
  const base = STEP_TO_SEMITONE[step] ?? 0;
  return ((base + alter) % 12 + 12) % 12;
}

function pcToName(pc, preferFlat = false) {
  const sharpNames = ['C', 'C#', 'D', 'D#', 'E', 'F', 'F#', 'G', 'G#', 'A', 'A#', 'B'];
  const flatNames = ['C', 'Db', 'D', 'Eb', 'E', 'F', 'Gb', 'G', 'Ab', 'A', 'Bb', 'B'];
  const idx = ((pc % 12) + 12) % 12;
  return preferFlat ? flatNames[idx] : sharpNames[idx];
}

function parseHarmonyNode(harmonyEl, preferFlat) {
  const rootStep = harmonyEl.querySelector('root > root-step')?.textContent?.trim();
  if (!rootStep) return null;
  const rootAlter = parseInt(harmonyEl.querySelector('root > root-alter')?.textContent || '0', 10) || 0;
  const rootPc = stepAlterToPc(rootStep, rootAlter);

  const kindEl = harmonyEl.querySelector('kind');
  const kindRaw = kindEl?.textContent?.trim() || 'major';
  const kindTextAttr = (kindEl?.getAttribute('text') || '').trim().toLowerCase().replace(/^sus$/, 'sus4');
  let quality = VALID_TEXT_QUALITIES.has(kindTextAttr) ? kindTextAttr : (KIND_MAP[kindRaw] ?? '');

  // Support MusicXML <degree> alterations (e.g. add9 or 7sus4 exported by MuseScore/Finale)
  const degrees = Array.from(harmonyEl.querySelectorAll('degree')).map((deg) => ({
    val: parseInt(deg.querySelector('degree-value')?.textContent || '0', 10),
    type: (deg.querySelector('degree-type')?.textContent || '').trim().toLowerCase(),
  }));
  if (!VALID_TEXT_QUALITIES.has(kindTextAttr)) {
    const hasAdd9 = degrees.some((d) => d.val === 9 && d.type === 'add');
    const hasAdd4 = degrees.some((d) => d.val === 4 && d.type === 'add');
    const hasSub3 = degrees.some((d) => d.val === 3 && d.type === 'subtract');
    if (quality === '7' && hasAdd4 && hasSub3) quality = '7sus4';
    else if (quality === '' && hasAdd9) quality = 'add9';
    else if (quality === 'm' && hasAdd9) quality = 'madd9';
  }

  const bassStep = harmonyEl.querySelector('bass > bass-step')?.textContent?.trim();
  let bassPc = null;
  let bassText = '';
  if (bassStep) {
    const bassAlter = parseInt(harmonyEl.querySelector('bass > bass-alter')?.textContent || '0', 10) || 0;
    bassPc = stepAlterToPc(bassStep, bassAlter);
    bassText = '/' + pcToName(bassPc, preferFlat || bassAlter < 0);
  }

  const label = pcToName(rootPc, preferFlat || rootAlter < 0) + quality + bassText;
  return { rootPc, quality, bassPc, label };
}

function classifyPartRole(name, stavesCount, hasPolyphony, hasLyrics) {
  const lower = (name || '').toLowerCase();
  if (/(piano|pno|accomp|keyboard|kbd|organ|guitar|gtr|harp|strings|bass\s*line|伴奏|鋼琴)/.test(lower)) {
    return 'piano';
  }
  if (/(soprano|alto|tenor|bass|vocal|voice|choir|melody|lead|solo|sing|主唱|人聲|女高|女低|男高|男低)/.test(lower)) {
    return 'vocal';
  }
  if (stavesCount >= 2) return 'piano';
  if (hasLyrics) return 'vocal';
  if (hasPolyphony) return 'piano';
  return 'vocal';
}

function isGenericPartName(name) {
  const n = (name || '').trim().toLowerCase();
  return !n || /^(voice|vocal|melody|part\s*\d*|staff\s*\d*|聲部\s*\d*)$/.test(n);
}

function assignSmartPartNames(parts) {
  const vocalParts = parts.filter((p) => p.role === 'vocal');
  const genericVocals = vocalParts.filter((p) => isGenericPartName(p.name));

  // If OMR labeled multiple vocal parts generically (e.g. "Voice", "Voice", "Voice")
  if (genericVocals.length >= 2 || (vocalParts.length >= 2 && new Set(vocalParts.map((p) => p.name)).size < vocalParts.length)) {
    const remaining = [];
    vocalParts.forEach((p) => {
      if (!isGenericPartName(p.name) && vocalParts.filter((x) => x.name === p.name).length === 1) return;
      if (p.clefSign === 'G' && p.clefOctaveChange === -1) {
        p.name = 'Tenor (男高音)';
      } else if (p.clefSign === 'F') {
        p.name = 'Bass (男低音)';
      } else {
        remaining.push(p);
      }
    });

    const trebleLabels =
      remaining.length === 1
        ? ['Soprano / Melody (女高音)']
        : remaining.length === 2
        ? ['Soprano (女高音)', 'Alto (女低音)']
        : remaining.length === 3
        ? ['Soprano (女高音)', 'Alto (女低音)', 'Tenor (男高音)']
        : remaining.length === 4
        ? ['Soprano (女高音)', 'Alto (女低音)', 'Tenor (男高音)', 'Bass (男低音)']
        : remaining.map((_, i) => `Vocal ${i + 1}`);

    remaining.forEach((p, idx) => {
      p.name = trebleLabels[idx] || `Vocal ${idx + 1}`;
    });
  } else if (vocalParts.length === 1 && isGenericPartName(vocalParts[0].name)) {
    vocalParts[0].name = '主唱旋律 (Voice)';
  }

  parts.forEach((p) => {
    if (p.role === 'piano' && /^piano$/i.test(p.name.trim())) {
      p.name = 'Piano (鋼琴伴奏)';
    }
  });
}

function parseEndingNumbers(raw) {
  if (!raw) return [];
  return raw
    .split(/[,\s]+/)
    .map((s) => parseInt(s.trim(), 10))
    .filter((n) => Number.isFinite(n) && n > 0);
}

function expandRepeatSequence(measureMeta, parts) {
  const hasAnyRepeat = measureMeta.some(
    (m) =>
      m.repeatForward ||
      m.repeatBackward ||
      (m.endingNumbers && m.endingNumbers.length > 0) ||
      m.isDaCapo ||
      m.isDalSegno ||
      m.hasSegno ||
      m.hasCoda ||
      m.isToCoda ||
      m.isFine
  );
  if (!hasAnyRepeat || measureMeta.length === 0) {
    return { measures: measureMeta, parts, expanded: false };
  }

  // Track active ending numbers across contiguous measures (MusicXML ending start..stop)
  const resolvedEndings = new Array(measureMeta.length).fill(null);
  let activeEnding = null;
  for (let i = 0; i < measureMeta.length; i++) {
    const m = measureMeta[i];
    if (m.endingStartNumbers.length > 0) {
      activeEnding = m.endingStartNumbers;
    }
    if (activeEnding && activeEnding.length > 0) {
      resolvedEndings[i] = activeEnding;
    } else if (m.endingNumbers.length > 0) {
      resolvedEndings[i] = m.endingNumbers;
    }
    if (m.endingStop) {
      activeEnding = null;
    }
  }

  const segnoIdx = measureMeta.findIndex((m) => m.hasSegno);
  const codaIdx = measureMeta.findIndex((m) => m.hasCoda);
  const maxSteps = Math.max(512, measureMeta.length * 8);

  const steps = [];
  let idx = 0;
  let repeatStartIdx = 0;
  let voltaPass = 1;
  let didGlobalJump = false;
  const backwardCounts = new Map();
  const passByRepeatStart = new Map();

  while (idx >= 0 && idx < measureMeta.length && steps.length < maxSteps) {
    const m = measureMeta[idx];
    if (m.repeatForward) {
      repeatStartIdx = idx;
      if (!passByRepeatStart.has(idx)) {
        passByRepeatStart.set(idx, 1);
      }
      voltaPass = passByRepeatStart.get(idx);
    }

    const endingNums = resolvedEndings[idx];
    if (endingNums && endingNums.length > 0 && !endingNums.includes(voltaPass)) {
      // Skip measures belonging to a different volta pass
      let nextIdx = idx + 1;
      while (nextIdx < measureMeta.length) {
        const nextEnding = resolvedEndings[nextIdx];
        if (!nextEnding || nextEnding.length === 0 || nextEnding.includes(voltaPass)) break;
        nextIdx += 1;
      }
      idx = nextIdx;
      continue;
    }

    steps.push({
      sourceIndex: idx,
      passNumber: voltaPass,
      endingLabel: endingNums && endingNums.length > 0 ? endingNums.join(',') + '.' : '',
    });

    if (didGlobalJump && m.isFine) {
      break;
    }
    if (didGlobalJump && m.isToCoda && codaIdx >= 0 && codaIdx > idx) {
      idx = codaIdx;
      continue;
    }

    if (!didGlobalJump && m.repeatBackward) {
      const doneTimes = (backwardCounts.get(idx) || 0) + 1;
      const minTarget = endingNums && endingNums.length > 0 ? endingNums.length + 1 : 2;
      const targetTimes = Math.max(minTarget, m.repeatTimes || 2);
      if (doneTimes < targetTimes) {
        backwardCounts.set(idx, doneTimes);
        voltaPass += 1;
        passByRepeatStart.set(repeatStartIdx, voltaPass);
        idx = repeatStartIdx;
        continue;
      }
      voltaPass = 1;
    }

    if (!didGlobalJump && m.isDaCapo) {
      didGlobalJump = true;
      if (endingNums && endingNums.length > 0) {
        passByRepeatStart.set(repeatStartIdx, Math.max(voltaPass, ...endingNums) + 1);
      }
      voltaPass = 1;
      const m0 = measureMeta[0];
      const m0Nominal = m0 ? m0.beats * (4 / (m0.beatType || 4)) : 4;
      const isM0Pickup = Boolean(m0 && (m0.number === '0' || m0.durationBeats < m0Nominal - 0.1));
      const m0Lyrics = (m0?.lastNotesLyrics || '').trim();
      const skipPickup =
        isM0Pickup &&
        measureMeta.length > 1 &&
        m0Lyrics.length > 0 &&
        (m.lastNotesLyrics || '').endsWith(m0Lyrics);
      idx = skipPickup ? 1 : 0;
      continue;
    }
    if (!didGlobalJump && m.isDalSegno && segnoIdx >= 0) {
      didGlobalJump = true;
      const nextPass =
        endingNums && endingNums.length > 0 ? Math.max(voltaPass, ...endingNums) + 1 : voltaPass + 1;
      if (endingNums && endingNums.length > 0) {
        passByRepeatStart.set(repeatStartIdx, nextPass);
      }
      // If Segno sits inside the current repeat section, advance voltaPass directly so later endings (e.g. 3.) are entered
      voltaPass = segnoIdx >= repeatStartIdx ? nextPass : 1;
      idx = segnoIdx;
      continue;
    }

    // Safety fallback: if an ending (e.g. 2.) lacks a detected :|| or D.S. but is immediately followed
    // by a strictly higher ending (e.g. 3.), loop back to repeatStartIdx so the later ending is not skipped.
    if (!didGlobalJump && endingNums && endingNums.length > 0 && !m.repeatBackward && !m.isDaCapo && !m.isDalSegno) {
      const nextEnding = idx + 1 < measureMeta.length ? resolvedEndings[idx + 1] : null;
      const curMax = Math.max(...endingNums);
      const nextStartsHigher =
        nextEnding && nextEnding.length > 0 && Math.min(...nextEnding) > curMax && !nextEnding.includes(voltaPass);
      if (nextStartsHigher) {
        voltaPass += 1;
        passByRepeatStart.set(repeatStartIdx, voltaPass);
        idx = repeatStartIdx;
        continue;
      }
    }

    idx += 1;
  }

  if (steps.length === 0) {
    return { measures: measureMeta, parts, expanded: false };
  }

  const visitCounts = new Map();
  steps.forEach((s) => visitCounts.set(s.sourceIndex, (visitCounts.get(s.sourceIndex) || 0) + 1));

  const seenPass = new Map();
  let runningBeat = 0;
  const expandedMeasures = steps.map((step, expIdx) => {
    const orig = measureMeta[step.sourceIndex];
    const occ = (seenPass.get(step.sourceIndex) || 0) + 1;
    seenPass.set(step.sourceIndex, occ);
    const totalOcc = visitCounts.get(step.sourceIndex) || 1;
    const dur = orig.durationBeats > 0 ? orig.durationBeats : orig.beats * (4 / orig.beatType);
    const cloned = {
      ...orig,
      index: expIdx,
      sourceIndex: step.sourceIndex,
      startBeat: runningBeat,
      durationBeats: dur,
      chords: orig.chords.map((c) => ({ ...c })),
      chord: orig.chord ? { ...orig.chord } : null,
      passNumber: totalOcc > 1 ? occ : null,
      endingLabel: step.endingLabel || '',
      hasVocal: false,
      vocalStartPhrase: false,
      firstVocalMidi: null,
      lyricSnippet: '',
    };
    runningBeat += dur;
    return cloned;
  });

  const expandedParts = parts.map((part) => {
    const notesByMeasure = new Map();
    part.notes.forEach((n) => {
      if (!notesByMeasure.has(n.measureIndex)) notesByMeasure.set(n.measureIndex, []);
      notesByMeasure.get(n.measureIndex).push(n);
    });
    const nextNotes = [];
    expandedMeasures.forEach((expM, expIdx) => {
      const origM = measureMeta[expM.sourceIndex];
      const deltaBeat = expM.startBeat - origM.startBeat;
      const srcNotes = notesByMeasure.get(expM.sourceIndex) || [];
      srcNotes.forEach((n) => {
        nextNotes.push({
          ...n,
          startBeat: n.startBeat + deltaBeat,
          measureIndex: expIdx,
        });
      });
    });
    return { ...part, notes: nextNotes };
  });

  return {
    measures: expandedMeasures,
    parts: expandedParts,
    expanded: expandedMeasures.length !== measureMeta.length || steps.some((s, i) => s.sourceIndex !== i),
    totalBeats: runningBeat,
  };
}

export function parseMusicXML(xmlText, fallbackTitle = '未命名樂譜') {
  const parser = new DOMParser();
  const doc = parser.parseFromString(xmlText, 'application/xml');
  if (doc.querySelector('parsererror')) {
    throw new Error('MusicXML 格式解析失敗，請確認檔案是否為有效的 .musicxml / .xml');
  }

  const scoreRoot = doc.querySelector('score-partwise');
  if (!scoreRoot) {
    throw new Error('目前僅支援 score-partwise 格式的 MusicXML');
  }

  const workTitle =
    scoreRoot.querySelector('work > work-title')?.textContent?.trim() ||
    scoreRoot.querySelector('movement-title')?.textContent?.trim() ||
    fallbackTitle;

  const partNames = new Map();
  scoreRoot.querySelectorAll('part-list > score-part').forEach((sp, idx) => {
    const id = sp.getAttribute('id') || `P${idx + 1}`;
    const name =
      sp.querySelector('part-name')?.textContent?.trim() ||
      sp.querySelector('part-abbreviation')?.textContent?.trim() ||
      `聲部 ${idx + 1}`;
    partNames.set(id, name);
  });

  const partEls = Array.from(scoreRoot.querySelectorAll(':scope > part'));
  if (partEls.length === 0) {
    throw new Error('樂譜中沒有任何聲部資料');
  }

  // First pass: collect measure boundaries & durations across all parts
  const measureMeta = [];
  let globalDefaultBpm = null;

  partEls.forEach((partEl, pIdx) => {
    const measures = Array.from(partEl.querySelectorAll(':scope > measure'));
    let divisions = 1;
    let beats = 4;
    let beatType = 4;
    let keyFifths = 0;
    let keyMode = 'major';

    measures.forEach((mEl, mIdx) => {
      if (!measureMeta[mIdx]) {
        measureMeta[mIdx] = {
          index: mIdx,
          number: mEl.getAttribute('number') || String(mIdx + 1),
          beats,
          beatType,
          keyFifths,
          keyMode,
          durationBeats: 0,
          chord: null,
          chords: [],
          chordSource: null,
          section: '',
          lyricSnippet: '',
          hasVocal: false,
          vocalStartPhrase: false,
          firstVocalMidi: null,
          hasTimeChange: false,
          lastNotesLyrics: '',
          repeatForward: false,
          repeatBackward: false,
          repeatTimes: 2,
          endingStartNumbers: [],
          endingNumbers: [],
          endingStop: false,
          isDaCapo: false,
          isDalSegno: false,
          hasSegno: false,
          hasCoda: false,
          isToCoda: false,
          isFine: false,
          jumpTag: '',
        };
      }

      const attr = mEl.querySelector(':scope > attributes');
      if (attr) {
        const divEl = attr.querySelector('divisions');
        if (divEl) divisions = Math.max(1, parseFloat(divEl.textContent) || 1);
        const timeEl = attr.querySelector('time');
        if (timeEl) {
          const nextBeats = parseInt(timeEl.querySelector('beats')?.textContent || '4', 10) || 4;
          const nextBeatType = parseInt(timeEl.querySelector('beat-type')?.textContent || '4', 10) || 4;
          if (pIdx === 0 && mIdx > 0 && (nextBeats !== beats || nextBeatType !== beatType)) {
            measureMeta[mIdx].hasTimeChange = true;
          }
          beats = nextBeats;
          beatType = nextBeatType;
        }
        const keyEl = attr.querySelector('key');
        if (keyEl) {
          keyFifths = parseInt(keyEl.querySelector('fifths')?.textContent || '0', 10) || 0;
          keyMode = keyEl.querySelector('mode')?.textContent?.trim() === 'minor' ? 'minor' : 'major';
        }
      }

      if (pIdx === 0) {
        measureMeta[mIdx].beats = beats;
        measureMeta[mIdx].beatType = beatType;
        measureMeta[mIdx].keyFifths = keyFifths;
        measureMeta[mIdx].keyMode = keyMode;
      }

      // Check tempo
      if (globalDefaultBpm === null) {
        const soundTempo = mEl.querySelector('sound[tempo]');
        const metroEl = mEl.querySelector('direction metronome > per-minute');
        const tVal = soundTempo
          ? parseFloat(soundTempo.getAttribute('tempo'))
          : metroEl
          ? parseFloat(metroEl.textContent)
          : NaN;
        if (Number.isFinite(tVal) && tVal >= 25 && tVal <= 280) {
          globalDefaultBpm = Math.round(tVal);
        }
      }

      // Compute measure cursor span in quarter-note beats
      let cursor = 0;
      let maxCursor = 0;
      Array.from(mEl.children).forEach((child) => {
        if (child.tagName === 'note') {
          if (child.querySelector('chord')) return;
          const dur = parseFloat(child.querySelector('duration')?.textContent || '0') || 0;
          cursor += dur / divisions;
          if (cursor > maxCursor) maxCursor = cursor;
        } else if (child.tagName === 'forward') {
          const dur = parseFloat(child.querySelector('duration')?.textContent || '0') || 0;
          cursor += dur / divisions;
          if (cursor > maxCursor) maxCursor = cursor;
        } else if (child.tagName === 'backup') {
          const dur = parseFloat(child.querySelector('duration')?.textContent || '0') || 0;
          cursor = Math.max(0, cursor - dur / divisions);
        } else if (child.tagName === 'barline') {
          const rep = child.querySelector('repeat');
          if (rep) {
            const dir = (rep.getAttribute('direction') || '').toLowerCase();
            if (dir === 'forward') {
              measureMeta[mIdx].repeatForward = true;
            } else if (dir === 'backward') {
              measureMeta[mIdx].repeatBackward = true;
              const timesAttr = parseInt(rep.getAttribute('times') || '2', 10);
              if (Number.isFinite(timesAttr) && timesAttr >= 2) {
                measureMeta[mIdx].repeatTimes = Math.max(measureMeta[mIdx].repeatTimes, timesAttr);
              }
            }
          }
          const ending = child.querySelector('ending');
          if (ending) {
            const endType = (ending.getAttribute('type') || '').toLowerCase();
            const nums = parseEndingNumbers(ending.getAttribute('number'));
            if (endType === 'start' && nums.length > 0) {
              measureMeta[mIdx].endingStartNumbers = nums;
              measureMeta[mIdx].endingNumbers = nums;
            } else if (endType === 'stop' || endType === 'discontinue') {
              measureMeta[mIdx].endingStop = true;
              if (nums.length > 0 && measureMeta[mIdx].endingNumbers.length === 0) {
                measureMeta[mIdx].endingNumbers = nums;
              }
            }
          }
        } else if (child.tagName === 'sound') {
          if (child.getAttribute('dacapo') === 'yes') {
            measureMeta[mIdx].isDaCapo = true;
            measureMeta[mIdx].jumpTag = measureMeta[mIdx].jumpTag || 'D.C.';
          }
          if (child.getAttribute('dalsegno')) {
            measureMeta[mIdx].isDalSegno = true;
            measureMeta[mIdx].jumpTag = measureMeta[mIdx].jumpTag || 'D.S.';
          }
          if (child.getAttribute('segno')) {
            measureMeta[mIdx].hasSegno = true;
            measureMeta[mIdx].jumpTag = measureMeta[mIdx].jumpTag || '𝄋';
          }
          if (child.getAttribute('coda')) {
            measureMeta[mIdx].hasCoda = true;
            measureMeta[mIdx].jumpTag = measureMeta[mIdx].jumpTag || '⌖';
          }
          if (child.getAttribute('tocoda')) {
            measureMeta[mIdx].isToCoda = true;
            measureMeta[mIdx].jumpTag = measureMeta[mIdx].jumpTag || 'To ⌖';
          }
          if (child.getAttribute('fine') === 'yes') {
            measureMeta[mIdx].isFine = true;
            measureMeta[mIdx].jumpTag = measureMeta[mIdx].jumpTag || 'Fine';
          }
        } else if (child.tagName === 'direction') {
          const dt = child.querySelector('direction-type');
          if (dt?.querySelector('segno')) {
            measureMeta[mIdx].hasSegno = true;
            measureMeta[mIdx].jumpTag = measureMeta[mIdx].jumpTag || '𝄋';
          }
          if (dt?.querySelector('coda')) {
            measureMeta[mIdx].hasCoda = true;
            measureMeta[mIdx].jumpTag = measureMeta[mIdx].jumpTag || '⌖';
          }
          const dirSound = child.querySelector('sound');
          if (dirSound) {
            if (dirSound.getAttribute('dacapo') === 'yes') {
              measureMeta[mIdx].isDaCapo = true;
              measureMeta[mIdx].jumpTag = measureMeta[mIdx].jumpTag || 'D.C.';
            }
            if (dirSound.getAttribute('dalsegno')) {
              measureMeta[mIdx].isDalSegno = true;
              measureMeta[mIdx].jumpTag = measureMeta[mIdx].jumpTag || 'D.S.';
            }
            if (dirSound.getAttribute('segno')) {
              measureMeta[mIdx].hasSegno = true;
              measureMeta[mIdx].jumpTag = measureMeta[mIdx].jumpTag || '𝄋';
            }
            if (dirSound.getAttribute('coda')) {
              measureMeta[mIdx].hasCoda = true;
              measureMeta[mIdx].jumpTag = measureMeta[mIdx].jumpTag || '⌖';
            }
            if (dirSound.getAttribute('tocoda')) {
              measureMeta[mIdx].isToCoda = true;
              measureMeta[mIdx].jumpTag = measureMeta[mIdx].jumpTag || 'To ⌖';
            }
            if (dirSound.getAttribute('fine') === 'yes') {
              measureMeta[mIdx].isFine = true;
              measureMeta[mIdx].jumpTag = measureMeta[mIdx].jumpTag || 'Fine';
            }
          }
          const words = child.querySelector('words')?.textContent?.trim() || '';
          if (/\bD\.?\s*C\.?\b/i.test(words)) {
            measureMeta[mIdx].isDaCapo = true;
            measureMeta[mIdx].jumpTag = measureMeta[mIdx].jumpTag || 'D.C.';
          }
          if (/\bD\.?\s*S\.?\b/i.test(words)) {
            measureMeta[mIdx].isDalSegno = true;
            measureMeta[mIdx].jumpTag = measureMeta[mIdx].jumpTag || 'D.S.';
          }
          if (/\bto\s*coda\b/i.test(words)) {
            measureMeta[mIdx].isToCoda = true;
            measureMeta[mIdx].jumpTag = measureMeta[mIdx].jumpTag || 'To ⌖';
          }
          if (/\bfine\b/i.test(words)) {
            measureMeta[mIdx].isFine = true;
            measureMeta[mIdx].jumpTag = measureMeta[mIdx].jumpTag || 'Fine';
          }
          if (!measureMeta[mIdx].section) {
            const reh = child.querySelector('rehearsal')?.textContent?.trim();
            const sec = reh || (words && /^(intro|verse|chorus|pre-?chorus|bridge|coda|outro|ending|主歌|副歌|前奏|間奏|尾奏|[A-Z]\d?)\b/i.test(words) ? words : '');
            if (sec) measureMeta[mIdx].section = sec.slice(0, 14);
          }
        } else if (child.tagName === 'harmony') {
          const parsedChord = parseHarmonyNode(child, keyFifths < 0);
          if (parsedChord) {
            const offsetRaw = parseFloat(child.querySelector('offset')?.textContent || '0') || 0;
            const beatOffset = Math.max(0, cursor + offsetRaw / divisions);
            const entry = { ...parsedChord, beatOffset };
            if (!measureMeta[mIdx].chords.some((c) => Math.abs(c.beatOffset - beatOffset) < 0.05)) {
              measureMeta[mIdx].chords.push(entry);
              measureMeta[mIdx].chords.sort((a, b) => a.beatOffset - b.beatOffset);
              measureMeta[mIdx].chord = measureMeta[mIdx].chords[0];
              measureMeta[mIdx].chordSource = 'score';
            }
          }
        }
      });

      const nominal = beats * (4 / beatType);
      const span = maxCursor > 0 ? maxCursor : nominal;
      if (span > measureMeta[mIdx].durationBeats) {
        measureMeta[mIdx].durationBeats = span;
      }
    });
  });

  // Compute cumulative startBeat for every measure
  let runningBeat = 0;
  measureMeta.forEach((m) => {
    m.startBeat = runningBeat;
    if (m.durationBeats <= 0) m.durationBeats = m.beats * (4 / m.beatType);
    runningBeat += m.durationBeats;
  });

  // Second pass: extract notes per part
  const parts = partEls.map((partEl, pIdx) => {
    const id = partEl.getAttribute('id') || `P${pIdx + 1}`;
    const name = partNames.get(id) || `聲部 ${pIdx + 1}`;
    const measures = Array.from(partEl.querySelectorAll(':scope > measure'));

    let divisions = 1;
    let stavesCount = 1;
    let clefSign = 'G';
    let clefOctaveChange = 0;
    let hasLyrics = false;
    let slurDepth = 0; // open slurs: notes entered while a slur is open are melisma continuations of the previous syllable
    let hasPolyphony = false;
    const notes = [];
    const activeTies = new Map(); // midi -> note object

    measures.forEach((mEl, mIdx) => {
      const mStart = measureMeta[mIdx]?.startBeat ?? 0;
      const attr = mEl.querySelector(':scope > attributes');
      if (attr) {
        const divEl = attr.querySelector('divisions');
        if (divEl) divisions = Math.max(1, parseFloat(divEl.textContent) || 1);
        const stavesEl = attr.querySelector('staves');
        if (stavesEl) stavesCount = Math.max(stavesCount, parseInt(stavesEl.textContent, 10) || 1);
        if (mIdx === 0) {
          const clefEl = attr.querySelector('clef');
          if (clefEl) {
            clefSign = clefEl.querySelector('sign')?.textContent?.trim() || 'G';
            clefOctaveChange = parseInt(clefEl.querySelector('clef-octave-change')?.textContent || '0', 10) || 0;
          }
        }
      }

      let cursor = 0;
      let lastNonChordOffset = 0;

      Array.from(mEl.children).forEach((child) => {
        if (child.tagName === 'forward') {
          const dur = parseFloat(child.querySelector('duration')?.textContent || '0') || 0;
          cursor += dur / divisions;
          return;
        }
        if (child.tagName === 'backup') {
          const dur = parseFloat(child.querySelector('duration')?.textContent || '0') || 0;
          cursor = Math.max(0, cursor - dur / divisions);
          return;
        }
        if (child.tagName !== 'note') return;

        const isChord = Boolean(child.querySelector('chord'));
        if (isChord) hasPolyphony = true;

        const durRaw = parseFloat(child.querySelector('duration')?.textContent || '0') || 0;
        const durBeats = durRaw / divisions;
        const noteStartOffset = isChord ? lastNonChordOffset : cursor;
        if (!isChord) {
          lastNonChordOffset = cursor;
          cursor += durBeats;
        }

        if (child.querySelector('rest')) {
          slurDepth = 0;
          return;
        }
        if (child.querySelector('grace')) return;

        const pitchEl = child.querySelector('pitch');
        if (!pitchEl) return;

        const step = pitchEl.querySelector('step')?.textContent?.trim();
        const alter = parseInt(pitchEl.querySelector('alter')?.textContent || '0', 10) || 0;
        const octave = parseInt(pitchEl.querySelector('octave')?.textContent || '4', 10);
        if (!step || !Number.isFinite(octave)) return;

        const midi = (octave + 1) * 12 + (STEP_TO_SEMITONE[step] ?? 0) + alter;
        if (midi < 0 || midi > 127) return;

        const lyricText = child.querySelector('lyric > text')?.textContent?.trim() || '';
        if (lyricText) {
          hasLyrics = true;
          if (measureMeta[mIdx] && pIdx === 0) {
            measureMeta[mIdx].lastNotesLyrics += lyricText;
          }
        }

        // Melisma: pitched note without its own syllable that arrives inside an open slur (e.g. 生 sung on G~E)
        const slurTypes = Array.from(child.querySelectorAll('notations > slur')).map((e) => e.getAttribute('type'));
        const enteredInSlur = slurDepth > 0;
        slurTypes.forEach((ty) => {
          if (ty === 'stop') slurDepth = Math.max(0, slurDepth - 1);
        });
        slurTypes.forEach((ty) => {
          if (ty === 'start') slurDepth += 1;
        });
        const hasSlurStop = slurTypes.includes('stop');
        const isMelisma = !lyricText && (enteredInSlur || hasSlurStop);

        const tieEls = Array.from(child.querySelectorAll('tie, notations > tied'));
        const hasTieStop = tieEls.some((t) => t.getAttribute('type') === 'stop');
        const hasTieStart = tieEls.some((t) => t.getAttribute('type') === 'start');

        if (hasTieStop && activeTies.has(midi)) {
          const prevNote = activeTies.get(midi);
          prevNote.durationBeats += durBeats;
          if (!hasTieStart) {
            activeTies.delete(midi);
          }
          return;
        }

        const noteObj = {
          midi,
          startBeat: mStart + noteStartOffset,
          durationBeats: Math.max(0.05, durBeats),
          velocity: 0.85,
          lyric: lyricText || undefined,
          melisma: isMelisma || undefined,
          measureIndex: mIdx,
        };
        notes.push(noteObj);

        if (hasTieStart) {
          activeTies.set(midi, noteObj);
        }
      });
    });

    const role = classifyPartRole(name, stavesCount, hasPolyphony, hasLyrics);
    return {
      id,
      name,
      role,
      clefSign,
      clefOctaveChange,
      stavesCount,
      volume: 1.0,
      muted: false,
      solo: false,
      notes,
    };
  });

  assignSmartPartNames(parts);

  const origMeasuresCount = measureMeta.length;
  const repeatExpansion = expandRepeatSequence(measureMeta, parts);
  const finalMeasures = repeatExpansion.measures;
  const finalParts = repeatExpansion.parts;
  const finalTotalBeats = repeatExpansion.expanded ? repeatExpansion.totalBeats : runningBeat;

  // Build per-measure singing reference cues (vocal entry, single-part lyric snippet)
  const vocalParts = finalParts.filter((p) => p.role === 'vocal');
  const guideParts = vocalParts.length > 0 ? vocalParts : finalParts;
  guideParts.forEach((part) => {
    const measuresWithLyricsBefore = new Set(
      finalMeasures.filter((m) => m.lyricSnippet.length > 0).map((m) => m.index)
    );
    part.notes.forEach((n) => {
      const m = finalMeasures[n.measureIndex];
      if (!m) return;
      m.hasVocal = true;
      if (m.firstVocalMidi === null) m.firstVocalMidi = n.midi;
      if (n.lyric && !measuresWithLyricsBefore.has(m.index) && m.lyricSnippet.length < 6) {
        m.lyricSnippet += n.lyric;
      }
    });
  });

  const leadVocal = vocalParts[0] || null;
  const leadHasVocal = new Array(finalMeasures.length).fill(false);
  if (leadVocal) {
    leadVocal.notes.forEach((n) => {
      if (n.measureIndex >= 0 && n.measureIndex < leadHasVocal.length) {
        leadHasVocal[n.measureIndex] = true;
      }
    });
  }

  let leadSilenceRun = 0;
  for (let i = 0; i < finalMeasures.length; i++) {
    const prevHasVocal = i > 0 ? finalMeasures[i - 1].hasVocal : false;
    const leadEnter =
      leadVocal &&
      vocalParts.length > 1 &&
      leadHasVocal[i] &&
      leadSilenceRun >= 2;
    if ((finalMeasures[i].hasVocal && !prevHasVocal) || leadEnter) {
      finalMeasures[i].vocalStartPhrase = true;
    }
    leadSilenceRun = leadHasVocal[i] ? 0 : leadSilenceRun + 1;
  }

  const firstM = finalMeasures[0] || { keyFifths: 0, keyMode: 'major' };
  const subtitle = repeatExpansion.expanded
    ? `${finalParts.length} 聲部 · ${finalMeasures.length} 小節（含反覆，原 ${origMeasuresCount} 小節）`
    : `${finalParts.length} 聲部 · ${finalMeasures.length} 小節`;
  return {
    title: workTitle,
    subtitle,
    defaultBpm: globalDefaultBpm || 72,
    keyFifths: firstM.keyFifths,
    keyMode: firstM.keyMode,
    totalBeats: finalTotalBeats,
    measures: finalMeasures,
    parts: finalParts,
  };
}
