import { chordToMidiNotes } from './chord-engine.js';
import { generateHarmonyNotes } from './harmony-engine.js?v=66';

function midiToFreq(midi) {
  return 440 * Math.pow(2, (midi - 69) / 12);
}

export class AudioEngine {
  constructor() {
    this.ctx = null;
    this.masterGain = null;
    this.compressor = null;

    this.score = null;
    this.bpm = 72;
    this.transpose = 0;
    this.countInEnabled = false;
    this.metronomeEnabled = false;

    this.loopEnabled = false;
    this.loopStartMeasure = 0;
    this.loopEndMeasure = 0;

    this.chordBackingEnabled = true;
    this.chordPattern = 'block'; // 'block' | 'pulse' | 'arp'
    this.chordVolume = 0.65;

    this.harmonyLow = false;
    this.harmonyHigh = false;
    this.harmonyFocus = 'all'; // 'all' | 'melody' | 'low' | 'high'
    this.harmonyStyle = 'classic'; // 'classic' | 'modern'
    this._cachedHarmonyCache = new Map();

    this.isPlaying = false;
    this.anchorAudioTime = 0;
    this.anchorBeat = 0;
    this.scheduledUntilBeat = 0;
    this.activeCountInBeats = 0;
    this.schedulerTimer = null;
    this.rafId = null;
    this.activeVoices = new Set();

    this.onProgress = null;
    this.onStateChange = null;
  }

  ensureContext() {
    if (!this.ctx) {
      const AudioCtx = window.AudioContext || window.webkitAudioContext;
      this.ctx = new AudioCtx();
      this.compressor = this.ctx.createDynamicsCompressor();
      this.compressor.threshold.value = -14;
      this.compressor.knee.value = 18;
      this.compressor.ratio.value = 6;
      this.compressor.attack.value = 0.005;
      this.compressor.release.value = 0.15;

      this.masterGain = this.ctx.createGain();
      this.masterGain.gain.value = 0.85;
      this.compressor.connect(this.masterGain);
      this.masterGain.connect(this.ctx.destination);
    }
    if (this.ctx.state === 'suspended') {
      this.ctx.resume();
    }
  }

  setScore(score) {
    this.stop();
    this.score = score;
    this.bpm = score?.defaultBpm || 72;
    this.anchorBeat = 0;
    this.loopStartMeasure = 0;
    this.loopEndMeasure = Math.max(0, (score?.measures.length || 1) - 1);
    this._cachedTimelineKey = '';
    this._cachedTimeline = [];
    this._cachedHarmonyCache.clear();
  }

  setHarmony(lowOn = false, highOn = false, focus = 'all', style = this.harmonyStyle) {
    this.harmonyLow = Boolean(lowOn);
    this.harmonyHigh = Boolean(highOn);
    this.harmonyStyle = style === 'modern' ? 'modern' : 'classic';
    const validFocus =
      focus === 'low' && this.harmonyLow
        ? 'low'
        : focus === 'high' && this.harmonyHigh
        ? 'high'
        : focus === 'melody' && (this.harmonyLow || this.harmonyHigh)
        ? 'melody'
        : 'all';
    this.harmonyFocus = validFocus;
    this._cachedTimelineKey = '';
  }

  getHarmonyNotes(direction = 'low') {
    if (!this.score || this.score.parts.length !== 1) return [];
    if (direction !== 'low' && direction !== 'high') return [];
    const key = `${this.score.title}:${this.score.parts[0].notes.length}:${direction}:${this.harmonyStyle}`;
    if (this._cachedHarmonyCache.has(key)) return this._cachedHarmonyCache.get(key);
    const notes = generateHarmonyNotes(this.score, direction, this.harmonyStyle);
    this._cachedHarmonyCache.set(key, notes);
    return notes;
  }

  getLoopRangeBeats() {
    if (!this.score || this.score.measures.length === 0) {
      return { startBeat: 0, endBeat: 4 };
    }
    const maxIdx = this.score.measures.length - 1;
    const sIdx = Math.max(0, Math.min(maxIdx, this.loopStartMeasure));
    const eIdx = Math.max(sIdx, Math.min(maxIdx, this.loopEndMeasure));
    const startM = this.score.measures[sIdx];
    const endM = this.score.measures[eIdx];
    return {
      startBeat: startM.startBeat,
      endBeat: endM.startBeat + endM.durationBeats,
    };
  }

  getCurrentBeat() {
    if (!this.isPlaying || !this.ctx) return Math.max(0, this.anchorBeat);
    if (this.ctx.currentTime < this.anchorAudioTime) return this.anchorBeat;
    const elapsed = this.ctx.currentTime - this.anchorAudioTime;
    return this.anchorBeat + elapsed * (this.bpm / 60);
  }

  setBpm(newBpm) {
    const clamped = Math.max(40, Math.min(200, Math.round(newBpm)));
    if (this.isPlaying && this.ctx && this.ctx.currentTime >= this.anchorAudioTime) {
      const now = this.ctx.currentTime;
      this.anchorBeat = this.anchorBeat + (now - this.anchorAudioTime) * (this.bpm / 60);
      this.anchorAudioTime = now;
    }
    this.bpm = clamped;
  }

  setTranspose(semitones) {
    this.transpose = Math.max(-6, Math.min(6, Math.round(semitones)));
  }

  setLoopRange(startIdx, endIdx) {
    if (!this.score) return;
    const maxIdx = this.score.measures.length - 1;
    this.loopStartMeasure = Math.max(0, Math.min(maxIdx, startIdx));
    this.loopEndMeasure = Math.max(this.loopStartMeasure, Math.min(maxIdx, endIdx));
  }

  seekToMeasure(measureIdx) {
    if (!this.score || !this.score.measures[measureIdx]) return;
    const targetBeat = this.score.measures[measureIdx].startBeat;
    this.seekToBeat(targetBeat);
  }

  seekToBeat(beat) {
    const clamped = Math.max(0, Math.min(this.score?.totalBeats || 0, beat));
    this.activeCountInBeats = 0;
    this.anchorBeat = clamped;
    this.scheduledUntilBeat = clamped;
    if (this.isPlaying && this.ctx) {
      this.silenceVoices();
      this.anchorAudioTime = this.ctx.currentTime + 0.04;
    }
    this.emitProgress(clamped);
  }

  play() {
    if (!this.score || this.score.measures.length === 0) return;
    this.ensureContext();

    if (this.isPlaying) {
      this.pause();
      return;
    }

    let startBeat = this.anchorBeat;
    if (this.loopEnabled) {
      const { startBeat: lStart, endBeat: lEnd } = this.getLoopRangeBeats();
      if (startBeat < lStart || startBeat >= lEnd) {
        startBeat = lStart;
      }
    } else if (startBeat >= this.score.totalBeats - 0.05) {
      startBeat = 0;
    }

    const startMeasure = this.findMeasureAtBeat(startBeat);
    const countInBeats = this.countInEnabled ? (startMeasure?.beats || 4) : 0;
    const secPerBeat = 60 / this.bpm;
    const countStartAudioTime = this.ctx.currentTime + 0.06;

    this.activeCountInBeats = countInBeats;
    for (let i = 0; i < countInBeats; i++) {
      this.triggerClick(countStartAudioTime + i * secPerBeat, i === 0);
    }

    this.anchorBeat = startBeat;
    this.scheduledUntilBeat = startBeat;
    this.anchorAudioTime = countStartAudioTime + countInBeats * secPerBeat;
    this.isPlaying = true;

    this.schedulerTimer = window.setInterval(() => this.scheduleTick(), 25);
    this.scheduleTick();
    this.startProgressLoop();
    this.onStateChange?.(true);
  }

  pause() {
    if (!this.isPlaying) return;
    const nowBeat = this.getCurrentBeat();
    this.isPlaying = false;
    this.activeCountInBeats = 0;
    this.clearTimers();
    this.silenceVoices();
    this.anchorBeat = nowBeat;
    this.scheduledUntilBeat = nowBeat;
    this.emitProgress(nowBeat);
    this.onStateChange?.(false);
  }

  stop() {
    this.isPlaying = false;
    this.activeCountInBeats = 0;
    this.clearTimers();
    this.silenceVoices();
    const resetBeat = this.loopEnabled ? this.getLoopRangeBeats().startBeat : 0;
    this.anchorBeat = resetBeat;
    this.scheduledUntilBeat = resetBeat;
    this.emitProgress(resetBeat);
    this.onStateChange?.(false);
  }

  trackVoice(nodes, envGain, startTime) {
    const entry = { nodes, envGain, startTime };
    this.activeVoices.add(entry);
    if (nodes[0]) {
      nodes[0].onended = () => {
        this.activeVoices.delete(entry);
      };
    }
  }

  silenceVoices() {
    if (!this.ctx) return;
    const now = this.ctx.currentTime;
    for (const voice of this.activeVoices) {
      try {
        if (voice.startTime > now + 0.02) {
          voice.envGain?.disconnect();
          for (const node of voice.nodes) node.stop(voice.startTime);
        } else {
          if (voice.envGain) {
            voice.envGain.gain.cancelScheduledValues(now);
            voice.envGain.gain.setValueAtTime(Math.max(0.0001, voice.envGain.gain.value), now);
            voice.envGain.gain.linearRampToValueAtTime(0.0001, now + 0.015);
          }
          for (const node of voice.nodes) node.stop(now + 0.02);
        }
      } catch {
        // Ignore already-stopped Web Audio nodes
      }
    }
    this.activeVoices.clear();
  }

  clearTimers() {
    if (this.schedulerTimer !== null) {
      clearInterval(this.schedulerTimer);
      this.schedulerTimer = null;
    }
    if (this.rafId !== null) {
      cancelAnimationFrame(this.rafId);
      this.rafId = null;
    }
  }

  beatToTime(beat) {
    return this.anchorAudioTime + (beat - this.anchorBeat) * (60 / this.bpm);
  }

  findMeasureAtBeat(beat) {
    if (!this.score) return null;
    for (let i = 0; i < this.score.measures.length; i++) {
      const m = this.score.measures[i];
      if (beat >= m.startBeat - 1e-4 && beat < m.startBeat + m.durationBeats - 1e-4) {
        return m;
      }
    }
    return this.score.measures[this.score.measures.length - 1] || null;
  }

  scheduleTick() {
    if (!this.isPlaying || !this.ctx || !this.score) return;

    const lookaheadSec = 0.14;
    const secPerBeat = 60 / this.bpm;
    const horizonTime = this.ctx.currentTime + lookaheadSec;
    if (horizonTime <= this.anchorAudioTime) return;

    const horizonBeat = this.anchorBeat + (horizonTime - this.anchorAudioTime) * (this.bpm / 60);

    const playEndBeat = this.loopEnabled
      ? this.getLoopRangeBeats().endBeat
      : this.score.totalBeats;
    const loopStartBeat = this.loopEnabled ? this.getLoopRangeBeats().startBeat : 0;

    let fromBeat = this.scheduledUntilBeat;
    let toBeat = horizonBeat;

    while (toBeat > fromBeat) {
      const segmentEnd = Math.min(toBeat, playEndBeat);
      if (segmentEnd > fromBeat) {
        this.scheduleWindow(fromBeat, segmentEnd, secPerBeat);
      }

      if (segmentEnd >= playEndBeat - 1e-5) {
        if (this.loopEnabled) {
          const overflow = toBeat - playEndBeat;
          // Shift anchor cleanly to loopStartBeat without drift
          this.anchorAudioTime = this.beatToTime(playEndBeat);
          this.anchorBeat = loopStartBeat;
          fromBeat = loopStartBeat;
          toBeat = loopStartBeat + overflow;
        } else {
          // End of score reached
          const endTime = this.beatToTime(playEndBeat);
          const remainingMs = Math.max(50, (endTime - this.ctx.currentTime) * 1000 + 80);
          this.scheduledUntilBeat = playEndBeat;
          window.setTimeout(() => {
            if (this.isPlaying && this.getCurrentBeat() >= playEndBeat - 0.1) {
              this.stop();
            }
          }, remainingMs);
          return;
        }
      } else {
        fromBeat = segmentEnd;
      }
    }

    this.scheduledUntilBeat = toBeat;
  }

  scheduleWindow(fromBeat, toBeat, secPerBeat) {
    const anySolo = this.score.parts.some((p) => p.solo);

    // Part notes
    const isSingleVoice = this.score.parts.length === 1;
    const hasAnyHarmony = isSingleVoice && (this.harmonyLow || this.harmonyHigh);
    const melScale =
      !hasAnyHarmony || this.harmonyFocus === 'all' || this.harmonyFocus === 'melody' ? 1.0 : 0.08;

    this.score.parts.forEach((part) => {
      const audible = anySolo ? part.solo : !part.muted;
      if (!audible || part.volume <= 0.01) return;

      for (let i = 0; i < part.notes.length; i++) {
        const n = part.notes[i];
        if (n.startBeat >= fromBeat - 1e-5 && n.startBeat < toBeat - 1e-5) {
          const t = this.beatToTime(n.startBeat);
          const durSec = Math.max(0.06, n.durationBeats * secPerBeat * 0.96);
          const midi = Math.max(24, Math.min(108, n.midi + this.transpose));
          const gain = part.volume * melScale * n.velocity * (part.role === 'vocal' ? 0.34 : 0.24);
          if (part.role === 'vocal') {
            this.triggerVocalNote(midi, t, durSec, gain);
          } else {
            this.triggerPianoNote(midi, t, durSec, gain);
          }
        }
      }
    });

    if (hasAnyHarmony) {
      const blendHarmony = this.harmonyFocus === 'all';
      const schedH = (dir, scale) => {
        if (scale <= 0.01) return;
        const hNotes = this.getHarmonyNotes(dir);
        for (let i = 0; i < hNotes.length; i += 1) {
          const n = hNotes[i];
          if (n.startBeat >= fromBeat - 1e-5 && n.startBeat < toBeat - 1e-5) {
            const t = this.beatToTime(n.startBeat);
            const durSec = Math.max(0.06, n.durationBeats * secPerBeat * 0.96);
            const midi = Math.max(24, Math.min(108, n.midi + this.transpose));
            const gain = scale * n.velocity * 0.34;
            this.triggerVocalNote(midi, t, durSec, gain, blendHarmony);
          }
        }
      };
      if (this.harmonyLow) {
        const lowScale =
          this.harmonyFocus === 'low' ? 1.0 : this.harmonyFocus === 'all' ? 0.64 : 0.06;
        schedH('low', lowScale);
      }
      if (this.harmonyHigh) {
        const highScale =
          this.harmonyFocus === 'high' ? 1.0 : this.harmonyFocus === 'all' ? 0.48 : 0.06;
        schedH('high', highScale);
      }
    }

    // Chord backing + Metronome per measure
    this.score.measures.forEach((m) => {
      const mEnd = m.startBeat + m.durationBeats;
      if (mEnd <= fromBeat || m.startBeat >= toBeat) return;

      if (this.metronomeEnabled) {
        const step = 4 / (m.beatType || 4);
        for (let offset = 0; offset < m.durationBeats - 1e-4; offset += step) {
          const b = m.startBeat + offset;
          if (b >= fromBeat - 1e-5 && b < toBeat - 1e-5) {
            this.triggerClick(this.beatToTime(b), offset < 0.01);
          }
        }
      }

      if (this.chordBackingEnabled && this.chordVolume > 0.01 && m.chord) {
        this.scheduleMeasureChord(m, fromBeat, toBeat, secPerBeat);
      }
    });
  }

  scheduleMeasureChord(measure, fromBeat, toBeat, secPerBeat) {
    const chords = measure.chords?.length
      ? measure.chords
      : measure.chord
      ? [{ ...measure.chord, beatOffset: 0 }]
      : [];
    if (chords.length === 0) return;

    const baseGain = this.chordVolume * 0.16;
    const mEnd = measure.startBeat + measure.durationBeats;

    chords.forEach((ch, cIdx) => {
      const spanStart = measure.startBeat + (ch.beatOffset || 0);
      const nextOffset = cIdx + 1 < chords.length ? chords[cIdx + 1].beatOffset : measure.durationBeats;
      const spanEnd = Math.min(mEnd, measure.startBeat + nextOffset);
      const spanDur = spanEnd - spanStart;
      if (spanDur <= 0.05 || spanEnd <= fromBeat || spanStart >= toBeat) return;

      const notes = chordToMidiNotes(ch, this.transpose);
      if (notes.length === 0) return;

      if (this.chordPattern === 'block') {
        if (spanStart >= fromBeat - 1e-5 && spanStart < toBeat - 1e-5) {
          const t = this.beatToTime(spanStart);
          const dur = Math.max(0.15, spanDur * secPerBeat * 0.92);
          notes.forEach((midi, idx) => {
            this.triggerPianoNote(midi, t, dur, baseGain * (idx === 0 ? 1.1 : 0.85));
          });
        }
        return;
      }

      if (this.chordPattern === 'pulse') {
        const step = 4 / (measure.beatType || 4);
        if (spanDur <= step * 1.15) {
          if (spanStart >= fromBeat - 1e-5 && spanStart < toBeat - 1e-5) {
            const t = this.beatToTime(spanStart);
            const dur = Math.max(0.12, spanDur * secPerBeat * 0.9);
            notes.forEach((midi) => this.triggerPianoNote(midi, t, dur, baseGain));
          }
          return;
        }
        for (let off = 0; off < spanDur - 1e-4; off += step) {
          const b = spanStart + off;
          if (b >= fromBeat - 1e-5 && b < toBeat - 1e-5) {
            const t = this.beatToTime(b);
            const dur = Math.max(0.1, Math.min(step, spanDur - off) * secPerBeat * 0.85);
            if (off < 0.01) {
              notes.forEach((midi) => this.triggerPianoNote(midi, t, dur, baseGain));
            } else {
              notes.slice(1).forEach((midi) => this.triggerPianoNote(midi, t, dur, baseGain * 0.65));
            }
          }
        }
        return;
      }

      // 'arp': gentle broken chord across eighth steps (simplified for rapid <= 1.2 beat chord changes)
      const step = spanDur <= 1.2 ? Math.max(0.35, spanDur * 0.5) : 0.5;
      let arpIdx = 0;
      for (let off = 0; off < spanDur - 1e-4; off += step) {
        const b = spanStart + off;
        if (b >= fromBeat - 1e-5 && b < toBeat - 1e-5) {
          const t = this.beatToTime(b);
          const midi = notes[arpIdx % notes.length];
          const dur = Math.max(0.12, Math.min(step * 1.4, spanDur - off) * secPerBeat);
          this.triggerPianoNote(midi, t, dur, baseGain * (arpIdx === 0 ? 1.15 : 0.85));
        }
        arpIdx++;
      }
    });
  }

  triggerVocalNote(midi, startTime, durationSec, peakGain, isHarmony = false) {
    const ctx = this.ctx;
    const t0 = Math.max(startTime, ctx.currentTime + 0.004);
    const freq = midiToFreq(midi);

    const osc1 = ctx.createOscillator();
    osc1.type = 'triangle';
    osc1.frequency.setValueAtTime(freq, t0);

    const osc2 = ctx.createOscillator();
    osc2.type = 'sawtooth';
    osc2.frequency.setValueAtTime(freq, t0);

    const filter = ctx.createBiquadFilter();
    filter.type = 'lowpass';
    filter.frequency.setValueAtTime(
      isHarmony ? Math.min(1800, freq * 2.6) : Math.min(2600, freq * 3.8),
      t0
    );

    const trackedNodes = [osc1, osc2];
    // Subtle vibrato on sustained notes
    if (durationSec > 0.35) {
      const lfo = ctx.createOscillator();
      const lfoGain = ctx.createGain();
      lfo.frequency.setValueAtTime(5.2, t0);
      lfoGain.gain.setValueAtTime(0, t0);
      lfoGain.gain.linearRampToValueAtTime(freq * 0.006, t0 + Math.min(0.28, durationSec * 0.5));
      lfo.connect(lfoGain);
      lfoGain.connect(osc1.frequency);
      lfoGain.connect(osc2.frequency);
      lfo.start(t0);
      lfo.stop(t0 + durationSec + 0.06);
      trackedNodes.push(lfo);
    }

    const mix2 = ctx.createGain();
    mix2.gain.value = isHarmony ? 0.14 : 0.25;

    const env = ctx.createGain();
    const attack = Math.min(0.035, durationSec * 0.25);
    const release = Math.min(0.06, durationSec * 0.3);
    const releaseStart = t0 + Math.max(attack, durationSec - release);
    env.gain.setValueAtTime(0.0001, t0);
    env.gain.linearRampToValueAtTime(peakGain, t0 + attack);
    env.gain.linearRampToValueAtTime(peakGain * 0.88, releaseStart);
    env.gain.exponentialRampToValueAtTime(0.0001, t0 + durationSec + 0.04);

    osc1.connect(filter);
    osc2.connect(mix2);
    mix2.connect(filter);
    filter.connect(env);
    env.connect(this.compressor);

    osc1.start(t0);
    osc2.start(t0);
    osc1.stop(t0 + durationSec + 0.06);
    osc2.stop(t0 + durationSec + 0.06);
    this.trackVoice(trackedNodes, env, t0);
  }

  triggerPianoNote(midi, startTime, durationSec, peakGain) {
    const ctx = this.ctx;
    const t0 = Math.max(startTime, ctx.currentTime + 0.004);
    const freq = midiToFreq(midi);

    const osc1 = ctx.createOscillator();
    osc1.type = 'triangle';
    osc1.frequency.setValueAtTime(freq, t0);

    const osc2 = ctx.createOscillator();
    osc2.type = 'sine';
    osc2.frequency.setValueAtTime(freq * 2, t0);

    const overtoneGain = ctx.createGain();
    overtoneGain.gain.setValueAtTime(0.28, t0);
    overtoneGain.gain.exponentialRampToValueAtTime(0.02, t0 + Math.min(0.35, durationSec));

    const env = ctx.createGain();
    env.gain.setValueAtTime(0.0001, t0);
    env.gain.linearRampToValueAtTime(peakGain, t0 + 0.012);
    env.gain.exponentialRampToValueAtTime(Math.max(0.0002, peakGain * 0.25), t0 + Math.min(durationSec, 0.9));
    env.gain.exponentialRampToValueAtTime(0.0001, t0 + durationSec + 0.08);

    osc1.connect(env);
    osc2.connect(overtoneGain);
    overtoneGain.connect(env);
    env.connect(this.compressor);

    osc1.start(t0);
    osc2.start(t0);
    osc1.stop(t0 + durationSec + 0.1);
    osc2.stop(t0 + durationSec + 0.1);
    this.trackVoice([osc1, osc2], env, t0);
  }

  triggerClick(startTime, isAccent) {
    const ctx = this.ctx;
    const osc = ctx.createOscillator();
    osc.type = 'sine';
    osc.frequency.setValueAtTime(isAccent ? 1150 : 780, startTime);

    const env = ctx.createGain();
    env.gain.setValueAtTime(0.0001, startTime);
    env.gain.linearRampToValueAtTime(isAccent ? 0.28 : 0.16, startTime + 0.002);
    env.gain.exponentialRampToValueAtTime(0.0001, startTime + 0.045);

    osc.connect(env);
    env.connect(this.compressor);
    osc.start(startTime);
    osc.stop(startTime + 0.05);
    this.trackVoice([osc], env, startTime);
  }

  startProgressLoop() {
    const tick = () => {
      if (!this.isPlaying) return;
      if (this.ctx && this.ctx.currentTime < this.anchorAudioTime && this.activeCountInBeats > 0) {
        const remainingSec = this.anchorAudioTime - this.ctx.currentTime;
        const secPerBeat = 60 / this.bpm;
        const countBeat = Math.max(
          1,
          Math.min(this.activeCountInBeats, this.activeCountInBeats - Math.floor(remainingSec / secPerBeat))
        );
        const m = this.findMeasureAtBeat(this.anchorBeat);
        const guide = this.findGuideNotes(this.anchorBeat, true);
        this.onProgress?.({
          isCountIn: true,
          beat: this.anchorBeat,
          measure: m,
          beatInMeasure: countBeat,
          activeChord: m?.chord || null,
          vocalNote: null,
          nextVocalNote: guide.nextNote,
          guideIndex: guide.activeIndex,
          upcomingGuideIndex: guide.upcomingIndex,
          lyric: '',
        });
      } else {
        this.emitProgress(this.getCurrentBeat());
      }
      this.rafId = requestAnimationFrame(tick);
    };
    this.rafId = requestAnimationFrame(tick);
  }

  emitProgress(beat) {
    if (!this.score) return;
    if (beat < 0) {
      const m = this.loopEnabled
        ? this.score.measures[this.loopStartMeasure]
        : this.score.measures[0];
      const countBeat = Math.max(1, (m?.beats || 4) + Math.floor(beat) + 1);
      const startBeat = m?.startBeat || 0;
      const guide = this.findGuideNotes(startBeat, true);
      this.onProgress?.({
        isCountIn: true,
        beat,
        measure: m,
        beatInMeasure: countBeat,
        activeChord: m?.chord || null,
        vocalNote: null,
        nextVocalNote: guide.nextNote,
        guideIndex: guide.activeIndex,
        upcomingGuideIndex: guide.upcomingIndex,
        lyric: '',
      });
      return;
    }

    const m = this.findMeasureAtBeat(beat);
    const beatStep = 4 / (m?.beatType || 4);
    const beatInMeasure = m ? Math.floor((beat - m.startBeat) / beatStep) + 1 : 1;

    let activeChord = m?.chord || null;
    if (m?.chords?.length) {
      const relBeat = beat - m.startBeat;
      for (let i = m.chords.length - 1; i >= 0; i--) {
        if (relBeat >= (m.chords[i].beatOffset || 0) - 0.05) {
          activeChord = m.chords[i];
          break;
        }
      }
    }

    const guide = this.findGuideNotes(beat, false);

    this.onProgress?.({
      isCountIn: false,
      beat,
      measure: m,
      beatInMeasure,
      activeChord,
      vocalNote: guide.activeNote,
      nextVocalNote: guide.nextNote,
      guideIndex: guide.activeIndex,
      upcomingGuideIndex: guide.upcomingIndex,
      lyric: guide.activeNote?.lyric || '',
    });
  }

  getGuideTimeline() {
    if (!this.score) return [];
    const key =
      this.score.parts
        .map((p) => `${p.solo ? 1 : 0}:${p.muted ? 1 : 0}:${p.volume.toFixed(2)}`)
        .join('|') +
      `|h:${this.harmonyLow ? 1 : 0}:${this.harmonyHigh ? 1 : 0}:${this.harmonyFocus}:${this.harmonyStyle}`;
    if (key === this._cachedTimelineKey && this._cachedTimeline) {
      return this._cachedTimeline;
    }
    if (
      this.score.parts.length === 1 &&
      (this.harmonyFocus === 'low' || this.harmonyFocus === 'high')
    ) {
      const hNotes = this.getHarmonyNotes(this.harmonyFocus).map((item, idx) => ({
        ...item,
        index: idx,
      }));
      this._cachedTimelineKey = key;
      this._cachedTimeline = hNotes;
      return hNotes;
    }
    const anySolo = this.score.parts.some((p) => p.solo);
    const candidates = this.score.parts
      .filter((part) => (anySolo ? part.solo : !part.muted && part.volume > 0.01))
      .sort((a, b) => {
        if (Math.abs(b.volume - a.volume) > 0.01) return b.volume - a.volume;
        return (b.role === 'vocal' ? 1 : 0) - (a.role === 'vocal' ? 1 : 0);
      });

    if (candidates.length === 0) return [];

    const explicitSingle =
      anySolo ||
      candidates.length === 1 ||
      Math.abs(candidates[0].volume - candidates[1].volume) > 0.01;

    const searchParts = explicitSingle
      ? [candidates[0]]
      : candidates.some((p) => p.role === 'vocal')
      ? candidates.filter((p) => p.role === 'vocal')
      : candidates;

    const dedupeBeatTopNotes = (notes) => {
      const byBeat = new Map();
      for (const n of notes) {
        const key = Math.round(n.startBeat * 100);
        const prev = byBeat.get(key);
        if (!prev || n.midi > prev.midi) byBeat.set(key, n);
      }
      return Array.from(byBeat.values()).sort((a, b) => a.startBeat - b.startBeat);
    };

    const raw = [];
    if (searchParts.length === 1) {
      const notes = dedupeBeatTopNotes(searchParts[0].notes);
      for (const n of notes) {
        const m = this.findMeasureAtBeat(n.startBeat);
        raw.push({
          ...n,
          measureIndex: m?.index ?? 0,
          measureNumber: m?.number || String((m?.index ?? 0) + 1),
        });
      }
    } else {
      for (const m of this.score.measures) {
        const mEnd = m.startBeat + m.durationBeats;
        let chosenNotes = [];
        for (const part of searchParts) {
          const inMeasure = part.notes.filter(
            (n) => n.startBeat >= m.startBeat - 1e-4 && n.startBeat < mEnd - 1e-4
          );
          if (inMeasure.length > 0) {
            chosenNotes = dedupeBeatTopNotes(inMeasure);
            break;
          }
        }
        for (const n of chosenNotes) {
          raw.push({
            ...n,
            measureIndex: m.index,
            measureNumber: m.number,
          });
        }
      }
    }

    const vocalParts = this.score.parts.filter((p) => p.role === 'vocal');
    const fillMissingLyrics = (notes) => {
      if (vocalParts.length <= 1) return notes;
      return notes.map((item) => {
        if (item.lyric) return item;
        for (const vp of vocalParts) {
          const match = vp.notes.find(
            (vn) => vn.lyric && Math.abs(vn.startBeat - item.startBeat) <= 0.08
          );
          if (match) return { ...item, lyric: match.lyric };
        }
        return item;
      });
    };

    const timeline = fillMissingLyrics(raw).map((item, idx) => ({ ...item, index: idx }));
    this._cachedTimelineKey = key;
    this._cachedTimeline = timeline;
    return timeline;
  }

  findGuideNotes(beat, upcomingOnly = false) {
    const timeline = this.getGuideTimeline();
    if (timeline.length === 0) {
      return { activeNote: null, nextNote: null, activeIndex: -1, upcomingIndex: -1 };
    }

    if (!upcomingOnly) {
      for (let i = 0; i < timeline.length; i++) {
        const n = timeline[i];
        if (beat >= n.startBeat - 0.02 && beat < n.startBeat + n.durationBeats) {
          return {
            activeNote: n,
            nextNote: timeline[i + 1] || null,
            activeIndex: i,
            upcomingIndex: i,
          };
        }
      }
    }

    for (let i = 0; i < timeline.length; i++) {
      if (timeline[i].startBeat >= beat - 0.02) {
        return {
          activeNote: null,
          nextNote: timeline[i],
          activeIndex: -1,
          upcomingIndex: i,
        };
      }
    }
    return { activeNote: null, nextNote: null, activeIndex: -1, upcomingIndex: -1 };
  }
}
