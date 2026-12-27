import { AudioEngine } from './audio-engine.js?v=66';
import { inferChordsForScore, keyFifthsToRootPc, pcToName } from './chord-engine.js?v=45';
import { CryptoVault } from './crypto-vault.js?v=1';
import { parseMusicXML } from './musicxml-parser.js?v=45';
import { ScoreView } from './score-view.js?v=69';

const NOTE_NAMES = ['C', 'C#', 'D', 'Eb', 'E', 'F', 'F#', 'G', 'Ab', 'A', 'Bb', 'B'];
const SOLFEGE_MOVABLE = ['Do', 'Di', 'Re', 'Me', 'Mi', 'Fa', 'Fi', 'Sol', 'Le', 'La', 'Te', 'Ti'];

function formatMidiNote(midi) {
  const pc = ((midi % 12) + 12) % 12;
  const oct = Math.floor(midi / 12) - 1;
  return `${NOTE_NAMES[pc]}${oct}`;
}

function formatTransposedChord(chord, transpose, preferFlat) {
  if (!chord) return '—';
  const root = pcToName(chord.rootPc + transpose, preferFlat);
  const bass = typeof chord.bassPc === 'number' ? '/' + pcToName(chord.bassPc + transpose, preferFlat) : '';
  return root + (chord.quality || '') + bass;
}

class SingphonyApp {
  constructor() {
    this.engine = new AudioEngine();
    this.vault = new CryptoVault();
    this.score = null;
    this.keyInfo = null;
    this.pickLoopStep = 0; // 0 = off, 1 = picking A, 2 = picking B
    this.lastActiveMeasureIdx = -1;
    this.curRowSegments = [];
    this.lastSingingGridKey = '';
    this.lastSingingTarget = '';
    this.lastSingingActiveIdx = -1;
    this.singingRows = [];
    this.manualGridScrollUntil = 0;
    this.manualSingingScrollUntil = 0;
    this.programmaticSingingScrollUntil = 0;
    this.dragState = null;
    this.suppressNextCellClick = false;
    this.activeSongId = null;
    this.spotlightPartId = null;
    this.activeXmlText = '';
    this.viewMode = 'grid';
    this.harmonyBarOpen = false;
    this.showScoreSolfege = true;
    try {
      const savedSol = localStorage.getItem('singphony_show_solfege');
      if (savedSol === '0') this.showScoreSolfege = false;
    } catch {}
    try {
      const savedView = localStorage.getItem('singphony_view_mode');
      if (savedView === 'score' || savedView === 'grid') {
        this.viewMode = savedView;
      }
    } catch {}
    this.publicSongs = [];
    this.largeTextMode = false;
    this.showHiddenSongs = false;
    this.themeMode = 'auto';
    this.wakeLockEnabled = true;
    this.wakeLockSentinel = null;
    this.brandTapCount = 0;
    this.brandTapTimer = null;
    this.modalGuardUntil = 0;
    this.secretCooldownUntil = 0;
    try {
      this.largeTextMode = localStorage.getItem('singphony_large_text') === '1';
      this.showHiddenSongs = localStorage.getItem('singphony_show_hidden') === '1';
      this.wakeLockEnabled = localStorage.getItem('singphony_wake_lock') !== '0';
      const savedTheme = localStorage.getItem('singphony_theme');
      if (savedTheme === 'auto' || savedTheme === 'dark' || savedTheme === 'light') {
        this.themeMode = savedTheme;
      }
    } catch {
      this.largeTextMode = false;
      this.showHiddenSongs = false;
      this.themeMode = 'auto';
      this.wakeLockEnabled = true;
    }

    this.el = {
      themeColorMeta: document.getElementById('themeColorMeta'),
      themeModeBadge: document.getElementById('themeModeBadge'),
      themeModeBar: document.getElementById('themeModeBar'),
      wakeLockToggleBtn: document.getElementById('wakeLockToggleBtn'),
      wakeLockStatusBadge: document.getElementById('wakeLockStatusBadge'),
      launchSplash: document.getElementById('launchSplash'),
      brandSecretTrigger: document.getElementById('brandSecretTrigger'),
      secretStatusPill: document.getElementById('secretStatusPill'),
      modalLargeTextBtn: document.getElementById('modalLargeTextBtn'),
      lockVaultBtn: document.getElementById('lockVaultBtn'),
      vaultUnlockModal: document.getElementById('vaultUnlockModal'),
      vaultUnlockForm: document.getElementById('vaultUnlockForm'),
      vaultPasswordInput: document.getElementById('vaultPasswordInput'),
      vaultRememberCheck: document.getElementById('vaultRememberCheck'),
      vaultErrorText: document.getElementById('vaultErrorText'),
      vaultSubmitBtn: document.getElementById('vaultSubmitBtn'),
      hiddenSongsBadge: document.getElementById('hiddenSongsBadge'),
      firstLaunchModal: document.getElementById('firstLaunchModal'),
      chooseNormalTextBtn: document.getElementById('chooseNormalTextBtn'),
      chooseLargeTextBtn: document.getElementById('chooseLargeTextBtn'),
      songPickerBtn: document.getElementById('songPickerBtn'),
      activePartPill: document.getElementById('activePartPill'),
      songPartModal: document.getElementById('songPartModal'),
      closeModalBtn: document.getElementById('closeModalBtn'),
      statusBanner: document.getElementById('statusBanner'),
      publicSongList: document.getElementById('publicSongList'),

      scoreTitle: document.getElementById('scoreTitle'),
      scoreSubtitle: document.getElementById('scoreSubtitle'),
      currentMeasureLabel: document.getElementById('currentMeasureLabel'),
      totalMeasuresLabel: document.getElementById('totalMeasuresLabel'),

      guideChord: document.getElementById('guideChord'),
      guideKey: document.getElementById('guideKey'),
      guideCountIn: document.getElementById('guideCountIn'),
      karaokeWrap: document.getElementById('karaokeWrap'),
      singingGrid: document.getElementById('singingGrid'),
      viewModeGridBtn: document.getElementById('viewModeGridBtn'),
      viewModeScoreBtn: document.getElementById('viewModeScoreBtn'),
      scoreZoomBar: document.getElementById('scoreZoomBar'),
      scoreSolfegeBtn: document.getElementById('scoreSolfegeBtn'),
      scoreZoomOutBtn: document.getElementById('scoreZoomOutBtn'),
      scoreZoomInBtn: document.getElementById('scoreZoomInBtn'),
      scoreZoomLabel: document.getElementById('scoreZoomLabel'),
      scoreViewWrap: document.getElementById('scoreViewWrap'),
      scoreViewStatus: document.getElementById('scoreViewStatus'),
      osmdViewport: document.getElementById('osmdViewport'),
      osmdContainer: document.getElementById('osmdContainer'),
      scoreMeasureHighlight: document.getElementById('scoreMeasureHighlight'),
      scorePlayhead: document.getElementById('scorePlayhead'),
      harmonyBar: document.getElementById('harmonyBar'),
      harmonyDrawerBtn: document.getElementById('harmonyDrawerBtn'),
      harmonyLowBtn: document.getElementById('harmonyLowBtn'),
      harmonyHighBtn: document.getElementById('harmonyHighBtn'),
      harmonyStyleBtn: document.getElementById('harmonyStyleBtn'),
      harmonyFocusGroup: document.getElementById('harmonyFocusGroup'),
      harmonyFocusAllBtn: document.getElementById('harmonyFocusAllBtn'),
      harmonyFocusMelBtn: document.getElementById('harmonyFocusMelBtn'),
      harmonyFocusLowBtn: document.getElementById('harmonyFocusLowBtn'),
      harmonyFocusHighBtn: document.getElementById('harmonyFocusHighBtn'),
      beatDots: document.getElementById('beatDots'),
      bpmInlineVal: document.getElementById('bpmInlineVal'),
      timeSigBadge: document.getElementById('timeSigBadge'),
      heroOptionsMeta: document.getElementById('heroOptionsMeta'),

      rewindBtn: document.getElementById('rewindBtn'),
      playBtn: document.getElementById('playBtn'),
      stopBtn: document.getElementById('stopBtn'),
      countInBtn: document.getElementById('countInBtn'),
      metronomeBtn: document.getElementById('metronomeBtn'),
      loopToggleBtn: document.getElementById('loopToggleBtn'),

      partSpotlightCard: document.getElementById('partSpotlightCard'),
      partSpotlightBar: document.getElementById('partSpotlightBar'),
      spotlightHint: document.getElementById('spotlightHint'),

      bpmValue: document.getElementById('bpmValue'),
      bpmSlider: document.getElementById('bpmSlider'),
      resetTempoBtn: document.getElementById('resetTempoBtn'),
      transposeValue: document.getElementById('transposeValue'),
      transposeSlider: document.getElementById('transposeSlider'),

      loopRangeBadge: document.getElementById('loopRangeBadge'),
      setHereABtn: document.getElementById('setHereABtn'),
      setHereBBtn: document.getElementById('setHereBBtn'),
      pickLoopBtn: document.getElementById('pickLoopBtn'),
      clearLoopBtn: document.getElementById('clearLoopBtn'),
      loopStartInput: document.getElementById('loopStartInput'),
      loopEndInput: document.getElementById('loopEndInput'),
      loopSettingsDrawer: document.getElementById('loopSettingsDrawer'),
      cueJumpWrap: document.getElementById('cueJumpWrap'),
      cueJumpCount: document.getElementById('cueJumpCount'),
      cueJumpBar: document.getElementById('cueJumpBar'),
      loopHint: document.getElementById('loopHint'),
      measureGrid: document.getElementById('measureGrid'),

      partCountBadge: document.getElementById('partCountBadge'),
      partsList: document.getElementById('partsList'),

      chordBackingToggle: document.getElementById('chordBackingToggle'),
      chordPatternSelect: document.getElementById('chordPatternSelect'),
      chordVolValue: document.getElementById('chordVolValue'),
      chordVolSlider: document.getElementById('chordVolSlider'),
      chordSourceHint: document.getElementById('chordSourceHint'),
    };

    this.initSingingRows();
    this.applyThemeMode(this.themeMode, false);
    this.applyLargeTextMode(this.largeTextMode, false);
    this.syncSecretBrandUI();
    this.bindEvents();
    this.initWakeLock();
    this.bindMeasureGridDrag();
    this.registerServiceWorker();
    this.initLaunchSplash();
    this.loadPublicLibrary();
  }

  registerServiceWorker() {
    if (!('serviceWorker' in navigator)) return;
    const hadController = Boolean(navigator.serviceWorker.controller);
    let reloading = false;

    navigator.serviceWorker.addEventListener('controllerchange', () => {
      if (!hadController || reloading || this.engine.isPlaying) return;
      reloading = true;
      window.location.reload();
    });

    navigator.serviceWorker.register('./sw.js', { updateViaCache: 'none' }).then((reg) => {
      reg.update().catch(() => {});
      document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'visible') {
          reg.update().catch(() => {});
        }
      });
    }).catch(() => {});
  }

  showStatus(msg, isError = false) {
    this.el.statusBanner.textContent = msg;
    this.el.statusBanner.classList.toggle('error', isError);
    this.el.statusBanner.classList.remove('hidden');
    clearTimeout(this.statusTimer);
    this.statusTimer = setTimeout(() => {
      this.el.statusBanner.classList.add('hidden');
    }, 4500);
  }

  bindEvents() {
    this.engine.onStateChange = (playing) => {
      this.el.playBtn.textContent = playing ? '⏸ 暫停' : '▶ 開始播放';
      this.el.playBtn.classList.toggle('playing', playing);
      if (playing && this.wakeLockEnabled) {
        this.requestWakeLock();
      }
    };

    this.engine.onProgress = (info) => this.renderProgress(info);

    this.el.playBtn.addEventListener('click', () => this.engine.play());
    this.el.stopBtn.addEventListener('click', () => this.engine.stop());
    this.scoreView = new ScoreView({
      wrapEl: this.el.scoreViewWrap,
      statusEl: this.el.scoreViewStatus,
      viewportEl: this.el.osmdViewport,
      containerEl: this.el.osmdContainer,
      highlightEl: this.el.scoreMeasureHighlight,
      playheadEl: this.el.scorePlayhead,
      zoomLabelEl: this.el.scoreZoomLabel,
      onMeasureClick: (srcIdx) => this.seekToSourceMeasure(srcIdx),
    });
    this.el.viewModeGridBtn?.addEventListener('click', () => this.setViewMode('grid'));
    this.el.viewModeScoreBtn?.addEventListener('click', () => this.setViewMode('score'));
    const syncSolfegeBtn = () => {
      if (this.el.scoreSolfegeBtn) {
        this.el.scoreSolfegeBtn.classList.toggle('active', this.showScoreSolfege);
        this.el.scoreSolfegeBtn.setAttribute('aria-pressed', String(this.showScoreSolfege));
      }
      this.el.karaokeWrap?.classList.toggle('hide-solfege', !this.showScoreSolfege);
    };
    syncSolfegeBtn();
    this.el.scoreSolfegeBtn?.addEventListener('click', () => {
      this.showScoreSolfege = !this.showScoreSolfege;
      try {
        localStorage.setItem('singphony_show_solfege', this.showScoreSolfege ? '1' : '0');
      } catch {}
      syncSolfegeBtn();
      if (this.viewMode === 'score') this.renderActiveScoreView();
    });
    this.el.scoreZoomOutBtn?.addEventListener('click', () => this.scoreView?.setZoom(this.scoreView.zoom - 0.1));
    this.el.scoreZoomInBtn?.addEventListener('click', () => this.scoreView?.setZoom(this.scoreView.zoom + 0.1));
    this.el.harmonyDrawerBtn?.addEventListener('click', () => {
      this.harmonyBarOpen = !this.harmonyBarOpen;
      this.el.harmonyBar?.classList.toggle('hidden', !this.harmonyBarOpen);
      this.el.harmonyDrawerBtn.setAttribute('aria-expanded', String(this.harmonyBarOpen));
      const anyOn = this.engine.harmonyLow || this.engine.harmonyHigh;
      const baseLbl = anyOn
        ? `${this.engine.harmonyLow && this.engine.harmonyHigh ? '低+高' : this.engine.harmonyLow ? '低' : '高'}`
        : '和音';
      this.el.harmonyDrawerBtn.textContent = `${baseLbl} ${this.harmonyBarOpen ? '◂' : '▸'}`;
      this.el.harmonyDrawerBtn.classList.toggle('active', this.harmonyBarOpen || anyOn);
    });
    this.el.harmonyLowBtn?.addEventListener('click', () =>
      this.setHarmony(!this.engine.harmonyLow, this.engine.harmonyHigh, this.engine.harmonyFocus)
    );
    this.el.harmonyHighBtn?.addEventListener('click', () =>
      this.setHarmony(this.engine.harmonyLow, !this.engine.harmonyHigh, this.engine.harmonyFocus)
    );
    this.el.harmonyStyleBtn?.addEventListener('click', () => {
      const nextStyle = this.engine.harmonyStyle === 'modern' ? 'classic' : 'modern';
      this.setHarmony(this.engine.harmonyLow, this.engine.harmonyHigh, this.engine.harmonyFocus, nextStyle);
    });
    this.el.harmonyFocusAllBtn?.addEventListener('click', () =>
      this.setHarmony(this.engine.harmonyLow, this.engine.harmonyHigh, 'all')
    );
    this.el.harmonyFocusMelBtn?.addEventListener('click', () =>
      this.setHarmony(this.engine.harmonyLow, this.engine.harmonyHigh, 'melody')
    );
    this.el.harmonyFocusLowBtn?.addEventListener('click', () =>
      this.setHarmony(this.engine.harmonyLow, this.engine.harmonyHigh, 'low')
    );
    this.el.harmonyFocusHighBtn?.addEventListener('click', () =>
      this.setHarmony(this.engine.harmonyLow, this.engine.harmonyHigh, 'high')
    );
    if (this.viewMode === 'score') {
      this.setViewMode('score', false);
    }
    window.addEventListener('resize', () => {
      if (this.viewMode === 'score') this.scoreView?.refreshLayout();
    });
    this.el.rewindBtn.addEventListener('click', () => {
      const target = this.engine.loopEnabled ? this.engine.loopStartMeasure : 0;
      this.engine.seekToMeasure(target);
    });

    this.el.countInBtn.addEventListener('click', () => {
      this.engine.countInEnabled = !this.engine.countInEnabled;
      this.el.countInBtn.classList.toggle('active', this.engine.countInEnabled);
      this.el.countInBtn.setAttribute('aria-pressed', String(this.engine.countInEnabled));
    });

    this.el.metronomeBtn.addEventListener('click', () => {
      this.engine.metronomeEnabled = !this.engine.metronomeEnabled;
      this.el.metronomeBtn.classList.toggle('active', this.engine.metronomeEnabled);
      this.el.metronomeBtn.setAttribute('aria-pressed', String(this.engine.metronomeEnabled));
    });

    this.el.loopToggleBtn.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      this.setLoopEnabled(!this.engine.loopEnabled);
    });

    this.el.bpmSlider.addEventListener('input', (e) => this.updateBpm(Number(e.target.value)));
    document.querySelectorAll('[data-bpm-delta]').forEach((btn) => {
      btn.addEventListener('click', () => {
        this.updateBpm(this.engine.bpm + Number(btn.dataset.bpmDelta));
      });
    });
    this.el.resetTempoBtn.addEventListener('click', () => {
      this.updateBpm(this.score?.defaultBpm || 72);
    });

    this.el.transposeSlider.addEventListener('input', (e) => this.updateTranspose(Number(e.target.value)));
    document.querySelectorAll('[data-transpose-delta]').forEach((btn) => {
      btn.addEventListener('click', () => {
        this.updateTranspose(this.engine.transpose + Number(btn.dataset.transposeDelta));
      });
    });

    this.el.loopStartInput.addEventListener('change', () => this.applyLoopInputs());
    this.el.loopEndInput.addEventListener('change', () => this.applyLoopInputs());

    this.el.setHereABtn.addEventListener('click', () => this.setCurrentMeasureAsLoopEdge('A'));
    this.el.setHereBBtn.addEventListener('click', () => this.setCurrentMeasureAsLoopEdge('B'));

    this.el.pickLoopBtn.addEventListener('click', () => {
      this.pickLoopStep = this.pickLoopStep === 0 ? 1 : 0;
      this.updatePickLoopUI();
    });

    this.el.clearLoopBtn.addEventListener('click', () => {
      if (!this.score) return;
      this.pickLoopStep = 0;
      this.updatePickLoopUI();
      this.engine.setLoopRange(0, this.score.measures.length - 1);
      this.setLoopEnabled(false);
      this.syncLoopInputs();
      this.renderMeasureGrid();
    });

    this.el.chordBackingToggle.addEventListener('click', () => {
      this.engine.chordBackingEnabled = !this.engine.chordBackingEnabled;
      this.el.chordBackingToggle.classList.toggle('active', this.engine.chordBackingEnabled);
      this.el.chordBackingToggle.textContent = this.engine.chordBackingEnabled ? '和弦伴奏' : '和弦伴奏：關';
      this.el.chordBackingToggle.setAttribute('aria-pressed', String(this.engine.chordBackingEnabled));
    });

    this.el.chordPatternSelect.addEventListener('change', (e) => {
      this.engine.chordPattern = e.target.value;
    });

    this.el.chordVolSlider.addEventListener('input', (e) => {
      const pct = Number(e.target.value);
      this.engine.chordVolume = pct / 100;
      this.el.chordVolValue.textContent = `${pct}%`;
    });

    if (this.el.themeModeBar) {
      this.el.themeModeBar.querySelectorAll('[data-theme-opt]').forEach((btn) => {
        btn.addEventListener('click', () => {
          this.applyThemeMode(btn.dataset.themeOpt || 'auto', true);
        });
      });
    }
    if (this.el.wakeLockToggleBtn) {
      this.el.wakeLockToggleBtn.addEventListener('click', () => {
        this.setWakeLockEnabled(!this.wakeLockEnabled, true);
      });
    }
    if (window.matchMedia) {
      const mq = window.matchMedia('(prefers-color-scheme: light)');
      const onOsThemeChange = () => {
        if (this.themeMode === 'auto') this.applyThemeMode('auto', false);
      };
      if (typeof mq.addEventListener === 'function') mq.addEventListener('change', onOsThemeChange);
      else if (typeof mq.addListener === 'function') mq.addListener(onOsThemeChange);
    }

    this.el.songPickerBtn.addEventListener('click', () => this.openSongModal(true));
    if (this.el.modalLargeTextBtn) {
      this.el.modalLargeTextBtn.addEventListener('click', () => {
        this.applyLargeTextMode(!this.largeTextMode, true);
      });
    }
    if (this.el.lockVaultBtn) {
      this.el.lockVaultBtn.addEventListener('click', () => this.lockVault());
    }
    if (this.el.vaultUnlockForm) {
      this.el.vaultUnlockForm.addEventListener('submit', (e) => {
        e.preventDefault();
        this.handleVaultUnlockSubmit();
      });
    }
    if (this.el.brandSecretTrigger) {
      this.el.brandSecretTrigger.addEventListener('click', () => this.handleBrandTap());
    }
    if (this.el.secretStatusPill) {
      this.el.secretStatusPill.addEventListener('click', (e) => {
        if (!this.showHiddenSongs) return;
        e.preventDefault();
        e.stopPropagation();
        this.openSongModal(true);
      });
    }
    if (this.el.chooseNormalTextBtn) {
      this.el.chooseNormalTextBtn.addEventListener('click', () => this.finishFirstLaunchChoice(false));
    }
    if (this.el.chooseLargeTextBtn) {
      this.el.chooseLargeTextBtn.addEventListener('click', () => this.finishFirstLaunchChoice(true));
    }
    this.el.closeModalBtn.addEventListener('click', () => this.openSongModal(false));
    this.el.songPartModal.addEventListener('click', (e) => {
      if (e.target === this.el.songPartModal && Date.now() >= (this.modalGuardUntil || 0)) {
        this.openSongModal(false);
      }
    });

    window.addEventListener('keydown', (e) => {
      if (e.code === 'Escape' && !this.el.songPartModal.classList.contains('hidden')) {
        this.openSongModal(false);
        return;
      }
      if (e.code === 'Space' && !['INPUT', 'SELECT', 'TEXTAREA'].includes(document.activeElement?.tagName)) {
        e.preventDefault();
        this.engine.play();
      }
    });
  }

  applyThemeMode(mode, persist = true) {
    const clean = mode === 'dark' || mode === 'light' ? mode : 'auto';
    this.themeMode = clean;
    const osLight = Boolean(window.matchMedia && window.matchMedia('(prefers-color-scheme: light)').matches);
    const effective = clean === 'auto' ? (osLight ? 'light' : 'dark') : clean;
    document.documentElement.dataset.theme = effective;
    if (this.el.themeColorMeta) {
      this.el.themeColorMeta.content = effective === 'light' ? '#f3f5fa' : '#0d0f17';
    }
    if (this.el.themeModeBadge) {
      this.el.themeModeBadge.textContent =
        clean === 'auto' ? `跟隨手機 (${effective === 'light' ? '淺' : '深'})` : clean === 'light' ? '淺色模式' : '深色模式';
    }
    if (this.el.themeModeBar) {
      this.el.themeModeBar.querySelectorAll('[data-theme-opt]').forEach((btn) => {
        const active = btn.dataset.themeOpt === clean;
        btn.classList.toggle('active', active);
        btn.setAttribute('aria-pressed', String(active));
      });
    }
    if (persist) {
      try {
        localStorage.setItem('singphony_theme', clean);
      } catch {
        // Ignore storage restrictions
      }
    }
  }

  isWakeLockSupported() {
    return (
      typeof navigator !== 'undefined' &&
      'wakeLock' in navigator &&
      typeof navigator.wakeLock?.request === 'function'
    );
  }

  updateWakeLockUI() {
    const btn = this.el.wakeLockToggleBtn;
    const badge = this.el.wakeLockStatusBadge;
    const supported = this.isWakeLockSupported();

    if (!supported) {
      if (btn) {
        btn.disabled = true;
        btn.classList.remove('active');
        btn.setAttribute('aria-pressed', 'false');
        btn.textContent = '防休眠：不支援';
      }
      if (badge) badge.textContent = '瀏覽器不支援';
      return;
    }

    const active = Boolean(this.wakeLockEnabled);
    if (btn) {
      btn.disabled = false;
      btn.classList.toggle('active', active);
      btn.setAttribute('aria-pressed', String(active));
      btn.textContent = active ? '防休眠：開' : '防休眠：關';
    }
    if (badge) {
      if (!active) {
        badge.textContent = '已關閉';
      } else if (this.wakeLockSentinel && !this.wakeLockSentinel.released) {
        badge.textContent = '恆亮中';
      } else {
        badge.textContent = '待啟用';
      }
    }
  }

  async requestWakeLock() {
    if (!this.wakeLockEnabled || !this.isWakeLockSupported()) {
      this.updateWakeLockUI();
      return false;
    }
    if (document.visibilityState !== 'visible') {
      this.updateWakeLockUI();
      return false;
    }
    if (this.wakeLockSentinel && !this.wakeLockSentinel.released) {
      this.updateWakeLockUI();
      return true;
    }
    try {
      const sentinel = await navigator.wakeLock.request('screen');
      if (!this.wakeLockEnabled) {
        await sentinel.release().catch(() => {});
        this.updateWakeLockUI();
        return false;
      }
      this.wakeLockSentinel = sentinel;
      sentinel.addEventListener('release', () => {
        if (this.wakeLockSentinel === sentinel) {
          this.wakeLockSentinel = null;
          this.updateWakeLockUI();
        }
      });
      this.updateWakeLockUI();
      return true;
    } catch {
      this.updateWakeLockUI();
      return false;
    }
  }

  async releaseWakeLock() {
    const sentinel = this.wakeLockSentinel;
    this.wakeLockSentinel = null;
    if (sentinel) {
      try {
        await sentinel.release();
      } catch {
        // Ignore release errors
      }
    }
    this.updateWakeLockUI();
  }

  setWakeLockEnabled(enabled, persist = true) {
    this.wakeLockEnabled = Boolean(enabled);
    if (persist) {
      try {
        localStorage.setItem('singphony_wake_lock', this.wakeLockEnabled ? '1' : '0');
      } catch {
        // Ignore storage restrictions
      }
    }
    if (this.wakeLockEnabled) {
      this.requestWakeLock();
    } else {
      this.releaseWakeLock();
    }
    this.updateWakeLockUI();
  }

  initWakeLock() {
    this.updateWakeLockUI();
    if (!this.isWakeLockSupported()) return;

    if (this.wakeLockEnabled) {
      this.requestWakeLock();
    }

    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState === 'visible' && this.wakeLockEnabled) {
        this.requestWakeLock();
      }
    });

    const retryOnGesture = () => {
      if (this.wakeLockEnabled && (!this.wakeLockSentinel || this.wakeLockSentinel.released)) {
        this.requestWakeLock();
      }
    };
    window.addEventListener('pointerdown', retryOnGesture, { passive: true });
    window.addEventListener('keydown', retryOnGesture, { passive: true });
  }

  openSongModal(show) {
    if (show) {
      this.modalGuardUntil = Date.now() + 750;
    }
    this.el.songPartModal.classList.toggle('hidden', !show);
  }

  applyLargeTextMode(enabled, persist = true) {
    this.largeTextMode = Boolean(enabled);
    document.body.classList.toggle('large-text-mode', this.largeTextMode);
    if (this.el.modalLargeTextBtn) {
      this.el.modalLargeTextBtn.classList.toggle('active', this.largeTextMode);
      this.el.modalLargeTextBtn.setAttribute('aria-pressed', String(this.largeTextMode));
      this.el.modalLargeTextBtn.textContent = this.largeTextMode
        ? '✅ 已啟用大字模式（點此切回標準字體）'
        : '🔍 使用大字模式';
    }
    if (persist) {
      try {
        localStorage.setItem('singphony_large_text', this.largeTextMode ? '1' : '0');
        localStorage.setItem('singphony_text_onboarded', '1');
      } catch {
        // Ignore storage restrictions
      }
      if (this.score) {
        this.engine.emitProgress(this.engine.getCurrentBeat());
      }
    }
    this.updateSingingGridHeight();
  }

  initLaunchSplash() {
    const splash = this.el.launchSplash;
    if (!splash) {
      this.maybePromptFirstLaunch();
      return;
    }

    let dismissed = false;
    let splashTimer = null;
    const dismiss = () => {
      if (dismissed) return;
      dismissed = true;
      clearTimeout(splashTimer);
      splash.classList.add('is-leaving');
      setTimeout(() => {
        splash.classList.add('hidden');
        this.maybePromptFirstLaunch();
      }, 280);
    };

    splashTimer = setTimeout(dismiss, 2500);
    splash.addEventListener('pointerdown', dismiss, { once: true });
    splash.addEventListener('click', dismiss, { once: true });
  }

  maybePromptFirstLaunch() {
    if (!this.el.firstLaunchModal) return;
    if (!this.vault.isUnlocked()) return;
    let needsPrompt = false;
    try {
      needsPrompt =
        localStorage.getItem('singphony_text_onboarded') !== '1' &&
        localStorage.getItem('singphony_large_text') === null;
    } catch {
      needsPrompt = false;
    }
    if (needsPrompt) {
      this.el.firstLaunchModal.classList.remove('hidden');
    }
  }

  finishFirstLaunchChoice(useLargeText) {
    this.applyLargeTextMode(useLargeText, true);
    if (this.el.firstLaunchModal) {
      this.el.firstLaunchModal.classList.add('hidden');
    }
    this.showStatus(
      useLargeText
        ? '已啟用大字模式（日後可於「選歌選單」內更改）'
        : '已使用標準字體（日後可於「選歌選單」內更改）'
    );
  }

  syncSecretBrandUI() {
    if (this.el.brandSecretTrigger) {
      this.el.brandSecretTrigger.classList.toggle('has-secret-unlocked', this.showHiddenSongs);
    }
    if (this.el.secretStatusPill) {
      if (this.showHiddenSongs) {
        this.el.secretStatusPill.textContent = '🔓 隱藏';
        this.el.secretStatusPill.classList.remove('is-counting', 'hidden');
      } else {
        this.el.secretStatusPill.classList.add('hidden');
        this.el.secretStatusPill.classList.remove('is-counting');
      }
    }
  }

  triggerSecretVisualFeedback(unlocked) {
    const triggerEl = this.el.brandSecretTrigger;
    if (triggerEl) {
      triggerEl.classList.remove('secret-warmup', 'secret-unlocked-flash', 'secret-locked-flash');
      void triggerEl.offsetWidth;
      triggerEl.classList.add(unlocked ? 'secret-unlocked-flash' : 'secret-locked-flash');
    }
    if (this.el.hiddenSongsBadge && unlocked) {
      this.el.hiddenSongsBadge.classList.remove('secret-badge-pop');
      void this.el.hiddenSongsBadge.offsetWidth;
      this.el.hiddenSongsBadge.classList.add('secret-badge-pop');
    }
  }

  handleBrandTap() {
    if (Date.now() < this.secretCooldownUntil) return;
    this.brandTapCount += 1;
    clearTimeout(this.brandTapTimer);
    if (this.brandTapCount >= 7) {
      this.brandTapCount = 0;
      this.secretCooldownUntil = Date.now() + 750;
      this.showHiddenSongs = !this.showHiddenSongs;
      try {
        localStorage.setItem('singphony_show_hidden', this.showHiddenSongs ? '1' : '0');
      } catch {
        // Ignore storage restrictions
      }
      this.syncSecretBrandUI();
      this.renderPublicLibrary();
      this.triggerSecretVisualFeedback(this.showHiddenSongs);
      if (typeof navigator !== 'undefined' && typeof navigator.vibrate === 'function') {
        navigator.vibrate(this.showHiddenSongs ? [40, 45, 85] : [35]);
      }
      if (this.showHiddenSongs) {
        this.openSongModal(true);
      }
      return;
    }
    if (this.brandTapCount >= 5) {
      const remain = 7 - this.brandTapCount;
      if (this.el.secretStatusPill) {
        this.el.secretStatusPill.textContent = `· ${remain}`;
        this.el.secretStatusPill.classList.add('is-counting');
        this.el.secretStatusPill.classList.remove('hidden');
      }
      if (this.el.brandSecretTrigger) {
        this.el.brandSecretTrigger.classList.remove('secret-warmup');
        void this.el.brandSecretTrigger.offsetWidth;
        this.el.brandSecretTrigger.classList.add('secret-warmup');
      }
      if (typeof navigator !== 'undefined' && typeof navigator.vibrate === 'function') {
        navigator.vibrate(14);
      }
    }
    this.brandTapTimer = setTimeout(() => {
      this.brandTapCount = 0;
      this.syncSecretBrandUI();
    }, 2200);
  }

  getVisibleSongs() {
    return this.showHiddenSongs
      ? this.publicSongs
      : this.publicSongs.filter((s) => !s.hidden);
  }

  showVaultUnlockModal(errorMsg = '') {
    if (!this.el.vaultUnlockModal) return;
    if (this.el.vaultErrorText) {
      this.el.vaultErrorText.textContent = errorMsg;
      this.el.vaultErrorText.classList.toggle('hidden', !errorMsg);
    }
    this.el.vaultUnlockModal.classList.remove('hidden');
    if (this.el.vaultPasswordInput) {
      this.el.vaultPasswordInput.focus();
    }
  }

  hideVaultUnlockModal() {
    if (!this.el.vaultUnlockModal) return;
    this.el.vaultUnlockModal.classList.add('hidden');
    if (this.el.vaultErrorText) {
      this.el.vaultErrorText.textContent = '';
      this.el.vaultErrorText.classList.add('hidden');
    }
  }

  lockVault() {
    this.engine.stop();
    this.vault.clearPassword();
    this.publicSongs = [];
    this.score = null;
    this.activeSongId = null;
    this.activeXmlText = '';
    this.el.scoreTitle.textContent = '已鎖定';
    this.el.scoreSubtitle.textContent = '請輸入密碼解鎖曲庫';
    this.renderPublicLibrary();
    this.openSongModal(false);
    if (this.el.vaultPasswordInput) this.el.vaultPasswordInput.value = '';
    this.showVaultUnlockModal('');
    this.showStatus('已鎖定並清除此裝置的密碼');
  }

  async handleVaultUnlockSubmit() {
    const pwd = this.el.vaultPasswordInput ? this.el.vaultPasswordInput.value : '';
    const remember = this.el.vaultRememberCheck ? this.el.vaultRememberCheck.checked : true;
    const submitBtn = this.el.vaultSubmitBtn;
    if (submitBtn) {
      submitBtn.disabled = true;
      submitBtn.textContent = '解密中…';
    }
    if (this.el.vaultErrorText) {
      this.el.vaultErrorText.classList.add('hidden');
    }
    try {
      const songs = await this.vault.unlock(pwd, remember);
      this.publicSongs = songs;
      this.hideVaultUnlockModal();
      await this.finishLoadingPublicSongs();
      this.maybePromptFirstLaunch();
    } catch (err) {
      this.showVaultUnlockModal(err.message || '解密失敗，請檢查密碼。');
    } finally {
      if (submitBtn) {
        submitBtn.disabled = false;
        submitBtn.textContent = '🔓 解鎖並進入';
      }
    }
  }

  async loadPublicLibrary() {
    const savedPwd = this.vault.getSavedPassword();
    if (savedPwd) {
      try {
        this.publicSongs = await this.vault.unlock(savedPwd, true);
        this.hideVaultUnlockModal();
        await this.finishLoadingPublicSongs();
        return;
      } catch (err) {
        const isWrongPwd = (err.message || '').includes('密碼錯誤');
        if (isWrongPwd) {
          this.vault.clearPassword();
        }
        this.el.scoreTitle.textContent = '請解鎖曲庫';
        this.el.scoreSubtitle.textContent = '曲庫已加密';
        this.showVaultUnlockModal(isWrongPwd ? '已儲存的密碼已失效，請重新輸入。' : (err.message || ''));
        return;
      }
    }
    this.el.scoreTitle.textContent = '請解鎖曲庫';
    this.el.scoreSubtitle.textContent = '曲庫已加密';
    this.showVaultUnlockModal('');
  }

  async finishLoadingPublicSongs() {
    this.renderPublicLibrary();
    const visibleSongs = this.getVisibleSongs();
    if (visibleSongs.length > 0 && !this.score) {
      let lastSongId = null;
      try {
        lastSongId = localStorage.getItem('singphony_last_song_id');
      } catch {}
      const initialSong =
        (lastSongId && visibleSongs.find((s) => s.id === lastSongId)) || visibleSongs[0];
      await this.openLibrarySong(initialSong, false);
    } else if (visibleSongs.length === 0) {
      this.openSongModal(true);
      this.el.scoreTitle.textContent = '尚未有歌曲';
      this.el.scoreSubtitle.textContent = '請先於本機匯入樂譜並推上曲庫';
    }
  }

  renderPublicLibrary() {
    const frag = document.createDocumentFragment();
    const visibleSongs = this.getVisibleSongs();
    if (this.el.hiddenSongsBadge) {
      this.el.hiddenSongsBadge.classList.toggle('hidden', !this.showHiddenSongs);
    }
    if (visibleSongs.length === 0) {
      const empty = document.createElement('div');
      empty.className = 'hint-text';
      empty.textContent = '目前曲庫尚未加入歌曲，請先使用本機 Yazi (s a) 匯入並推上曲庫。';
      frag.appendChild(empty);
    } else {
      visibleSongs.forEach((song) => {
        const row = document.createElement('div');
        row.className = `song-row${this.activeSongId === song.id ? ' active' : ''}`;
        row.innerHTML = `<div class="song-info"><div class="song-name"></div><div class="song-meta"></div></div><div class="song-actions"><button type="button" class="mini-btn role-vocal">▶ 練唱</button></div>`;
        const nameEl = row.querySelector('.song-name');
        nameEl.textContent = song.title;
        if (song.hidden && this.showHiddenSongs) {
          const tag = document.createElement('span');
          tag.className = 'song-hidden-tag';
          tag.textContent = '🔒 隱藏';
          nameEl.appendChild(tag);
        }
        row.querySelector('.song-meta').textContent = song.subtitle || `${song.measuresCount || '?'} 小節`;
        row.querySelector('button').addEventListener('click', () => this.openLibrarySong(song, true));
        frag.appendChild(row);
      });
      if (this.showHiddenSongs && !this.publicSongs.some((s) => Boolean(s.hidden))) {
        const note = document.createElement('div');
        note.className = 'hint-text';
        note.textContent = '已解鎖隱藏歌單模式（目前尚未有隱藏曲目，可用 Yazi s h 匯入）。';
        frag.appendChild(note);
      }
    }
    this.el.publicSongList.innerHTML = '';
    this.el.publicSongList.appendChild(frag);
  }

  async openLibrarySong(song, closeAfter = true) {
    try {
      const xmlText = await this.vault.fetchAndDecryptText(song.file);
      this.activeSongId = song.id;
      this.activeXmlText = xmlText;
      if (closeAfter) {
        try {
          localStorage.setItem('singphony_last_song_id', song.id);
        } catch {}
      }
      const parsed = parseMusicXML(xmlText, song.title);
      if (song.defaultBpm) parsed.defaultBpm = song.defaultBpm;
      this.loadScore(parsed);
      if (this.viewMode === 'score' && this.scoreView) {
        this.renderActiveScoreView();
      }
      this.renderPublicLibrary();
      if (closeAfter) {
        this.openSongModal(false);
        this.showStatus(`已載入「${parsed.title}」`);
      }
    } catch (err) {
      this.showStatus(err.message || '載入歌曲失敗', true);
    }
  }

  loadScore(score) {
    this.score = score;
    this.keyInfo = inferChordsForScore(score);
    this.engine.setScore(score);
    this.engine.setTranspose(0);
    this.engine.setLoopRange(0, Math.max(0, score.measures.length - 1));
    this.setLoopEnabled(false);
    this.pickLoopStep = 0;
    this.lastActiveMeasureIdx = -1;
    this.spotlightPartId = null;
    this.harmonyBarOpen = false;
    this.setHarmony(false, false, 'all', 'classic', false);
    const isSingleVoice = score.parts.length === 1;
    if (this.el.harmonyDrawerBtn) {
      this.el.harmonyDrawerBtn.classList.toggle('hidden', !isSingleVoice);
      this.el.harmonyDrawerBtn.setAttribute('aria-expanded', 'false');
    }
    if (this.el.harmonyBar) {
      this.el.harmonyBar.classList.add('hidden');
    }
    if (this.el.loopSettingsDrawer) this.el.loopSettingsDrawer.open = false;

    this.el.scoreTitle.textContent = score.title;
    this.el.scoreSubtitle.textContent = score.subtitle;
    this.el.activePartPill.classList.toggle('hidden', score.parts.length < 2);
    this.el.activePartPill.textContent = '全體';
    this.el.totalMeasuresLabel.textContent = String(score.measures.length);
    this.el.loopStartInput.max = String(score.measures.length);
    this.el.loopEndInput.max = String(score.measures.length);

    this.updateBpm(score.defaultBpm);
    this.updateTranspose(0);

    // Restore previously chosen choir/vocal part (or harmony settings) for this song
    if (score.parts.length >= 2 && this.activeSongId) {
      try {
        const savedMap = JSON.parse(localStorage.getItem('singphony_part_by_song') || '{}');
        const savedPartId = savedMap?.[this.activeSongId];
        if (savedPartId && score.parts.some((p) => p.id === savedPartId)) {
          this.applySpotlight(savedPartId);
        }
      } catch {}
    } else if (score.parts.length === 1 && this.activeSongId) {
      try {
        const hMap = JSON.parse(localStorage.getItem('singphony_harmony_by_song') || '{}');
        const savedH = hMap?.[this.activeSongId];
        if (savedH && typeof savedH === 'object') {
          this.setHarmony(savedH.low, savedH.high, savedH.focus || 'all', savedH.style || 'classic', false);
        }
      } catch {}
    }
    this.syncLoopInputs();
    this.updatePickLoopUI();
    this.renderSpotlight();
    this.renderParts();
    this.renderKaraokeStrip();
    this.renderCueJumpBar();
    this.renderMeasureGrid();
    this.renderChordSourceHint();
    this.engine.emitProgress(0);
  }

  updateBpm(val) {
    this.engine.setBpm(val);
    this.el.bpmValue.textContent = String(this.engine.bpm);
    this.el.bpmInlineVal.textContent = `${this.engine.bpm} BPM`;
    this.el.bpmSlider.value = String(this.engine.bpm);
    if (this.el.heroOptionsMeta) {
      this.el.heroOptionsMeta.textContent = `${this.engine.bpm} BPM · ${this.el.timeSigBadge.textContent}`;
    }
  }

  updateTranspose(val) {
    this.engine.setTranspose(val);
    const t = this.engine.transpose;
    this.el.transposeValue.textContent = t === 0 ? '0 半音' : `${t > 0 ? '+' : ''}${t} 半音`;
    this.el.transposeSlider.value = String(t);

    if (this.score) {
      this.updateGuideKey(this.lastKeyMeasureIdx || 0);
      this.renderKaraokeStrip();
      this.renderMeasureGrid();
      this.engine.emitProgress(this.engine.getCurrentBeat());
      if (this.viewMode === 'score') this.renderActiveScoreView();
    }
  }

  keyAtMeasure(idx) {
    const m = this.score?.measures?.[idx];
    return {
      fifths: m?.keyFifths ?? this.score.keyFifths,
      mode: m?.keyMode ?? this.score.keyMode,
    };
  }

  updateGuideKey(idx) {
    if (!this.score) return;
    this.lastKeyMeasureIdx = idx;
    const { fifths, mode } = this.keyAtMeasure(idx);
    const rootName = pcToName(keyFifthsToRootPc(fifths, mode) + this.engine.transpose, fifths < 0);
    this.el.guideKey.textContent = `(${rootName}${mode === 'minor' ? '小調' : '大調'})`;
  }

  setLoopEnabled(enabled) {
    this.engine.loopEnabled = enabled;
    this.el.loopToggleBtn.classList.toggle('active', enabled);
    this.el.loopToggleBtn.textContent = `循環：${enabled ? '開' : '關'}`;
    this.el.loopToggleBtn.setAttribute('aria-pressed', String(enabled));
    this.updateLoopRangeBadge();
    this.renderMeasureGrid();
    this.lastSingingGridKey = '';
    if (this.score) this.engine.emitProgress(this.engine.getCurrentBeat());
  }

  updateLoopRangeBadge() {
    if (!this.score) return;
    if (!this.engine.loopEnabled) {
      this.el.loopRangeBadge.textContent = '全曲';
      return;
    }
    const a = this.score.measures[this.engine.loopStartMeasure]?.number || String(this.engine.loopStartMeasure + 1);
    const b = this.score.measures[this.engine.loopEndMeasure]?.number || String(this.engine.loopEndMeasure + 1);
    const count = this.engine.loopEndMeasure - this.engine.loopStartMeasure + 1;
    this.el.loopRangeBadge.textContent = a === b ? `B${a} 單小節` : `B${a}～B${b}（${count} 小節）`;
  }

  setCurrentMeasureAsLoopEdge(edge) {
    if (!this.score) return;
    const cur = Math.max(0, this.lastActiveMeasureIdx);
    let a = this.engine.loopStartMeasure;
    let b = this.engine.loopEndMeasure;
    if (edge === 'A') {
      a = cur;
      if (b < a) b = a;
    } else {
      b = cur;
      if (a > b) a = b;
    }
    this.engine.setLoopRange(a, b);
    this.syncLoopInputs();
    this.setLoopEnabled(true);
    const mNum = this.score.measures[cur]?.number || String(cur + 1);
    this.showStatus(`已將 B${mNum} 設為循環${edge === 'A' ? '起點 (A)' : '終點 (B)'}`);
  }

  applyLoopInputs() {
    if (!this.score) return;
    const max = this.score.measures.length;
    const a = Math.max(1, Math.min(max, parseInt(this.el.loopStartInput.value, 10) || 1));
    const b = Math.max(a, Math.min(max, parseInt(this.el.loopEndInput.value, 10) || a));
    this.engine.setLoopRange(a - 1, b - 1);
    this.syncLoopInputs();
    this.setLoopEnabled(true);
  }

  syncLoopInputs() {
    this.el.loopStartInput.value = String(this.engine.loopStartMeasure + 1);
    this.el.loopEndInput.value = String(this.engine.loopEndMeasure + 1);
  }

  updatePickLoopUI() {
    this.el.pickLoopBtn.classList.toggle('active', this.pickLoopStep > 0);
    this.el.loopHint.classList.toggle('hidden', this.pickLoopStep === 0);
    if (this.pickLoopStep === 1) {
      this.el.pickLoopBtn.textContent = '請點起點 (A)';
      this.el.loopHint.textContent = '請點擊下方要作為「起點 (A)」的小節。';
    } else if (this.pickLoopStep === 2) {
      this.el.pickLoopBtn.textContent = '請點終點 (B)';
      this.el.loopHint.textContent = '請再點擊要作為「終點 (B)」的小節。';
    } else {
      this.el.pickLoopBtn.textContent = '點兩格設 A-B';
      this.el.loopHint.textContent = '';
    }
  }

  renderSpotlight() {
    if (!this.score || this.score.parts.length < 2) {
      this.el.partSpotlightCard.classList.add('hidden');
      this.el.partSpotlightBar.innerHTML = '';
      return;
    }
    this.el.partSpotlightCard.classList.remove('hidden');
    const frag = document.createDocumentFragment();

    const makeBtn = (label, partId) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = `spotlight-btn${this.spotlightPartId === partId ? ' active' : ''}`;
      btn.textContent = label;
      btn.addEventListener('click', (e) => {
        e.preventDefault();
        e.stopPropagation();
        this.applySpotlight(partId);
      });
      return btn;
    };

    frag.appendChild(makeBtn('全體均衡', null));
    this.score.parts.forEach((p) => {
      const shortName = p.name.replace(/\s*\([^)]*\)/g, '').trim() || p.name;
      frag.appendChild(makeBtn(shortName, p.id));
    });

    this.el.partSpotlightBar.innerHTML = '';
    this.el.partSpotlightBar.appendChild(frag);
  }

  applySpotlight(partId) {
    if (!this.score) return;
    this.spotlightPartId = partId;
    if (this.activeSongId && this.score?.parts?.length >= 2) {
      try {
        const savedMap = JSON.parse(localStorage.getItem('singphony_part_by_song') || '{}');
        if (partId === null) delete savedMap[this.activeSongId];
        else savedMap[this.activeSongId] = partId;
        localStorage.setItem('singphony_part_by_song', JSON.stringify(savedMap));
      } catch {}
    }
    if (this.viewMode === 'score') this.renderActiveScoreView();
    if (partId === null) {
      this.score.parts.forEach((p) => {
        p.volume = 1.0;
        p.muted = false;
        p.solo = false;
      });
      this.el.spotlightHint.textContent = '全體均衡';
      this.el.activePartPill.textContent = '全體';
    } else {
      let chosenName = '';
      this.score.parts.forEach((p) => {
        const isTarget = p.id === partId;
        p.volume = isTarget ? 1.0 : p.role === 'piano' ? 0.1 : 0.03;
        p.muted = false;
        p.solo = false;
        if (isTarget) chosenName = p.name.replace(/\s*\([^)]*\)/g, '').trim();
      });
      this.el.spotlightHint.textContent = `突出：${chosenName}`;
      this.el.activePartPill.textContent = chosenName || '指定';
    }
    this.renderSpotlight();
    this.renderParts();
    this.renderKaraokeStrip();
    this.engine.emitProgress(this.engine.getCurrentBeat());
    this.openSongModal(false);
  }

  renderChordSourceHint() {
    if (!this.keyInfo) return;
    const { keyName, scoreChordCount, autoChordCount } = this.keyInfo;
    if (scoreChordCount > 0 && autoChordCount === 0) {
      this.el.chordSourceHint.textContent = `偵測調性：${keyName} · 使用樂譜內建和弦標記（共 ${scoreChordCount} 小節）。`;
    } else {
      this.el.chordSourceHint.textContent = `偵測調性：${keyName} · 已自動依旋律音高與拍點推算簡易和弦進行（${autoChordCount} 小節）。`;
    }
  }

  renderCueJumpBar() {
    if (!this.score) return;
    const cues = this.score.measures
      .map((m, idx) => ({ m, idx }))
      .filter(({ m }) => m.section || m.vocalStartPhrase);

    if (cues.length === 0) {
      this.el.cueJumpWrap.classList.add('hidden');
      this.el.cueJumpBar.innerHTML = '';
      if (this.el.cueJumpCount) {
        this.el.cueJumpCount.textContent = '展開 ▾';
      }
      return;
    }

    this.el.cueJumpWrap.classList.remove('hidden');
    if (this.el.cueJumpCount) {
      this.el.cueJumpCount.textContent = `${cues.length} 處 ▾`;
    }
    const frag = document.createDocumentFragment();
    cues.forEach(({ m, idx }) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = `cue-jump-btn${idx === this.lastActiveMeasureIdx ? ' active' : ''}`;
      btn.dataset.index = String(idx);
      const label = m.section
        ? `B${m.number} ${m.section}`
        : m.lyricSnippet
        ? `🎤 B${m.number} ${m.lyricSnippet}`
        : `🎤 B${m.number} 進唱`;
      btn.textContent = label;
      btn.addEventListener('click', () => {
        this.handleMeasureClick(idx);
        const targetCell = this.el.measureGrid.querySelector(`.measure-cell[data-index="${idx}"]`);
        this.scrollCellInsideGrid(targetCell);
      });
      frag.appendChild(btn);
    });
    this.el.cueJumpBar.innerHTML = '';
    this.el.cueJumpBar.appendChild(frag);
  }

  renderMeasureGrid() {
    if (!this.score) return;
    const frag = document.createDocumentFragment();

    this.score.measures.forEach((m, idx) => {
      const preferFlat = (m.keyFifths ?? this.score.keyFifths) < 0;
      const cell = document.createElement('button');
      cell.type = 'button';
      cell.className = 'measure-cell';
      cell.dataset.index = String(idx);

      const isStart = this.engine.loopEnabled && idx === this.engine.loopStartMeasure;
      const isEnd = this.engine.loopEnabled && idx === this.engine.loopEndMeasure;
      const inLoop = this.engine.loopEnabled && idx >= this.engine.loopStartMeasure && idx <= this.engine.loopEndMeasure;

      if (inLoop) cell.classList.add('in-loop');
      if (isStart || isEnd) cell.classList.add('loop-edge');
      if (idx === this.lastActiveMeasureIdx) cell.classList.add('playing');
      if (!m.hasVocal) cell.classList.add('no-vocal');
      if (m.vocalStartPhrase) cell.classList.add('vocal-entry');
      if (m.repeatForward) cell.classList.add('repeat-start');
      if (m.repeatBackward) cell.classList.add('repeat-end');
      if (m.endingLabel) cell.classList.add('has-ending');

      const repeatParts = [];
      if (m.repeatForward) repeatParts.push('||:');
      if (m.endingLabel) repeatParts.push(`${m.endingLabel}房`);
      if (m.passNumber && m.passNumber > 1) repeatParts.push(`第${m.passNumber}次`);
      if (m.jumpTag) repeatParts.push(m.jumpTag);
      if (m.repeatBackward) repeatParts.push(':||');

      let abBadge = '';
      if (isStart && isEnd) abBadge = '<span class="m-ab-tag">A=B</span>';
      else if (isStart) abBadge = '<span class="m-ab-tag">A起</span>';
      else if (isEnd) abBadge = '<span class="m-ab-tag">B終</span>';
      else if (repeatParts.length > 0) abBadge = `<span class="m-repeat-tag">${repeatParts.join(' ')}</span>`;
      else if (m.hasTimeChange) abBadge = `<span class="m-ab-tag">${m.beats}/${m.beatType}</span>`;
      else if (m.vocalStartPhrase) abBadge = '<span class="m-entry-tag">🎤 進唱</span>';

      let cueText = '';
      if (m.section) {
        cueText = m.section;
      } else if (m.lyricSnippet) {
        cueText = m.lyricSnippet;
      } else if (m.vocalStartPhrase) {
        cueText = '🎤 進唱';
      } else if (m.hasVocal && m.firstVocalMidi !== null) {
        cueText = formatMidiNote(m.firstVocalMidi + this.engine.transpose);
      } else {
        cueText = idx < 4 ? '前奏/休止' : '休止';
      }

      const chordsList = m.chords?.length ? m.chords : m.chord ? [m.chord] : [];
      const chordText = chordsList.length
        ? chordsList.map((c) => formatTransposedChord(c, this.engine.transpose, preferFlat)).join(' ')
        : '—';
      cell.innerHTML = `<div class="m-top-row"><span class="m-num">B${m.number}</span>${abBadge}</div><span class="m-cue"></span><span class="m-chord"></span>`;
      cell.querySelector('.m-cue').textContent = cueText;
      cell.querySelector('.m-chord').textContent = chordText;

      cell.addEventListener('click', () => this.handleMeasureClick(idx));
      frag.appendChild(cell);
    });

    this.el.measureGrid.innerHTML = '';
    this.el.measureGrid.appendChild(frag);
  }

  initSingingRows() {
    const container = this.el.singingGrid;
    if (!container) return;
    container.innerHTML = '';
    this.singingRows = [];
    this.lastSingingActiveIdx = -1;

    const ph = document.createElement('div');
    ph.className = 'sg-playhead hidden';
    ph.id = 'sgPlayhead';
    this.el.sgPlayhead = ph;

    if (!container.dataset.scrollBound) {
      container.dataset.scrollBound = '1';
      container.addEventListener(
        'scroll',
        () => {
          if (Date.now() > this.programmaticSingingScrollUntil) {
            this.manualSingingScrollUntil = Date.now() + 3000;
          }
        },
        { passive: true }
      );
    }
  }

  updateSingingGridHeight() {
    const container = this.el.singingGrid;
    if (!container) return;
    const firstRow = container.querySelector('.sg-row-wrap');
    if (!firstRow) {
      container.style.maxHeight = '';
      return;
    }
    const visibleCount = this.largeTextMode ? 2 : 4;
    const rowH = firstRow.getBoundingClientRect().height;
    if (rowH > 0) {
      const gap = 3;
      container.style.maxHeight = `${Math.ceil(rowH * visibleCount + gap * (visibleCount - 1))}px`;
    }
  }

  scrollSingingRowIntoView(rowWrap) {
    const container = this.el.singingGrid;
    if (!container || !rowWrap) return;
    const targetTop = Math.max(0, rowWrap.offsetTop);
    if (Math.abs(container.scrollTop - targetTop) < 2) return;
    this.programmaticSingingScrollUntil = Date.now() + 650;
    container.scrollTo({ top: targetTop, behavior: 'smooth' });
  }

  scrollCellInsideGrid(cellEl) {
    const grid = this.el.measureGrid;
    if (!grid || !cellEl) return;
    // .measure-grid has position: relative, so cellEl.offsetTop is already relative to grid
    const cellTop = cellEl.offsetTop;
    const cellBottom = cellTop + cellEl.offsetHeight;
    if (cellTop < grid.scrollTop || cellBottom > grid.scrollTop + grid.clientHeight) {
      grid.scrollTo({ top: Math.max(0, cellTop - 8), behavior: 'smooth' });
    }
  }

  bindMeasureGridDrag() {
    const grid = this.el.measureGrid;
    if (!grid) return;

    grid.addEventListener('scroll', () => {
      if (!this.dragState?.dragging) {
        this.manualGridScrollUntil = Date.now() + 3000;
      }
    }, { passive: true });

    const clearPreview = () => {
      grid.querySelectorAll('.measure-cell.drag-preview').forEach((c) => c.classList.remove('drag-preview'));
    };

    const paintPreview = (a, b) => {
      const lo = Math.min(a, b);
      const hi = Math.max(a, b);
      grid.querySelectorAll('.measure-cell').forEach((c) => {
        const idx = Number(c.dataset.index);
        c.classList.toggle('drag-preview', idx >= lo && idx <= hi);
      });
    };

    const cancelDrag = () => {
      if (this.dragState?.holdTimer) clearTimeout(this.dragState.holdTimer);
      grid.classList.remove('is-dragging');
      clearPreview();
      this.dragState = null;
    };

    grid.addEventListener('dragstart', (e) => e.preventDefault());

    grid.addEventListener('pointerdown', (e) => {
      if (e.button !== 0 && e.pointerType === 'mouse') return;
      const cell = e.target.closest('.measure-cell');
      if (!cell || !this.score) return;
      const startIdx = Number(cell.dataset.index);
      const isMouse = e.pointerType === 'mouse';

      const state = {
        pointerId: e.pointerId,
        isMouse,
        startIdx,
        curIdx: startIdx,
        startX: e.clientX,
        startY: e.clientY,
        dragging: false,
        holdTimer: null,
      };
      this.dragState = state;

      if (!isMouse) {
        state.holdTimer = setTimeout(() => {
          if (this.dragState !== state) return;
          state.dragging = true;
          grid.classList.add('is-dragging');
          paintPreview(state.startIdx, state.curIdx);
          this.showStatus('拖曳至結束小節放開即可設定 A-B 循環');
        }, 240);
      }
    });

    window.addEventListener('pointermove', (e) => {
      const state = this.dragState;
      if (!state || state.pointerId !== e.pointerId) return;
      const dist = Math.hypot(e.clientX - state.startX, e.clientY - state.startY);

      if (!state.dragging) {
        if (state.isMouse && dist > 7) {
          state.dragging = true;
          grid.classList.add('is-dragging');
          paintPreview(state.startIdx, state.curIdx);
        } else if (!state.isMouse && dist > 10) {
          // User is scrolling the grid vertically on touch — abort hold timer
          cancelDrag();
          return;
        }
      }

      if (state.dragging) {
        e.preventDefault();
        const gridRect = grid.getBoundingClientRect();
        if (e.clientY < gridRect.top + 26) grid.scrollTop -= 14;
        else if (e.clientY > gridRect.bottom - 26) grid.scrollTop += 14;

        const over = document.elementFromPoint(e.clientX, e.clientY)?.closest('.measure-cell');
        if (over && grid.contains(over)) {
          const idx = Number(over.dataset.index);
          if (idx !== state.curIdx) {
            state.curIdx = idx;
            paintPreview(state.startIdx, state.curIdx);
          }
        }
      }
    });

    const finishDrag = (e) => {
      const state = this.dragState;
      if (!state || state.pointerId !== e.pointerId) return;
      if (state.holdTimer) clearTimeout(state.holdTimer);
      grid.classList.remove('is-dragging');
      clearPreview();

      if (state.dragging) {
        const a = Math.min(state.startIdx, state.curIdx);
        const b = Math.max(state.startIdx, state.curIdx);
        this.suppressNextCellClick = true;
        setTimeout(() => { this.suppressNextCellClick = false; }, 120);
        this.engine.setLoopRange(a, b);
        this.syncLoopInputs();
        this.setLoopEnabled(true);
        const mA = this.score.measures[a]?.number || String(a + 1);
        const mB = this.score.measures[b]?.number || String(b + 1);
        this.showStatus(a === b ? `已循環單小節 B${mA}` : `已拖曳設定循環：B${mA} ～ B${mB}`);
        if (!this.engine.isPlaying || this.lastActiveMeasureIdx < a || this.lastActiveMeasureIdx > b) {
          this.engine.seekToMeasure(a);
        }
      }
      this.dragState = null;
    };

    window.addEventListener('pointerup', finishDrag);
    window.addEventListener('pointercancel', cancelDrag);
  }

  handleMeasureClick(idx) {
    if (this.suppressNextCellClick) return;
    if (this.pickLoopStep === 1) {
      this.tempLoopA = idx;
      this.pickLoopStep = 2;
      this.updatePickLoopUI();
      return;
    }
    if (this.pickLoopStep === 2) {
      const a = Math.min(this.tempLoopA, idx);
      const b = Math.max(this.tempLoopA, idx);
      this.engine.setLoopRange(a, b);
      this.syncLoopInputs();
      this.pickLoopStep = 0;
      this.updatePickLoopUI();
      this.setLoopEnabled(true);
      this.engine.seekToMeasure(a);
      return;
    }

    if (
      this.engine.loopEnabled &&
      (idx < this.engine.loopStartMeasure || idx > this.engine.loopEndMeasure)
    ) {
      this.setLoopEnabled(false);
      const mNum = this.score?.measures[idx]?.number || String(idx + 1);
      this.showStatus(`已跳至 B${mNum}（超出原本 A-B 範圍，已關閉循環）`);
    }

    this.engine.seekToMeasure(idx);
  }

  renderParts() {
    if (!this.score) return;
    this.el.partCountBadge.textContent = `${this.score.parts.length} 軌`;
    const frag = document.createDocumentFragment();

    this.score.parts.forEach((part) => {
      const card = document.createElement('div');
      card.className = 'part-item';

      const top = document.createElement('div');
      top.className = 'part-top';

      const nameWrap = document.createElement('div');
      nameWrap.className = 'part-name-wrap';

      const nameEl = document.createElement('span');
      nameEl.className = 'part-name';
      nameEl.textContent = part.name;

      const renameBtn = document.createElement('button');
      renameBtn.type = 'button';
      renameBtn.className = 'rename-btn';
      renameBtn.textContent = '✎';
      renameBtn.title = '自訂聲部名稱';
      renameBtn.addEventListener('click', () => {
        const next = window.prompt('請輸入聲部名稱：', part.name);
        if (next && next.trim()) {
          part.name = next.trim();
          this.renderParts();
        }
      });

      const metaEl = document.createElement('div');
      metaEl.className = 'part-meta';
      const clefLabel =
        part.stavesCount >= 2
          ? '雙行譜表'
          : part.clefSign === 'F'
          ? '低音譜號'
          : part.clefOctaveChange === -1
          ? '高音降八度 (8vb)'
          : '高音譜號';
      if (part.notes.length > 0) {
        let minM = 127;
        let maxM = 0;
        part.notes.forEach((n) => {
          if (n.midi < minM) minM = n.midi;
          if (n.midi > maxM) maxM = n.midi;
        });
        metaEl.textContent = `${clefLabel} · ${formatMidiNote(minM)}–${formatMidiNote(maxM)} (${part.notes.length} 音)`;
      } else {
        metaEl.textContent = `${clefLabel} · 此頁為休止`;
      }

      const nameTitleRow = document.createElement('div');
      nameTitleRow.className = 'part-title-row';
      nameTitleRow.append(nameEl, renameBtn);
      nameWrap.append(nameTitleRow, metaEl);

      const btns = document.createElement('div');
      btns.className = 'part-buttons';

      const roleBtn = document.createElement('button');
      roleBtn.type = 'button';
      roleBtn.className = `mini-btn ${part.role === 'vocal' ? 'role-vocal' : 'role-piano'}`;
      roleBtn.textContent = part.role === 'vocal' ? '人聲 Vocal' : '鋼琴 Piano';
      roleBtn.title = '點擊切換人聲或鋼琴音色';
      roleBtn.addEventListener('click', () => {
        part.role = part.role === 'vocal' ? 'piano' : 'vocal';
        this.renderParts();
        this.renderKaraokeStrip();
        this.engine.emitProgress(this.engine.getCurrentBeat());
      });

      const soloBtn = document.createElement('button');
      soloBtn.type = 'button';
      soloBtn.className = `mini-btn ${part.solo ? 'solo-on' : ''}`;
      soloBtn.textContent = 'Solo';
      soloBtn.addEventListener('click', () => {
        part.solo = !part.solo;
        this.renderParts();
        this.renderKaraokeStrip();
        this.engine.emitProgress(this.engine.getCurrentBeat());
      });

      const muteBtn = document.createElement('button');
      muteBtn.type = 'button';
      muteBtn.className = `mini-btn ${part.muted ? 'mute-on' : ''}`;
      muteBtn.textContent = 'Mute';
      muteBtn.addEventListener('click', () => {
        part.muted = !part.muted;
        this.renderParts();
        this.renderKaraokeStrip();
        this.engine.emitProgress(this.engine.getCurrentBeat());
      });

      btns.append(roleBtn, soloBtn, muteBtn);
      top.append(nameWrap, btns);

      const volRow = document.createElement('div');
      volRow.className = 'part-vol-row';

      const volSlider = document.createElement('input');
      volSlider.type = 'range';
      volSlider.min = '0';
      volSlider.max = '100';
      volSlider.value = String(Math.round(part.volume * 100));

      const volVal = document.createElement('span');
      volVal.className = 'part-vol-val';
      volVal.textContent = `${volSlider.value}%`;

      volSlider.addEventListener('input', (e) => {
        const pct = Number(e.target.value);
        part.volume = pct / 100;
        volVal.textContent = `${pct}%`;
      });

      volRow.append(volSlider, volVal);
      card.append(top, volRow);
      frag.appendChild(card);
    });

    this.el.partsList.innerHTML = '';
    this.el.partsList.appendChild(frag);
  }

  formatGuideNote(noteObj, transpose) {
    if (!noteObj) return { note: '—', solfege: '' };
    const actualMidi = noteObj.midi + transpose;
    const k = this.keyAtMeasure(noteObj.measureIndex ?? 0);
    const tonicPc = (keyFifthsToRootPc(k.fifths, k.mode) + transpose + 120) % 12;
    const deg = ((actualMidi % 12) - tonicPc + 12) % 12;
    return { note: formatMidiNote(actualMidi), solfege: SOLFEGE_MOVABLE[deg] };
  }

  renderKaraokeStrip() {
    this.lastSingingGridKey = '';
    this.lastSingingTarget = '';
  }

  buildMeasureSegments(measure, timeline) {
    const barDur = measure.durationBeats || 4;
    const mStart = measure.startBeat;
    const totalSteps = Math.max(4, Math.round(barDur * 4));
    // Include notes started in an earlier measure that sustain/tie into this measure
    const notesInBar = timeline.filter(
      (n) =>
        n.measureIndex === measure.index ||
        (n.startBeat < mStart - 0.02 && n.startBeat + n.durationBeats > mStart + 0.06)
    );
    const segments = [];
    let cursor = 0;

    for (const n of notesInBar) {
      const isTiedCont = n.startBeat < mStart - 0.02;
      const startStep = isTiedCont
        ? 0
        : Math.max(cursor, Math.min(totalSteps - 1, Math.round((n.startBeat - mStart) * 4)));
      if (startStep > cursor) {
        segments.push({
          isRest: true,
          startStep: cursor,
          endStep: startStep,
          stepSpan: startStep - cursor,
          startBeat: mStart + cursor * 0.25,
          note: null,
        });
      }
      const rawEnd = Math.round((n.startBeat + n.durationBeats - mStart) * 4);
      const endStep = Math.min(totalSteps, Math.max(startStep + 1, rawEnd));
      if (isTiedCont && endStep <= cursor) continue;
      segments.push({
        isRest: false,
        isTiedCont,
        startStep,
        endStep,
        stepSpan: endStep - startStep,
        startBeat: isTiedCont ? mStart : n.startBeat,
        note: n,
      });
      cursor = endStep;
    }

    if (cursor < totalSteps) {
      segments.push({
        isRest: true,
        startStep: cursor,
        endStep: totalSteps,
        stepSpan: totalSteps - cursor,
        startBeat: mStart + cursor * 0.25,
        note: null,
      });
    }
    return { totalSteps, segments };
  }

  renderMeasureRow(gridEl, measure, timeline, hasAnyLyrics) {
    if (!gridEl) return [];
    gridEl.innerHTML = '';
    if (!measure) {
      const empty = document.createElement('div');
      empty.className = 'k-empty';
      empty.textContent = '曲終';
      gridEl.appendChild(empty);
      return [];
    }

    const { totalSteps, segments } = this.buildMeasureSegments(measure, timeline);
    const beatsCount = Math.max(1, measure.beats || 4);
    gridEl.style.setProperty('--bar-steps', String(totalSteps));
    gridEl.parentElement?.style.setProperty('--bar-beats', String(beatsCount));

    const t = this.engine.transpose;
    const frag = document.createDocumentFragment();
    const cellEntries = [];

    segments.forEach((seg) => {
      const btn = document.createElement('button');
      btn.type = 'button';
      btn.className = `k-note${seg.isRest ? ' is-rest' : ''}${seg.isTiedCont ? ' is-tied-cont' : ''}${seg.stepSpan <= 2 ? ' is-narrow' : ''}${seg.stepSpan <= 1 ? ' is-tiny' : ''}`;
      btn.style.setProperty('--note-steps', String(seg.stepSpan));

      const topEl = document.createElement('span');
      topEl.className = 'k-top';
      const solEl = document.createElement('span');
      solEl.className = 'k-sol';
      const pitchEl = document.createElement('span');
      pitchEl.className = 'k-pitch';

      if (seg.isRest) {
        solEl.textContent = seg.stepSpan === totalSteps ? '休止' : '—';
        pitchEl.textContent = `${Number((seg.stepSpan * 0.25).toFixed(2))}拍`;
      } else {
        const info = this.formatGuideNote(seg.note, t);
        solEl.textContent = seg.isTiedCont ? `～${info.solfege}` : info.solfege;
        pitchEl.textContent = info.note;
      }

      topEl.append(solEl, pitchEl);
      btn.appendChild(topEl);
      if (hasAnyLyrics) {
        const lyrEl = document.createElement('span');
        lyrEl.className = 'k-lyric';
        lyrEl.textContent = seg.isRest
          ? ''
          : seg.isTiedCont || seg.note.melisma
          ? '～'
          : seg.note.lyric || '·';
        btn.appendChild(lyrEl);
      }

      btn.addEventListener('click', () => {
        if (
          this.engine.loopEnabled &&
          (measure.index < this.engine.loopStartMeasure || measure.index > this.engine.loopEndMeasure)
        ) {
          this.setLoopEnabled(false);
          this.showStatus(`已跳至 B${measure.number}（超出原本 A-B 範圍，已關閉循環）`);
        }
        this.engine.seekToBeat(seg.startBeat);
      });

      cellEntries.push({ el: btn, seg });
      frag.appendChild(btn);
    });

    gridEl.appendChild(frag);
    return cellEntries;
  }

  setHarmony(lowOn, highOn, focus = 'all', style = this.engine.harmonyStyle, persist = true) {
    this.engine.setHarmony(lowOn, highOn, focus, style);
    const lOn = this.engine.harmonyLow;
    const hOn = this.engine.harmonyHigh;
    const curFocus = this.engine.harmonyFocus;
    const curStyle = this.engine.harmonyStyle;
    const anyOn = lOn || hOn;

    if (persist && this.activeSongId && this.score?.parts?.length === 1) {
      try {
        const hMap = JSON.parse(localStorage.getItem('singphony_harmony_by_song') || '{}');
        if (!anyOn && curStyle === 'classic') {
          delete hMap[this.activeSongId];
        } else {
          hMap[this.activeSongId] = { low: lOn, high: hOn, focus: curFocus, style: curStyle };
        }
        localStorage.setItem('singphony_harmony_by_song', JSON.stringify(hMap));
      } catch {}
    }

    this.el.harmonyLowBtn?.classList.toggle('active', lOn);
    this.el.harmonyLowBtn?.setAttribute('aria-pressed', String(lOn));
    this.el.harmonyHighBtn?.classList.toggle('active', hOn);
    this.el.harmonyHighBtn?.setAttribute('aria-pressed', String(hOn));

    if (this.el.harmonyStyleBtn) {
      this.el.harmonyStyleBtn.classList.remove('hidden');
      this.el.harmonyStyleBtn.classList.toggle('is-modern', curStyle === 'modern');
      this.el.harmonyStyleBtn.textContent = curStyle === 'modern' ? '現代' : '經典';
    }
    if (this.el.harmonyDrawerBtn) {
      const baseLbl = anyOn ? (lOn && hOn ? '低+高' : lOn ? '低' : '高') : '和音';
      this.el.harmonyDrawerBtn.textContent = `${baseLbl} ${this.harmonyBarOpen ? '◂' : '▸'}`;
      this.el.harmonyDrawerBtn.classList.toggle('active', this.harmonyBarOpen || anyOn);
    }
    if (this.score?.parts?.length === 1 && this.el.activePartPill) {
      this.el.activePartPill.classList.toggle('hidden', !anyOn);
      if (anyOn) {
        const focusLbl =
          curFocus === 'low'
            ? '低音譜'
            : curFocus === 'high'
            ? '高音譜'
            : curFocus === 'melody'
            ? '主旋律'
            : lOn && hOn
            ? '低+高'
            : lOn
            ? '低和音'
            : '高和音';
        this.el.activePartPill.textContent = focusLbl;
      }
    }

    if (this.el.harmonyFocusGroup) {
      this.el.harmonyFocusGroup.classList.remove('hidden');
    }
    this.el.harmonyFocusAllBtn?.classList.toggle('active', curFocus === 'all');
    this.el.harmonyFocusMelBtn?.classList.toggle('active', curFocus === 'melody');
    if (this.el.harmonyFocusLowBtn) {
      this.el.harmonyFocusLowBtn.classList.remove('hidden');
      this.el.harmonyFocusLowBtn.classList.toggle('active', curFocus === 'low');
      this.el.harmonyFocusLowBtn.disabled = !lOn;
    }
    if (this.el.harmonyFocusHighBtn) {
      this.el.harmonyFocusHighBtn.classList.remove('hidden');
      this.el.harmonyFocusHighBtn.classList.toggle('active', curFocus === 'high');
      this.el.harmonyFocusHighBtn.disabled = !hOn;
    }

    if (this.score) {
      this.lastSingingGridKey = '';
      this.engine.emitProgress(this.engine.getCurrentBeat());
      if (this.viewMode === 'score') this.renderActiveScoreView();
    }
  }

  getSpotlightPartIndex() {
    if (!this.score || !this.spotlightPartId) return -1;
    return this.score.parts.findIndex((p) => p.id === this.spotlightPartId);
  }

  renderActiveScoreView() {
    if (!this.scoreView || !this.activeXmlText || !this.score) return;
    const renderKey = `${this.activeSongId || 'local'}:${this.activeXmlText.length}`;
    const isSingle = this.score.parts?.length === 1;
    const hFocus = this.engine.harmonyFocus;
    const overrideKey =
      isSingle && (hFocus === 'low' || hFocus === 'high')
        ? `${hFocus}:${this.engine.harmonyStyle}`
        : 'melody';
    const overrideNotes = overrideKey !== 'melody' ? this.engine.getHarmonyNotes(hFocus) : null;
    this.scoreView.ensureRendered(
      this.activeXmlText,
      renderKey,
      (this.score.parts?.length || 1) > 1,
      this.engine.transpose || 0,
      this.getSpotlightPartIndex(),
      this.showScoreSolfege,
      overrideNotes,
      overrideKey,
      this.score.measures
    );
  }

  seekToSourceMeasure(srcIdx) {
    if (!this.score?.measures?.length) return;
    // Prefer the next matching expanded occurrence from current position (supports 1/2/3 endings & repeats)
    const curIdx = Math.max(0, this.lastActiveMeasureIdx);
    let target = this.score.measures.find(
      (m) => m.index >= curIdx && (m.sourceIndex ?? m.index) === srcIdx
    );
    if (!target) {
      target = this.score.measures.find((m) => (m.sourceIndex ?? m.index) === srcIdx);
    }
    if (!target) return;
    if (
      this.engine.loopEnabled &&
      (target.index < this.engine.loopStartMeasure || target.index > this.engine.loopEndMeasure)
    ) {
      this.setLoopEnabled(false);
      this.showStatus(`已跳至 B${target.number}（超出原本 A-B 範圍，已關閉循環）`);
    }
    this.engine.seekToBeat(target.startBeat);
  }

  setViewMode(mode, persist = true) {
    const next = mode === 'score' ? 'score' : 'grid';
    this.viewMode = next;
    if (persist) {
      try {
        localStorage.setItem('singphony_view_mode', next);
      } catch {}
    }
    const isScore = next === 'score';
    this.el.viewModeGridBtn?.classList.toggle('active', !isScore);
    this.el.viewModeGridBtn?.setAttribute('aria-selected', String(!isScore));
    this.el.viewModeScoreBtn?.classList.toggle('active', isScore);
    this.el.viewModeScoreBtn?.setAttribute('aria-selected', String(isScore));
    this.el.scoreZoomBar?.classList.toggle('hidden', !isScore);
    this.el.karaokeWrap?.classList.toggle('hidden', isScore);
    this.el.scoreViewWrap?.classList.toggle('hidden', !isScore);

    if (isScore && this.scoreView && this.activeXmlText) {
      this.renderActiveScoreView();
      const curM = this.score?.measures?.[Math.max(0, this.lastActiveMeasureIdx)];
      if (curM) {
        const prog =
          curM.durationBeats > 0
            ? Math.max(0, Math.min(1, (this.engine.getCurrentBeat() - curM.startBeat) / curM.durationBeats))
            : 0;
        this.scoreView.highlightMeasure(
          curM.sourceIndex ?? curM.index,
          prog,
          this.engine.isPlaying,
          true
        );
      }
    }
  }

  syncKaraokeHighlight({ isCountIn, beat, measure, guideIndex, upcomingGuideIndex }) {
    if (this.viewMode === 'score' && this.scoreView && measure) {
      const prog =
        !isCountIn && measure.durationBeats > 0
          ? Math.max(0, Math.min(1, (beat - measure.startBeat) / measure.durationBeats))
          : 0;
      this.scoreView.highlightMeasure(
        measure.sourceIndex ?? measure.index,
        prog,
        this.engine.isPlaying && !isCountIn,
        true
      );
      return;
    }
    const container = this.el.singingGrid;
    if (!this.score || !measure || !container) return;
    const timeline = this.engine.getGuideTimeline();
    const hasAnyLyrics = timeline.some((n) => Boolean(n.lyric));
    const gridKey = [
      this.score.measures.length,
      this.engine.transpose,
      this.spotlightPartId ?? 'all',
      this.engine.harmonyLow ? 1 : 0,
      this.engine.harmonyHigh ? 1 : 0,
      this.engine.harmonyFocus,
      this.engine.harmonyStyle,
      timeline.length,
    ].join('|');

    if (gridKey !== this.lastSingingGridKey) {
      this.lastSingingGridKey = gridKey;
      this.lastSingingTarget = '';
      this.lastSingingActiveIdx = -1;
      this.singingRows = [];
      container.innerHTML = '';
      const frag = document.createDocumentFragment();

      this.score.measures.forEach((m) => {
        const wrap = document.createElement('div');
        wrap.className = 'sg-row-wrap is-future';
        wrap.dataset.measureIndex = String(m.index);

        const label = document.createElement('button');
        label.type = 'button';
        label.className = 'sg-row-label';
        label.textContent = `B${m.number}`;
        label.title = `跳至第 ${m.number} 小節`;
        label.addEventListener('click', () => {
          if (
            this.engine.loopEnabled &&
            (m.index < this.engine.loopStartMeasure || m.index > this.engine.loopEndMeasure)
          ) {
            this.setLoopEnabled(false);
            this.showStatus(`已跳至 B${m.number}（超出原本 A-B 範圍，已關閉循環）`);
          }
          this.engine.seekToBeat(m.startBeat);
        });

        const track = document.createElement('div');
        track.className = 'sg-track';

        const grid = document.createElement('div');
        grid.className = 'sg-grid';
        track.appendChild(grid);
        wrap.append(label, track);
        frag.appendChild(wrap);

        const cells = this.renderMeasureRow(grid, m, timeline, hasAnyLyrics);
        this.singingRows.push({ wrap, label, track, grid, cells });
      });

      container.appendChild(frag);
      this.updateSingingGridHeight();
    }

    if (measure.index !== this.lastSingingActiveIdx) {
      const prevRow = this.singingRows[this.lastSingingActiveIdx];
      if (prevRow) {
        prevRow.wrap.classList.remove('is-current');
        prevRow.wrap.classList.add('is-future');
        prevRow.cells.forEach(({ el }) => el.classList.remove('is-active', 'is-upcoming', 'is-past'));
      }
      const activeRow = this.singingRows[measure.index];
      if (activeRow) {
        activeRow.wrap.classList.add('is-current');
        activeRow.wrap.classList.remove('is-future');
        if (this.el.sgPlayhead) {
          activeRow.track.appendChild(this.el.sgPlayhead);
        }
        this.curRowSegments = activeRow.cells;
        if (Date.now() >= this.manualSingingScrollUntil) {
          this.scrollSingingRowIntoView(activeRow.wrap);
        }
      }
      this.lastSingingActiveIdx = measure.index;
      this.lastSingingTarget = '';
    }

    // Update playhead line across row 0
    if (this.el.sgPlayhead) {
      if (this.engine.isPlaying && !isCountIn && measure.durationBeats > 0) {
        const pct = Math.max(0, Math.min(100, ((beat - measure.startBeat) / measure.durationBeats) * 100));
        this.el.sgPlayhead.style.left = `${pct}%`;
        this.el.sgPlayhead.classList.remove('hidden');
      } else {
        this.el.sgPlayhead.classList.add('hidden');
      }
    }

    const isActive = guideIndex >= 0;
    const curStep = (beat - measure.startBeat) * 4;
    const targetKey = `${isActive ? guideIndex : -1}:${upcomingGuideIndex}:${Math.floor(curStep)}`;
    if (targetKey === this.lastSingingTarget) return;
    this.lastSingingTarget = targetKey;

    this.curRowSegments.forEach(({ el, seg }) => {
      const activeHit = !seg.isRest && isActive && seg.note.index === guideIndex;
      const upcomingHit = !seg.isRest && !isActive && seg.note.index === upcomingGuideIndex;
      const pastHit = !activeHit && !upcomingHit && (isActive ? seg.endStep <= curStep + 0.05 : false);
      el.classList.toggle('is-active', activeHit);
      el.classList.toggle('is-upcoming', upcomingHit);
      el.classList.toggle('is-past', pastHit);
    });
  }

  renderProgress({ isCountIn, beat = 0, measure, beatInMeasure, activeChord, guideIndex = -1, upcomingGuideIndex = -1 }) {
    if (!measure) return;

    this.el.currentMeasureLabel.textContent = `B${measure.number}`;
    const sig = `${measure.beats}/${measure.beatType}`;
    this.el.timeSigBadge.textContent = sig;
    if (this.el.heroOptionsMeta) {
      this.el.heroOptionsMeta.textContent = `${this.engine.bpm} BPM · ${sig}`;
    }

    const totalDots = Math.max(1, Math.min(12, measure.beats));
    if (this.el.beatDots.children.length !== totalDots) {
      this.el.beatDots.innerHTML = '';
      for (let i = 1; i <= totalDots; i++) {
        const dot = document.createElement('span');
        dot.className = `beat-dot${i === 1 ? ' accent' : ''}`;
        this.el.beatDots.appendChild(dot);
      }
    }
    Array.from(this.el.beatDots.children).forEach((dot, idx) => {
      dot.classList.toggle('active', idx + 1 === beatInMeasure);
    });

    const preferFlat = (measure.keyFifths ?? this.score.keyFifths) < 0;
    this.updateGuideKey(measure.index);
    const t = this.engine.transpose;
    this.el.guideChord.textContent = formatTransposedChord(activeChord || measure.chord, t, preferFlat);

    if (isCountIn) {
      this.el.guideCountIn.textContent = `預備 ${beatInMeasure}`;
      this.el.guideCountIn.classList.remove('hidden');
    } else {
      this.el.guideCountIn.classList.add('hidden');
    }

    this.syncKaraokeHighlight({ isCountIn, beat, measure, guideIndex, upcomingGuideIndex });

    if (measure.index !== this.lastActiveMeasureIdx) {
      const prevCell = this.el.measureGrid.querySelector('.measure-cell.playing');
      prevCell?.classList.remove('playing');
      const nextCell = this.el.measureGrid.querySelector(`.measure-cell[data-index="${measure.index}"]`);
      if (nextCell) {
        nextCell.classList.add('playing');
        if (this.engine.isPlaying && !this.dragState?.dragging && Date.now() >= this.manualGridScrollUntil) {
          this.scrollCellInsideGrid(nextCell);
        }
      }
      this.el.cueJumpBar.querySelectorAll('.cue-jump-btn').forEach((btn) => {
        btn.classList.toggle('active', Number(btn.dataset.index) === measure.index);
      });
      this.lastActiveMeasureIdx = measure.index;
    }
  }
}

window.addEventListener('DOMContentLoaded', () => {
  new SingphonyApp();
});
