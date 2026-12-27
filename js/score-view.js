const OSMD_CDN_URL =
  'https://cdn.jsdelivr.net/npm/opensheetmusicdisplay@1.9.0/build/opensheetmusicdisplay.min.js';

let osmdLoadPromise = null;

function loadOSMD() {
  if (window.opensheetmusicdisplay && window.opensheetmusicdisplay.OpenSheetMusicDisplay) {
    return Promise.resolve(window.opensheetmusicdisplay);
  }
  if (osmdLoadPromise) return osmdLoadPromise;

  osmdLoadPromise = new Promise((resolve, reject) => {
    const script = document.createElement('script');
    script.src = OSMD_CDN_URL;
    script.async = true;
    script.onload = () => {
      if (window.opensheetmusicdisplay?.OpenSheetMusicDisplay) {
        resolve(window.opensheetmusicdisplay);
      } else {
        reject(new Error('五線譜元件載入異常'));
      }
    };
    script.onerror = () => {
      osmdLoadPromise = null;
      reject(new Error('無法連線載入五線譜元件（OSMD），請確認網路連線'));
    };
    document.head.appendChild(script);
  });
  return osmdLoadPromise;
}

const STEP_TO_SEMITONE = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };
const SOLFEGE_MOVABLE = ['Do', 'Di', 'Re', 'Me', 'Mi', 'Fa', 'Fi', 'Sol', 'Le', 'La', 'Te', 'Ti'];
const SHARP_SPELL = [
  ['C', 0], ['C', 1], ['D', 0], ['D', 1], ['E', 0], ['F', 0],
  ['F', 1], ['G', 0], ['G', 1], ['A', 0], ['A', 1], ['B', 0],
];
const FLAT_SPELL = [
  ['C', 0], ['D', -1], ['D', 0], ['E', -1], ['E', 0], ['F', 0],
  ['G', -1], ['G', 0], ['A', -1], ['A', 0], ['B', -1], ['B', 0],
];

function fifthsToRootPc(fifths) {
  return ((fifths * 7) % 12 + 12) % 12;
}

function midiToPitchParts(midi, preferFlat) {
  const pc = ((midi % 12) + 12) % 12;
  const octave = Math.floor(midi / 12) - 1;
  const [step, alter] = (preferFlat ? FLAT_SPELL : SHARP_SPELL)[pc];
  return { step, alter, octave };
}

function preprocessScoreXml(
  xmlText,
  { showSolfege = true, overrideNotes = null, scoreMeasures = null } = {}
) {
  try {
    const parser = new DOMParser();
    const doc = parser.parseFromString(xmlText, 'application/xml');
    if (doc.querySelector('parsererror')) return xmlText;
    const ns = doc.documentElement.namespaceURI;
    const hasOverride = Array.isArray(overrideNotes) && overrideNotes.length > 0;

    // Map each printed XML sourceMeasureIndex -> its FIRST expanded occurrence's harmony notes
    // (immune to repeats, 1/2/3 endings, and D.S. al Fine!)
    const harmonyBySourceMeasure = new Map();
    if (hasOverride && Array.isArray(scoreMeasures)) {
      const seenSource = new Map(); // srcIdx -> first expanded measureIndex
      for (let i = 0; i < scoreMeasures.length; i += 1) {
        const sm = scoreMeasures[i];
        const sIdx = sm?.sourceIndex ?? i;
        if (!seenSource.has(sIdx)) seenSource.set(sIdx, sm.index ?? i);
      }
      const firstExpToSrc = new Map();
      seenSource.forEach((expIdx, srcIdx) => firstExpToSrc.set(expIdx, srcIdx));
      overrideNotes.forEach((hn) => {
        const srcIdx = firstExpToSrc.get(hn.measureIndex);
        if (srcIdx === undefined) return;
        if (!harmonyBySourceMeasure.has(srcIdx)) harmonyBySourceMeasure.set(srcIdx, []);
        harmonyBySourceMeasure.get(srcIdx).push(hn);
      });
    }

    const allParts = doc.querySelectorAll('part');

    allParts.forEach((part, partIdx) => {
      let curKey = null;
      let curTime = null;
      let curClef = null;
      let curStaves = null;
      let curSymbol = null;
      let curFifths = 0;
      let overrideCursor = 0;
      let prevTiedMidi = null;

      part.querySelectorAll(':scope > measure').forEach((measure, mIdx) => {
        const attrs = measure.querySelector(':scope > attributes');
        if (attrs) {
          const fifthsText = attrs.querySelector(':scope > key > fifths')?.textContent;
          if (fifthsText !== undefined && fifthsText !== null && fifthsText.trim() !== '') {
            const f = Number(fifthsText);
            if (Number.isFinite(f)) curFifths = f;
          }

          const checkTag = (tag, curVal) => {
            const els = Array.from(attrs.querySelectorAll(`:scope > ${tag}`));
            if (els.length === 0) return curVal;
            const sig = els.map((e) => e.outerHTML).join('|');
            if (mIdx > 0 && curVal !== null && sig === curVal) {
              els.forEach((e) => e.remove());
              return curVal;
            }
            return sig;
          };

          curKey = checkTag('key', curKey);
          curTime = checkTag('time', curTime);
          curClef = checkTag('clef', curClef);
          curStaves = checkTag('staves', curStaves);
          curSymbol = checkTag('part-symbol', curSymbol);

          if (mIdx > 0 && attrs.children.length === 0) {
            attrs.remove();
          }
        }

        // If a measure has >= 2 chord symbols over a single whole-rest, expand the rest into
        // beat-sized rests so OSMD spaces each chord cleanly instead of jamming them together.
        const mHarmonies = Array.from(measure.querySelectorAll(':scope > harmony'));
        const mNotes = Array.from(measure.querySelectorAll(':scope > note'));
        if (
          mHarmonies.length >= 2 &&
          mNotes.length === 1 &&
          mNotes[0].querySelector(':scope > rest')
        ) {
          const wholeRest = mNotes[0];
          const totalDur = Number(wholeRest.querySelector(':scope > duration')?.textContent || '0');
          if (totalDur >= 4 && totalDur % 4 === 0) {
            const qDur = totalDur / 4;
            const insertRef = wholeRest.nextSibling;
            wholeRest.remove();
            for (let b = 0; b < 4; b += 1) {
              const rNote = doc.createElementNS(ns, 'note');
              rNote.appendChild(doc.createElementNS(ns, 'rest'));
              const dEl = doc.createElementNS(ns, 'duration');
              dEl.textContent = String(qDur);
              rNote.appendChild(dEl);
              const tEl = doc.createElementNS(ns, 'type');
              tEl.textContent = 'quarter';
              rNote.appendChild(tEl);
              measure.insertBefore(rNote, insertRef);
            }
          }
        }

        const preferFlat = curFifths < 0;
        const rootPc = fifthsToRootPc(curFifths);
        const mHarmony = hasOverride && partIdx === 0 ? harmonyBySourceMeasure.get(mIdx) || null : null;
        let mCursor = 0;

        // Apply harmony pitch replacement (for single-voice harmony learning score) + movable-Do solfège
        measure.querySelectorAll(':scope > note').forEach((note) => {
          if (note.querySelector(':scope > rest') || note.querySelector(':scope > chord')) return;
          const tieEls = Array.from(note.querySelectorAll(':scope > tie, :scope > notations > tied'));
          const isTieStop = tieEls.some((t) => t.getAttribute('type') === 'stop');
          const pitch = note.querySelector(':scope > pitch');
          if (!pitch) return;

          if (hasOverride && partIdx === 0) {
            let targetMidi = null;
            if (isTieStop && prevTiedMidi !== null) {
              targetMidi = prevTiedMidi;
            } else if (mHarmony && mCursor < mHarmony.length) {
              targetMidi = mHarmony[mCursor].midi;
              mCursor += 1;
              prevTiedMidi = targetMidi;
            } else if (!harmonyBySourceMeasure.size && overrideCursor < overrideNotes.length) {
              targetMidi = overrideNotes[overrideCursor].midi;
              overrideCursor += 1;
              prevTiedMidi = targetMidi;
            }
            if (targetMidi !== null) {
              const { step, alter, octave } = midiToPitchParts(targetMidi, preferFlat);
              const stepEl = pitch.querySelector(':scope > step') || doc.createElementNS(ns, 'step');
              if (!stepEl.parentNode) pitch.appendChild(stepEl);
              stepEl.textContent = step;
              const octEl = pitch.querySelector(':scope > octave') || doc.createElementNS(ns, 'octave');
              if (!octEl.parentNode) pitch.appendChild(octEl);
              octEl.textContent = String(octave);
              let alterEl = pitch.querySelector(':scope > alter');
              if (alter === 0) {
                if (alterEl) alterEl.remove();
              } else {
                if (!alterEl) {
                  alterEl = doc.createElementNS(ns, 'alter');
                  pitch.insertBefore(alterEl, octEl);
                }
                alterEl.textContent = String(alter);
              }
            }
          }

          if (!showSolfege || isTieStop) return;
          const step = pitch.querySelector(':scope > step')?.textContent?.trim();
          const basePc = STEP_TO_SEMITONE[step];
          if (basePc === undefined) return;
          const alter = Number(pitch.querySelector(':scope > alter')?.textContent || '0') || 0;
          const notePc = ((basePc + alter) % 12 + 12) % 12;
          const deg = ((notePc - rootPc) % 12 + 12) % 12;
          const solName = SOLFEGE_MOVABLE[deg];

          const existingLyrics = Array.from(note.querySelectorAll(':scope > lyric'));
          existingLyrics.forEach((lyr) => {
            const num = Number(lyr.getAttribute('number') || '1');
            lyr.setAttribute('number', String(num + 1));
          });

          const solEl = doc.createElementNS(ns, 'lyric');
          solEl.setAttribute('number', '1');
          const sylEl = doc.createElementNS(ns, 'syllabic');
          sylEl.textContent = 'single';
          solEl.appendChild(sylEl);
          const txtEl = doc.createElementNS(ns, 'text');
          txtEl.textContent = solName;
          solEl.appendChild(txtEl);
          if (existingLyrics.length > 0) {
            note.insertBefore(solEl, existingLyrics[0]);
          } else {
            note.appendChild(solEl);
          }
        });
      });
    });

    return new XMLSerializer().serializeToString(doc);
  } catch {
    return xmlText;
  }
}

export class ScoreView {
  constructor({
    wrapEl,
    statusEl,
    viewportEl,
    containerEl,
    highlightEl,
    playheadEl,
    zoomLabelEl,
    onMeasureClick,
  }) {
    this.wrapEl = wrapEl;
    this.statusEl = statusEl;
    this.viewportEl = viewportEl;
    this.containerEl = containerEl;
    this.highlightEl = highlightEl;
    this.playheadEl = playheadEl;
    this.zoomLabelEl = zoomLabelEl;
    this.onMeasureClick = typeof onMeasureClick === 'function' ? onMeasureClick : null;

    this.osmdLib = null;
    this.osmd = null;
    this.renderedKey = '';
    this.renderedTranspose = 0;
    this.renderedSpotlightIdx = -1;
    this.renderedZoom = 1.0;
    this.zoom = 1.0;
    this.showSolfege = true;
    this.renderedSolfege = true;
    this.renderedOverrideKey = 'melody';
    this.measureRects = [];
    this.activeSourceIdx = -1;
    this.activeProgress = 0;
    this.isPlaying = false;
    this.isRendering = false;
    this.pendingRenderArgs = null;
    this.lastScrollCenterY = -1;
    this.lastScrollMeasureIdx = -1;
    this.resizeObserver = null;
    this.resizeTimer = null;

    const defaultZoom = window.innerWidth <= 640 ? 0.65 : 0.85;
    this.zoom = defaultZoom;
    try {
      const savedZoom = Number(localStorage.getItem('singphony_score_zoom'));
      if (Number.isFinite(savedZoom) && savedZoom >= 0.4 && savedZoom <= 1.6) {
        this.zoom = savedZoom;
      }
    } catch {
      this.zoom = defaultZoom;
    }
    this.updateZoomLabel();
    this.bindInteractions();
  }

  bindInteractions() {
    if (this.containerEl && this.onMeasureClick) {
      this.containerEl.addEventListener('click', (ev) => {
        if (!this.measureRects.length) return;
        const hostBox = this.containerEl.getBoundingClientRect();
        const x = ev.clientX - hostBox.left;
        const y = ev.clientY - hostBox.top;
        for (let i = 0; i < this.measureRects.length; i += 1) {
          const r = this.measureRects[i];
          if (!r) continue;
          if (x >= r.left - 4 && x <= r.left + r.width + 4 && y >= r.top - 6 && y <= r.top + r.height + 6) {
            this.onMeasureClick(i);
            return;
          }
        }
      });
    }

    if (typeof ResizeObserver !== 'undefined' && this.viewportEl) {
      this.resizeObserver = new ResizeObserver(() => {
        clearTimeout(this.resizeTimer);
        this.resizeTimer = setTimeout(() => this.refreshLayout(), 120);
      });
      this.resizeObserver.observe(this.viewportEl);
    }
  }

  updateZoomLabel() {
    if (this.zoomLabelEl) {
      this.zoomLabelEl.textContent = `${Math.round(this.zoom * 100)}%`;
    }
  }

  setZoom(nextZoom) {
    const clamped = Math.max(0.4, Math.min(1.6, Math.round(nextZoom * 20) / 20));
    this.zoom = clamped;
    try {
      localStorage.setItem('singphony_score_zoom', String(clamped));
    } catch {}
    this.updateZoomLabel();
    if (this.osmd && this.renderedKey) {
      this.osmd.zoom = this.zoom;
      if (this.osmd.EngravingRules) {
        this.applyComfortableSpacing();
      }
      this.osmd.render();
      this.renderedZoom = this.zoom;
      this.lastScrollCenterY = -1;
      this.lastScrollMeasureIdx = -1;
      this.measureRects = this.computeMeasureRects();
      this.highlightMeasure(this.activeSourceIdx, this.activeProgress, this.isPlaying, false);
    }
  }

  applyComfortableSpacing() {
    const r = this.osmd?.EngravingRules;
    if (!r) return;
    const isNarrow = window.innerWidth <= 640;
    // Balanced spacing: compact enough for mobile widths while keeping Chinese lyrics legible
    r.LyricsHeight = isNarrow ? 1.65 : 1.85;
    r.MinimumDistanceBetweenSystems = isNarrow ? 6.0 : 7.5;
    r.MinSkyBottomDistBetweenSystems = isNarrow ? 2.6 : 3.0;
    r.MinSkyBottomDistBetweenStaves = isNarrow ? 1.8 : 2.1;
    r.BetweenStaffDistance = isNarrow ? 5.0 : 6.0;
    r.LyricsYOffsetToStaffHeight = isNarrow ? 1.15 : 1.35;
    r.LyricsYMarginToBottomLine = isNarrow ? 0.9 : 1.1;
    r.PageTopMargin = isNarrow ? 1.2 : 1.8;
    r.PageBottomMargin = isNarrow ? 1.6 : 2.2;
    r.PageLeftMargin = isNarrow ? 0.8 : 1.6;
    r.PageRightMargin = isNarrow ? 0.8 : 1.6;
    r.MeasureNumberLabelOffset = 1.8;
    r.FixedMeasureWidth = false;
  }

  setStatus(text, isError = false) {
    if (!this.statusEl) return;
    if (!text) {
      this.statusEl.classList.add('hidden');
      this.statusEl.textContent = '';
      this.statusEl.classList.remove('is-error');
      return;
    }
    this.statusEl.classList.remove('hidden');
    this.statusEl.classList.toggle('is-error', isError);
    this.statusEl.textContent = text;
  }

  applyInstrumentVisibility(spotlightPartIdx) {
    const instruments = this.osmd?.Sheet?.Instruments;
    if (!Array.isArray(instruments) || instruments.length < 2) return;
    instruments.forEach((inst, idx) => {
      inst.Visible = spotlightPartIdx < 0 || idx === spotlightPartIdx;
    });
  }

  async ensureRendered(
    xmlText,
    renderKey,
    showPartNames = false,
    transpose = 0,
    spotlightPartIdx = -1,
    showSolfege = true,
    overrideNotes = null,
    overrideKey = 'melody',
    scoreMeasures = null
  ) {
    if (!this.containerEl || !xmlText) return;
    this.showSolfege = Boolean(showSolfege);
    const needLoad =
      this.renderedKey !== renderKey ||
      this.renderedSolfege !== this.showSolfege ||
      this.renderedOverrideKey !== overrideKey ||
      !this.osmd;
    const needUpdate =
      needLoad ||
      this.renderedTranspose !== transpose ||
      this.renderedSpotlightIdx !== spotlightPartIdx ||
      this.renderedZoom !== this.zoom;

    if (!needUpdate) {
      this.measureRects = this.computeMeasureRects();
      this.highlightMeasure(this.activeSourceIdx, this.activeProgress, this.isPlaying, false);
      return;
    }
    if (this.isRendering) {
      this.pendingRenderArgs = [
        xmlText,
        renderKey,
        showPartNames,
        transpose,
        spotlightPartIdx,
        showSolfege,
        overrideNotes,
        overrideKey,
        scoreMeasures,
      ];
      return;
    }
    this.isRendering = true;
    if (needLoad) {
      this.clearHighlight();
      this.setStatus('正在載入五線譜檢視…');
    }

    try {
      if (!this.osmdLib) {
        this.osmdLib = await loadOSMD();
      }
      const OSMD = this.osmdLib.OpenSheetMusicDisplay;
      if (!this.osmd) {
        this.osmd = new OSMD(this.containerEl, {
          autoResize: false,
          backend: 'svg',
          drawingParameters: 'default',
          drawTitle: false,
          drawSubtitle: false,
          drawComposer: false,
          drawLyricist: false,
          drawCredits: false,
          drawPartNames: showPartNames,
          drawPartAbbreviations: showPartNames,
          drawMeasureNumbers: true,
          measureNumberInterval: 2,
          followCursor: false,
          autoGenerateMultipleRestMeasuresFromRestMeasures: false,
        });
        this.applyComfortableSpacing();
        if (this.osmdLib.TransposeCalculator) {
          this.osmd.TransposeCalculator = new this.osmdLib.TransposeCalculator();
        }
      } else {
        this.osmd.setOptions({
          drawPartNames: showPartNames,
          drawPartAbbreviations: showPartNames,
        });
      }

      if (needLoad) {
        const cleanedXml = preprocessScoreXml(xmlText, {
          showSolfege: this.showSolfege,
          overrideNotes,
          scoreMeasures,
        });
        await this.osmd.load(cleanedXml);
      }
      this.applyComfortableSpacing();
      this.osmd.zoom = this.zoom;
      if (this.osmd.Sheet) {
        this.osmd.Sheet.Transpose = transpose;
        this.applyInstrumentVisibility(spotlightPartIdx);
        if (typeof this.osmd.updateGraphic === 'function') {
          this.osmd.updateGraphic();
        }
      }
      this.osmd.render();
      this.renderedKey = renderKey;
      this.renderedSolfege = this.showSolfege;
      this.renderedOverrideKey = overrideKey;
      this.renderedTranspose = transpose;
      this.renderedSpotlightIdx = spotlightPartIdx;
      this.renderedZoom = this.zoom;
      this.lastScrollCenterY = -1;
      this.lastScrollMeasureIdx = -1;
      this.measureRects = this.computeMeasureRects();
      this.setStatus('');
      this.highlightMeasure(this.activeSourceIdx, this.activeProgress, this.isPlaying, false);
    } catch (err) {
      this.setStatus(err?.message || '五線譜渲染失敗', true);
    } finally {
      this.isRendering = false;
      if (this.pendingRenderArgs) {
        const nextArgs = this.pendingRenderArgs;
        this.pendingRenderArgs = null;
        this.ensureRendered(...nextArgs);
      }
    }
  }

  computeMeasureRects() {
    const rects = [];
    const ml = this.osmd?.graphic?.measureList;
    if (!Array.isArray(ml) || !this.containerEl) return rects;

    const svgEl = this.containerEl.querySelector('svg');
    if (!svgEl) return rects;
    const svgBox = svgEl.getBoundingClientRect();
    const hostBox = this.containerEl.getBoundingClientRect();
    const unitPx = 10 * (this.osmd.zoom || 1);
    const offsetX = svgBox.left - hostBox.left;
    const offsetY = svgBox.top - hostBox.top;

    for (let i = 0; i < ml.length; i += 1) {
      const staves = ml[i];
      if (!Array.isArray(staves) || staves.length === 0) {
        rects.push(null);
        continue;
      }
      let minX = Infinity;
      let minY = Infinity;
      let maxX = -Infinity;
      let maxY = -Infinity;
      let firstNoteX = Infinity;
      staves.forEach((gm) => {
        if (!gm) return;
        const inst = gm.ParentStaff?.ParentInstrument ?? gm.parentSourceMeasure?.ParentStaff?.ParentInstrument;
        if (inst && inst.Visible === false) return;
        const bb = gm.PositionAndShape;
        const abs = bb?.AbsolutePosition;
        const size = bb?.Size;
        if (!abs || !size) return;
        const bLeft = bb.BorderLeft ?? 0;
        const bTop = bb.BorderTop ?? 0;
        const bRight = bb.BorderRight ?? size.width;
        const bBottom = bb.BorderBottom ?? size.height;
        const x1 = abs.x + bLeft;
        const y1 = abs.y + bTop;
        const x2 = abs.x + bRight;
        const y2 = abs.y + bBottom;
        if (x1 < minX) minX = x1;
        if (y1 < minY) minY = y1;
        if (x2 > maxX) maxX = x2;
        if (y2 > maxY) maxY = y2;
        // Track actual first note/rest entry X so the playhead skips leading clef/key/time signatures
        const entries = gm.staffEntries;
        if (Array.isArray(entries) && entries.length > 0) {
          const seAbs = entries[0]?.PositionAndShape?.AbsolutePosition;
          if (seAbs && Number.isFinite(seAbs.x) && seAbs.x < firstNoteX) {
            firstNoteX = seAbs.x;
          }
        }
      });
      if (!Number.isFinite(minX) || maxX <= minX || maxY <= minY) {
        rects.push(null);
        continue;
      }
      const noteLeftUnits =
        Number.isFinite(firstNoteX) && firstNoteX >= minX && firstNoteX < maxX
          ? firstNoteX
          : minX;
      rects.push({
        left: offsetX + minX * unitPx,
        noteLeft: offsetX + noteLeftUnits * unitPx,
        top: offsetY + minY * unitPx,
        width: (maxX - minX) * unitPx,
        height: (maxY - minY) * unitPx,
      });
    }
    return rects;
  }

  refreshLayout() {
    if (!this.osmd || !this.renderedKey) return;
    this.measureRects = this.computeMeasureRects();
    this.highlightMeasure(this.activeSourceIdx, this.activeProgress, this.isPlaying, false);
  }

  clearHighlight() {
    if (this.highlightEl) this.highlightEl.classList.add('hidden');
    if (this.playheadEl) this.playheadEl.classList.add('hidden');
  }

  highlightMeasure(sourceIndex, progress = 0, isPlaying = false, shouldScroll = true) {
    this.activeSourceIdx = typeof sourceIndex === 'number' ? sourceIndex : -1;
    this.activeProgress = Math.max(0, Math.min(1, Number(progress) || 0));
    this.isPlaying = Boolean(isPlaying);

    if (!this.highlightEl || this.activeSourceIdx < 0) {
      this.clearHighlight();
      return;
    }
    if (this.measureRects.length === 0 && this.osmd) {
      this.measureRects = this.computeMeasureRects();
    }
    const r = this.measureRects[this.activeSourceIdx];
    if (!r) {
      this.clearHighlight();
      return;
    }
    this.highlightEl.style.left = `${Math.max(0, r.left - 2)}px`;
    this.highlightEl.style.top = `${Math.max(0, r.top - 4)}px`;
    this.highlightEl.style.width = `${r.width + 4}px`;
    this.highlightEl.style.height = `${r.height + 8}px`;
    this.highlightEl.classList.remove('hidden');

    if (this.playheadEl) {
      // Keep moving linear playhead hidden so it never distracts when engraved spacing is non-linear
      this.playheadEl.classList.add('hidden');
    }

    if (shouldScroll && this.viewportEl) {
      const vpHeight = this.viewportEl.clientHeight;
      const vpWidth = this.viewportEl.clientWidth;
      if (vpHeight > 0 && vpWidth > 0) {
        const vpLeft = this.viewportEl.scrollLeft;
        const targetCenter = r.top + r.height / 2;
        const measureChanged = this.activeSourceIdx !== this.lastScrollMeasureIdx;
        const scrollOpts = {};
        let needScroll = false;
        // Keep the active row vertically centered in the middle of the score viewport
        if (Math.abs(targetCenter - this.lastScrollCenterY) > Math.max(20, r.height * 0.25)) {
          this.lastScrollCenterY = targetCenter;
          scrollOpts.top = Math.max(0, targetCenter - vpHeight * 0.5);
          needScroll = true;
        }
        // Keep the active measure horizontally visible on narrow mobile viewports (only once per
        // measure so repeated rAF ticks do not cancel an in-flight smooth scroll).
        if (measureChanged) {
          this.lastScrollMeasureIdx = this.activeSourceIdx;
          if (r.width >= vpWidth - 20) {
            scrollOpts.left = Math.max(0, r.left - 12);
            needScroll = true;
          } else if (r.left < vpLeft + 10) {
            scrollOpts.left = Math.max(0, r.left - 16);
            needScroll = true;
          } else if (r.left + r.width > vpLeft + vpWidth - 10) {
            scrollOpts.left = Math.max(0, r.left + r.width - vpWidth + 16);
            needScroll = true;
          }
        }
        if (needScroll) {
          this.viewportEl.scrollTo({ ...scrollOpts, behavior: 'smooth' });
        }
      }
    }
  }
}
