#!/usr/bin/env python3
"""
Desktop-friendly localhost (127.0.0.1) MusicXML score tuner & lyric aligner for Singphony.
Features Web Audio measure/note audition, semitone steppers, smart SATB labels,
melisma-aware lyric shifting (push right / pull left), and library management.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import select
import shutil
import subprocess
import sys
import threading
import urllib.parse
import webbrowser
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
LIBRARY_DIR = ROOT_DIR / 'library'
INDEX_PATH = LIBRARY_DIR / 'index.json'

sys.path.insert(0, str(ROOT_DIR / 'tools'))
from musicxml_utils import (  # noqa: E402
    CHORD_RE,
    build_harmony_element,
    delete_song_entry,
    format_harmony_element,
    git_publish_library,
    move_song_entry,
    parse_chord_match,
)

PITCH_RE = re.compile(r'^([A-G])([#b]?)(\d)$')
STEP_TO_SEMITONE = {'C': 0, 'D': 2, 'E': 4, 'F': 5, 'G': 7, 'A': 9, 'B': 11}

HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-Hant">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Singphony 樂譜微調與填詞工具</title>
  <style>
    :root {
      --bg: #0d0f17;
      --surface: #161a26;
      --surface-2: #1e2434;
      --border: rgba(255, 255, 255, 0.1);
      --text: #f3f6fc;
      --muted: #98a2b8;
      --blue: #60a5fa;
      --violet: #a78bfa;
      --green: #34d399;
      --amber: #fde68a;
      --red: #f87171;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      background: var(--bg);
      color: var(--text);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Noto Sans TC", sans-serif;
      padding: 0 16px 28px;
    }
    .wrap {
      max-width: 1120px;
      margin: 0 auto;
      display: flex;
      flex-direction: column;
      gap: 14px;
    }
    h1 { margin: 0; font-size: 1.24rem; }
    h2 { margin: 0; font-size: 0.98rem; }
    .sub { font-size: 0.82rem; color: var(--muted); }
    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 14px;
      display: flex;
      flex-direction: column;
      gap: 10px;
    }
    .row {
      display: flex;
      flex-wrap: wrap;
      gap: 10px;
      align-items: center;
    }
    label.field {
      display: flex;
      flex-direction: column;
      gap: 4px;
      font-size: 0.78rem;
      color: var(--muted);
      font-weight: 700;
    }
    input[type="text"], input[type="number"], select, textarea {
      background: var(--surface-2);
      border: 1px solid var(--border);
      border-radius: 9px;
      color: var(--text);
      padding: 7px 10px;
      font-size: 0.9rem;
      font-weight: 600;
    }
    textarea { width: 100%; min-height: 70px; font-weight: 500; resize: vertical; }
    .parts-grid {
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(190px, 1fr));
      gap: 8px;
    }
    .seg-group {
      display: inline-flex;
      background: var(--surface-2);
      border: 1px solid var(--border);
      border-radius: 9px;
      padding: 2px;
      gap: 2px;
    }
    .seg-btn {
      border: 0;
      background: transparent;
      color: var(--muted);
      border-radius: 7px;
      padding: 5px 11px;
      font-size: 0.84rem;
      font-weight: 700;
      cursor: pointer;
    }
    .seg-btn.active {
      background: rgba(52, 211, 153, 0.2);
      color: var(--green);
    }
    .seg-btn.active.is-hidden-opt {
      background: rgba(251, 191, 36, 0.2);
      color: var(--amber);
    }
    .part-tabs {
      display: flex;
      flex-wrap: wrap;
      gap: 8px;
    }
    .tab-btn {
      border: 1px solid var(--border);
      background: var(--surface-2);
      color: var(--text);
      border-radius: 999px;
      padding: 6px 14px;
      font-size: 0.85rem;
      font-weight: 700;
      cursor: pointer;
    }
    .tab-btn.active {
      background: linear-gradient(135deg, #3b82f6, #8b5cf6);
      border-color: transparent;
      color: #fff;
    }
    .btn {
      border: 1px solid var(--border);
      background: var(--surface-2);
      color: var(--text);
      border-radius: 10px;
      padding: 7px 13px;
      font-size: 0.86rem;
      font-weight: 700;
      cursor: pointer;
    }
    .btn:hover { border-color: rgba(255,255,255,0.24); }
    .btn-primary {
      background: linear-gradient(135deg, #3b82f6, #8b5cf6);
      border-color: transparent;
      color: #fff;
    }
    .btn-green {
      background: linear-gradient(135deg, #10b981, #059669);
      border-color: transparent;
      color: #fff;
    }
    .btn-ghost { background: transparent; color: var(--muted); }
    .btn-sm { padding: 4px 9px; font-size: 0.78rem; border-radius: 8px; }
    .measures-list {
      display: flex;
      flex-direction: column;
      gap: 10px;
    }
    .m-card {
      background: var(--surface-2);
      border: 1px solid var(--border);
      border-radius: 12px;
      padding: 10px 12px;
      display: flex;
      flex-direction: column;
      gap: 8px;
    }
    .m-card.is-all-rest { opacity: 0.65; }
    .m-card.is-playing-bar {
      border-color: rgba(96, 165, 250, 0.78);
      box-shadow: 0 0 0 1px rgba(96, 165, 250, 0.35);
    }
    .m-head {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
    }
    .m-badge {
      font-size: 0.86rem;
      font-weight: 800;
      color: var(--blue);
    }
    .chord-inline {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      font-size: 0.8rem;
      color: var(--violet);
      font-weight: 700;
    }
    .chord-inline input { width: 128px; padding: 4px 8px; font-size: 0.84rem; }
    .lyric-inline {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      font-size: 0.8rem;
      color: var(--amber);
      font-weight: 700;
    }
    .lyric-inline input { width: 165px; padding: 4px 8px; font-size: 0.84rem; color: var(--amber); }
    .m-head-right {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 8px;
    }
    .notes-strip {
      display: grid;
      grid-template-columns: repeat(var(--bar-steps, 16), minmax(50px, 1fr));
      gap: 4px;
      overflow-x: auto;
      padding-bottom: 4px;
    }
    .step-ruler {
      display: grid;
      grid-template-columns: repeat(var(--bar-steps, 16), minmax(50px, 1fr));
      gap: 4px;
      margin-bottom: -2px;
      overflow-x: auto;
    }
    .step-tick {
      font-size: 0.66rem;
      font-weight: 700;
      color: var(--muted);
      border-left: 1px solid rgba(255, 255, 255, 0.1);
      padding-left: 4px;
      opacity: 0.55;
      user-select: none;
    }
    .step-tick.is-beat {
      color: var(--blue);
      border-left-color: rgba(96, 165, 250, 0.45);
      opacity: 0.95;
    }
    .note-cell {
      grid-column: span var(--note-steps, 4);
      min-width: 0;
      background: rgba(59, 130, 246, 0.08);
      border: 1px solid rgba(96, 165, 250, 0.28);
      border-radius: 10px;
      padding: 5px 4px;
      display: flex;
      flex-direction: column;
      gap: 4px;
      align-items: center;
      position: relative;
      overflow: hidden;
    }
    .note-cell.is-rest {
      background: rgba(255, 255, 255, 0.02);
      border-style: dashed;
      border-color: rgba(255, 255, 255, 0.14);
      opacity: 0.72;
    }
    .note-cell.is-tie { border-color: rgba(251, 191, 36, 0.48); }
    .note-cell.is-paste-anchor {
      border-color: var(--green);
      box-shadow: 0 0 0 1px var(--green);
    }
    .note-cell.is-playing {
      border-color: var(--blue);
      background: rgba(96, 165, 250, 0.26);
    }
    .dur-bar {
      width: 100%;
      height: 4px;
      border-radius: 999px;
      background: linear-gradient(90deg, #3b82f6, #8b5cf6);
      opacity: 0.85;
    }
    .note-cell.is-rest .dur-bar {
      background: rgba(255, 255, 255, 0.16);
    }
    .dur-label {
      font-size: 0.66rem;
      font-weight: 700;
      color: var(--muted);
    }
    .hidden { display: none !important; }
    .btn-toggle.active {
      background: rgba(52, 211, 153, 0.18);
      border-color: rgba(52, 211, 153, 0.5);
      color: #6ee7b7;
    }
    .step-mini-row {
      display: flex;
      width: 100%;
      justify-content: space-between;
      gap: 3px;
    }
    .mini-act {
      flex: 1;
      border: 1px solid var(--border);
      background: rgba(255, 255, 255, 0.05);
      color: var(--text);
      border-radius: 6px;
      padding: 2px 1px;
      font-size: 0.68rem;
      font-weight: 700;
      cursor: pointer;
    }
    .mini-act:hover { background: rgba(255, 255, 255, 0.12); }
    .solfege-tag {
      font-size: 0.74rem;
      font-weight: 800;
      color: var(--blue);
      cursor: pointer;
      user-select: none;
    }
    .note-cell input.pitch-in {
      width: 100%;
      text-align: center;
      padding: 3px 4px;
      font-size: 0.82rem;
      color: var(--text);
    }
    .note-cell input.lyric-in {
      width: 100%;
      text-align: center;
      padding: 4px;
      font-size: 0.9rem;
      color: var(--amber);
    }
    .note-cell.needs-lyric {
      border-color: rgba(251, 191, 36, 0.55);
      background: rgba(251, 191, 36, 0.08);
    }
    .tie-tag { font-size: 0.65rem; color: var(--amber); opacity: 0.85; }
    .top-sticky-bar {
      position: sticky;
      top: 0;
      z-index: 30;
      background: rgba(13, 15, 23, 0.96);
      backdrop-filter: blur(10px);
      border-bottom: 1px solid var(--border);
      padding: 10px 16px;
      margin: 0 -16px 6px;
      display: flex;
      flex-direction: column;
      gap: 8px;
    }
    .top-sticky-inner {
      max-width: 1120px;
      width: 100%;
      margin: 0 auto;
      display: flex;
      flex-direction: column;
      gap: 8px;
    }
    .status { font-size: 0.86rem; font-weight: 700; color: var(--green); }
    .status.err { color: var(--red); }
  </style>
</head>
<body>
  <div class="top-sticky-bar">
    <div class="top-sticky-inner">
      <div class="row" style="justify-content: space-between;">
        <div class="row">
          <select id="songSelect"></select>
          <div class="seg-group" role="group" aria-label="曲庫公開或隱藏狀態" title="切換此曲在公開曲庫或隱藏曲庫（可跨曲目暫存，按右側儲存一次套用）">
            <button id="visPublicBtn" class="seg-btn active" type="button">🌐 公開</button>
            <button id="visHiddenBtn" class="seg-btn is-hidden-opt" type="button">🔒 隱藏</button>
          </div>
          <button id="moveUpBtn" class="btn btn-sm" type="button" title="上移排序">↑</button>
          <button id="moveDownBtn" class="btn btn-sm" type="button" title="下移排序">↓</button>
          <button id="deleteSongBtn" class="btn btn-ghost btn-sm" type="button" style="color:#f87171;">🗑 刪除此曲</button>
        </div>
        <div class="row">
          <span id="statusMsg" class="status"></span>
          <button id="saveLocalBtn" class="btn btn-primary btn-sm" type="button">💾 儲存至本機</button>
          <button id="savePushBtn" class="btn btn-green btn-sm" type="button">🚀 儲存並推上 GitHub</button>
          <button id="closeBtn" class="btn btn-ghost btn-sm" type="button">完成並關閉</button>
        </div>
      </div>
      <div class="row" style="justify-content: space-between;">
        <div class="row">
          <div id="partTabs" class="part-tabs"></div>
          <button id="continuousPlayBtn" class="btn btn-sm btn-primary btn-toggle" type="button" title="從目前位置或上次暫停處連續播放（空白鍵可隨時開始/暫停）">▶ 連續試聽</button>
          <button id="stopAudioBtn" class="btn btn-sm btn-ghost" type="button">⏹ 停止</button>
          <input id="jumpMeasureInput" type="number" min="1" placeholder="跳至小節" style="width: 96px;" />
          <button id="jumpMeasureBtn" class="btn btn-sm" type="button">跳轉</button>
        </div>
        <div class="row">
          <button id="lyricModeBtn" class="btn btn-sm btn-toggle active" type="button" aria-pressed="true">📝 歌詞編輯：開</button>
          <label class="row" style="font-size: 0.82rem; color: var(--muted); cursor: pointer;">
            <input id="auditionChordsCheck" type="checkbox" checked />
            🎹 試聽含和弦
          </label>
          <label class="row" style="font-size: 0.82rem; color: var(--muted); cursor: pointer;">
            <input id="auditionAllPartsCheck" type="checkbox" checked />
            合奏全部聲部
          </label>
          <label class="row" style="font-size: 0.82rem; color: var(--muted); cursor: pointer;">
            <input id="onlyActiveCheck" type="checkbox" checked />
            僅顯示有音符小節
          </label>
        </div>
      </div>
    </div>
  </div>

  <div class="wrap">
    <div>
      <h1>Singphony 樂譜微調與填詞工具</h1>
      <div class="sub">點擊音高可即時試聽・每小節可播伴奏核對・按 ⇤ / ⇥ 一鍵推拉整段歌詞</div>
    </div>

    <div class="card">
      <h2>基本資訊與聲部名稱</h2>
      <div class="row">
        <label class="field" style="flex: 1; min-width: 220px;">
          <span>歌曲名稱</span>
          <input id="titleInput" type="text" />
        </label>
        <label class="field" style="width: 110px;">
          <span>預設 BPM</span>
          <input id="bpmInput" type="number" min="40" max="200" />
        </label>
      </div>
      <div id="partsGrid" class="parts-grid"></div>
    </div>

    <div id="lyricCard" class="card">
      <div class="row" style="justify-content: space-between;">
        <h2>快速批量貼上歌詞（支援從指定音符開始）</h2>
        <span id="pasteAnchorBadge" class="sub" style="color: var(--green);">目前起始點：第 1 小節 第 1 個有效音</span>
      </div>
      <div class="row">
        <label class="field" style="width: 110px;">
          <span>起始小節</span>
          <input id="lyricStartMeasure" type="number" min="1" value="1" />
        </label>
        <label class="row" style="font-size: 0.82rem; color: var(--muted); cursor: pointer;">
          <input id="skipTiesCheck" type="checkbox" checked />
          跳過延音線後段 (tie stop)
        </label>
        <button id="loadExistingLyricsBtn" class="btn btn-sm" type="button" title="把目前曲目從起始點起的歌詞載入文字框方便批次修正">📥 載入現有歌詞到此框</button>
        <button id="undoLyricBtn" class="btn btn-sm" type="button" disabled title="復原上一次歌詞異動">↶ 復原歌詞</button>
        <button id="resetPasteAnchorBtn" class="btn btn-ghost btn-sm" type="button">重設為該小節第 1 音</button>
        <button id="clearLyricsBtn" class="btn btn-ghost btn-sm" type="button">清空此聲部歌詞</button>
      </div>
      <textarea id="lyricPasteArea" placeholder="在此貼上歌詞（自動略過空白、標點與 [M1] 小節標籤）。也可點上方「載入現有歌詞」改字後重新填入；或在下方任一小節「詞 [ ... ]」整節快修！"></textarea>
      <div class="row" style="justify-content: space-between;">
        <span id="lyricStats" class="sub"></span>
        <div class="row">
          <label class="row" style="font-size: 0.8rem; color: var(--muted); cursor: pointer;">
            <input id="clearTailLyricsCheck" type="checkbox" />
            填入後清空後方舊字
          </label>
          <button id="applyLyricsBtn" class="btn btn-primary" type="button">填入歌詞</button>
        </div>
      </div>
    </div>

    <div id="measuresCard" class="card">
      <div id="measuresList" class="measures-list"></div>
    </div>
  </div>

  <script>
    const BOOT = __BOOT_JSON__;
    const SHARP_NAMES = ['C', 'C#', 'D', 'Eb', 'E', 'F', 'F#', 'G', 'Ab', 'A', 'Bb', 'B'];
    const FLAT_NAMES = ['C', 'Db', 'D', 'Eb', 'E', 'F', 'Gb', 'G', 'Ab', 'A', 'Bb', 'B'];
    const SOLFEGE = ['Do', 'Di', 'Re', 'Me', 'Mi', 'Fa', 'Fi', 'Sol', 'Le', 'La', 'Te', 'Ti'];
    const STEP_SEMITONE = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };

    let currentSong = null;
    let activePartId = null;
    let pasteAnchor = { measureIdx: 0, noteIdx: -1 }; // noteIdx -1 means first valid note in measureIdx
    let lyricEditEnabled = true;
    let lyricUndoStack = [];

    let audioCtx = null;
    let stopTimerIds = [];
    let activeToneNodes = [];
    let playingHighlightEl = null;
    let playingBarEl = null;
    let playRunId = 0;
    let playbackState = { active: false, continuous: false, measureIndex: 0, resumeMeasureIndex: null };

    const songSelect = document.getElementById('songSelect');
    const titleInput = document.getElementById('titleInput');
    const bpmInput = document.getElementById('bpmInput');
    const visPublicBtn = document.getElementById('visPublicBtn');
    const visHiddenBtn = document.getElementById('visHiddenBtn');
    const partsGrid = document.getElementById('partsGrid');
    const partTabs = document.getElementById('partTabs');
    const onlyActiveCheck = document.getElementById('onlyActiveCheck');
    const auditionChordsCheck = document.getElementById('auditionChordsCheck');
    const auditionAllPartsCheck = document.getElementById('auditionAllPartsCheck');
    const lyricCard = document.getElementById('lyricCard');
    const lyricModeBtn = document.getElementById('lyricModeBtn');
    const lyricStartMeasure = document.getElementById('lyricStartMeasure');
    const skipTiesCheck = document.getElementById('skipTiesCheck');
    const pasteAnchorBadge = document.getElementById('pasteAnchorBadge');
    const lyricPasteArea = document.getElementById('lyricPasteArea');
    const lyricStats = document.getElementById('lyricStats');
    const undoLyricBtn = document.getElementById('undoLyricBtn');
    const clearTailLyricsCheck = document.getElementById('clearTailLyricsCheck');
    const jumpMeasureInput = document.getElementById('jumpMeasureInput');
    const continuousPlayBtn = document.getElementById('continuousPlayBtn');
    const measuresList = document.getElementById('measuresList');
    const statusMsg = document.getElementById('statusMsg');

    function setStatus(msg, isErr = false) {
      statusMsg.textContent = msg;
      statusMsg.className = isErr ? 'status err' : 'status';
    }

    let audioComp = null;

    function ensureAudio() {
      if (!audioCtx) {
        const Ctx = window.AudioContext || window.webkitAudioContext;
        audioCtx = new Ctx();
        audioComp = audioCtx.createDynamicsCompressor();
        audioComp.threshold.value = -14;
        audioComp.knee.value = 12;
        audioComp.ratio.value = 4;
        audioComp.attack.value = 0.005;
        audioComp.release.value = 0.16;
        audioComp.connect(audioCtx.destination);
      }
      if (audioCtx.state === 'suspended') audioCtx.resume();
    }

    function updatePlayButtonsUI() {
      const part = getActivePart();
      const totalM = part?.measures.length || 0;
      const curMNum = (playbackState.measureIndex ?? 0) + 1;
      const resMNum = playbackState.resumeMeasureIndex != null ? playbackState.resumeMeasureIndex + 1 : null;
      const isCont = playbackState.active && playbackState.continuous;
      [continuousPlayBtn].forEach((btn) => {
        if (!btn) return;
        btn.classList.toggle('active', isCont);
        btn.setAttribute('aria-pressed', String(isCont));
        if (isCont) {
          btn.textContent = `⏸ 暫停連播 (M${curMNum}/${totalM})`;
        } else if (resMNum != null && resMNum <= totalM) {
          btn.textContent = `▶ 繼續連播 (M${resMNum})`;
        } else {
          btn.textContent = '▶ 連續試聽';
        }
      });
    }

    function stopAudition(preserveResume = false) {
      const wasContinuous = playbackState.active && playbackState.continuous;
      const stoppedAt = playbackState.measureIndex;
      playRunId++;
      stopTimerIds.forEach((id) => clearTimeout(id));
      stopTimerIds = [];
      activeToneNodes.forEach(({ osc, env }) => {
        try {
          if (audioCtx) {
            const now = audioCtx.currentTime;
            env.gain.cancelScheduledValues(now);
            env.gain.setValueAtTime(Math.max(0.0001, env.gain.value), now);
            env.gain.exponentialRampToValueAtTime(0.0001, now + 0.02);
            osc.stop(now + 0.025);
          } else {
            osc.stop();
          }
        } catch (_e) {}
      });
      activeToneNodes = [];
      if (playingHighlightEl) {
        playingHighlightEl.classList.remove('is-playing');
        playingHighlightEl = null;
      }
      if (playingBarEl) {
        playingBarEl.classList.remove('is-playing-bar');
        playingBarEl = null;
      }
      playbackState.active = false;
      playbackState.continuous = false;
      if (preserveResume && wasContinuous) {
        playbackState.resumeMeasureIndex = stoppedAt;
        const mNum = getActivePart()?.measures[stoppedAt]?.number || (stoppedAt + 1);
        setStatus(`已暫停於第 ${mNum} 小節 — 可直接調整歌詞，再按「繼續連播」或空白鍵`);
      } else if (!preserveResume) {
        playbackState.resumeMeasureIndex = null;
      }
      updatePlayButtonsUI();
    }

    function playSingleTone(midi, delaySec = 0, durSec = 0.35, gainLevel = 0.28) {
      if (midi == null || midi < 24 || midi > 108) return;
      ensureAudio();
      const t = audioCtx.currentTime + Math.max(0.01, delaySec);
      const d = Math.max(0.08, durSec);
      const stopT = t + d + 0.06;
      const freq = 440 * Math.pow(2, (midi - 69) / 12);

      const osc1 = audioCtx.createOscillator();
      osc1.type = 'triangle';
      osc1.frequency.setValueAtTime(freq, t);

      const osc2 = audioCtx.createOscillator();
      osc2.type = 'sawtooth';
      osc2.frequency.setValueAtTime(freq, t);

      const filter = audioCtx.createBiquadFilter();
      filter.type = 'lowpass';
      filter.frequency.setValueAtTime(Math.min(2600, freq * 3.8), t);

      const mix2 = audioCtx.createGain();
      mix2.gain.value = 0.25;

      const env = audioCtx.createGain();
      const attack = Math.min(0.035, d * 0.25);
      const release = Math.min(0.06, d * 0.3);
      env.gain.setValueAtTime(0.0001, t);
      env.gain.linearRampToValueAtTime(gainLevel, t + attack);
      env.gain.linearRampToValueAtTime(gainLevel * 0.88, t + Math.max(attack, d - release));
      env.gain.exponentialRampToValueAtTime(0.0001, t + d + 0.04);

      osc1.connect(filter);
      osc2.connect(mix2);
      mix2.connect(filter);
      filter.connect(env);
      env.connect(audioComp || audioCtx.destination);

      const extraNodes = [];
      if (d > 0.35) {
        const lfo = audioCtx.createOscillator();
        const lfoGain = audioCtx.createGain();
        lfo.frequency.setValueAtTime(5.2, t);
        lfoGain.gain.setValueAtTime(0, t);
        lfoGain.gain.linearRampToValueAtTime(freq * 0.006, t + Math.min(0.28, d * 0.5));
        lfo.connect(lfoGain);
        lfoGain.connect(osc1.frequency);
        lfoGain.connect(osc2.frequency);
        lfo.start(t);
        lfo.stop(stopT);
        extraNodes.push(lfo);
      }

      const nodeRecs = [osc1, osc2, ...extraNodes].map((o) => ({ osc: o, env }));
      nodeRecs.forEach((r) => activeToneNodes.push(r));
      osc1.onended = () => {
        activeToneNodes = activeToneNodes.filter((item) => !nodeRecs.includes(item));
        try {
          osc1.disconnect();
          osc2.disconnect();
          filter.disconnect();
          env.disconnect();
        } catch (_e) {}
      };
      osc1.start(t);
      osc2.start(t);
      osc1.stop(stopT);
      osc2.stop(stopT);
    }

    function pitchLabelToMidi(label) {
      const m = /^([A-G])([#b]?)(\\d)$/.exec((label || '').trim());
      if (!m) return null;
      const alt = m[2] === '#' ? 1 : m[2] === 'b' ? -1 : 0;
      return (parseInt(m[3], 10) + 1) * 12 + STEP_SEMITONE[m[1]] + alt;
    }

    function midiToLabel(midi, preferFlat = false) {
      const names = preferFlat ? FLAT_NAMES : SHARP_NAMES;
      const pc = ((midi % 12) + 12) % 12;
      const oct = Math.floor(midi / 12) - 1;
      return names[pc] + oct;
    }

    function midiToSolfege(midi) {
      if (midi == null || !currentSong) return '休';
      const fifths = currentSong.keyFifths || 0;
      const tonicPc = ((fifths * 7) % 12 + 12) % 12;
      const deg = ((midi % 12) - tonicPc + 12) % 12;
      return SOLFEGE[deg];
    }

    function getActivePart() {
      return currentSong?.parts.find((p) => p.id === activePartId) || currentSong?.parts[0];
    }

    function getFilteredMeasures() {
      const part = getActivePart();
      if (!part) return [];
      if (!onlyActiveCheck.checked) return part.measures;
      return part.measures.filter((m) => m.notes.some((n) => !n.isRest));
    }

    const pendingVisibility = new Map();
    const songDrafts = new Map();
    BOOT.songs.forEach((s) => { s.origHidden = Boolean(s.hidden); });

    function getPendingHidden(file, fallbackHidden) {
      return pendingVisibility.has(file) ? pendingVisibility.get(file) : Boolean(fallbackHidden);
    }

    function hasSongContentEdits(song) {
      if (!song) return false;
      if (song.metaDirty) return true;
      return (song.parts || []).some((p) => (p.measures || []).some((m) => (m.notes || []).some((n) => n.dirty)));
    }

    function stashCurrentSongDraft() {
      if (!currentSong) return;
      currentSong.title = titleInput.value.trim() || currentSong.title;
      currentSong.bpm = parseInt(bpmInput.value, 10) || currentSong.bpm;
      if (hasSongContentEdits(currentSong)) {
        songDrafts.set(currentSong.file, currentSong);
      } else {
        songDrafts.delete(currentSong.file);
      }
      const bootItem = BOOT.songs.find((s) => s.file === currentSong.file);
      if (bootItem && currentSong.title) bootItem.title = currentSong.title;
    }

    function initSongPicker(selectedFile = BOOT.initialFile) {
      songSelect.innerHTML = '';
      BOOT.songs.forEach((s) => {
        const isHidden = getPendingHidden(s.file, s.hidden);
        const isDirty = pendingVisibility.has(s.file) || songDrafts.has(s.file);
        const opt = document.createElement('option');
        opt.value = s.file;
        opt.textContent = `${isHidden ? '🔒 ' : ''}${s.title}${isDirty ? ' *' : ''} (${s.file})`;
        if (s.file === selectedFile) opt.selected = true;
        songSelect.appendChild(opt);
      });
    }
    songSelect.addEventListener('change', () => loadSong(songSelect.value));

    async function loadSong(file) {
      stopAudition();
      if (currentSong && currentSong.file !== file) {
        stashCurrentSongDraft();
      }
      let data;
      if (songDrafts.has(file)) {
        data = songDrafts.get(file);
      } else {
        setStatus('讀取中...');
        const res = await fetch('/api/song?file=' + encodeURIComponent(file));
        data = await res.json();
        if (!res.ok) {
          setStatus(data.error || '讀取失敗', true);
          return;
        }
        data.origHidden = Boolean(data.hidden);
      }
      if (pendingVisibility.has(file)) {
        data.hidden = pendingVisibility.get(file);
      }
      currentSong = data;
      // Auto-select first vocal part that actually has notes
      const firstSinging = currentSong.parts.find((p) => p.measures.some((m) => m.notes.some((n) => !n.isRest)));
      activePartId = (firstSinging || currentSong.parts[0])?.id || null;
      setDefaultAnchorForPart();
      initSongPicker(currentSong.file);
      renderAll();
      const pendingCount = new Set([...pendingVisibility.keys(), ...songDrafts.keys()]).size;
      const pendingNote = pendingCount > 0 ? `（尚有 ${pendingCount} 首變更待儲存）` : '';
      setStatus('已載入：' + currentSong.title + pendingNote);
    }

    function setDefaultAnchorForPart() {
      const part = getActivePart();
      if (!part) {
        pasteAnchor = { measureIdx: 0, noteIdx: -1 };
        return;
      }
      const firstM = part.measures.find((m) => m.notes.some((n) => !n.isRest));
      pasteAnchor = { measureIdx: firstM ? firstM.index : 0, noteIdx: -1 };
      lyricStartMeasure.value = String(pasteAnchor.measureIdx + 1);
      updatePasteAnchorBadge();
    }

    function updatePasteAnchorBadge() {
      const part = getActivePart();
      const mNum = part?.measures[pasteAnchor.measureIdx]?.number || String(pasteAnchor.measureIdx + 1);
      if (pasteAnchor.noteIdx >= 0) {
        pasteAnchorBadge.textContent = `貼詞起始：第 ${mNum} 小節（指定音符）`;
      } else {
        pasteAnchorBadge.textContent = `貼詞起始：第 ${mNum} 小節 第 1 個有效音`;
      }
    }

    function renderVisibilitySwitch(isHidden) {
      visPublicBtn.classList.toggle('active', !isHidden);
      visHiddenBtn.classList.toggle('active', isHidden);
    }

    function setCurrentSongVisibility(hidden) {
      if (!currentSong) return;
      const nextHidden = Boolean(hidden);
      currentSong.hidden = nextHidden;
      const bootItem = BOOT.songs.find((s) => s.file === currentSong.file);
      const origHidden = bootItem ? Boolean(bootItem.origHidden) : Boolean(currentSong.origHidden);
      if (nextHidden === origHidden) {
        pendingVisibility.delete(currentSong.file);
      } else {
        pendingVisibility.set(currentSong.file, nextHidden);
      }
      if (bootItem) bootItem.hidden = nextHidden;
      initSongPicker(currentSong.file);
      renderVisibilitySwitch(nextHidden);
      if (pendingVisibility.size > 0) {
        setStatus(`已暫存「${currentSong.title}」為${nextHidden ? '隱藏' : '公開'}（共 ${pendingVisibility.size} 首待儲存）`);
      } else {
        setStatus(`已恢復「${currentSong.title}」原本狀態`);
      }
    }

    visPublicBtn.addEventListener('click', () => setCurrentSongVisibility(false));
    visHiddenBtn.addEventListener('click', () => setCurrentSongVisibility(true));
    titleInput.addEventListener('input', () => {
      if (!currentSong) return;
      currentSong.title = titleInput.value;
      currentSong.metaDirty = true;
    });
    bpmInput.addEventListener('input', () => {
      if (!currentSong) return;
      const v = parseInt(bpmInput.value, 10);
      if (v) currentSong.bpm = v;
      currentSong.metaDirty = true;
    });

    function renderAll() {
      titleInput.value = currentSong.title;
      bpmInput.value = String(currentSong.bpm);
      renderVisibilitySwitch(Boolean(currentSong.hidden));
      renderPartsUI();
      updateMeasureBounds();
      renderMeasures();
      updateLyricStats();
    }

    function renderPartsUI() {
      partsGrid.innerHTML = '';
      partTabs.innerHTML = '';
      currentSong.parts.forEach((p) => {
        const lbl = document.createElement('label');
        lbl.className = 'field';
        const span = document.createElement('span');
        span.textContent = `聲部 ${p.id}`;
        const inp = document.createElement('input');
        inp.type = 'text';
        inp.value = p.name;
        inp.addEventListener('input', () => {
          p.name = inp.value;
          currentSong.metaDirty = true;
          const tb = partTabs.querySelector(`[data-part="${p.id}"]`);
          if (tb) tb.textContent = `${p.name || p.id} (${p.singingMeasures}小節)`;
        });
        lbl.append(span, inp);
        partsGrid.appendChild(lbl);

        const tab = document.createElement('button');
        tab.type = 'button';
        tab.dataset.part = p.id;
        tab.className = `tab-btn${p.id === activePartId ? ' active' : ''}`;
        tab.textContent = `${p.name || p.id} (${p.singingMeasures}小節)`;
        tab.addEventListener('click', () => {
          stopAudition();
          activePartId = p.id;
          setDefaultAnchorForPart();
          renderAll();
        });
        partTabs.appendChild(tab);
      });
    }

    function updateMeasureBounds() {
      const part = getActivePart();
      const maxM = part ? part.measures.length : 1;
      lyricStartMeasure.max = String(Math.max(1, maxM));
      jumpMeasureInput.max = String(Math.max(1, maxM));
    }

    function getNoteStreamFrom(part, startMeasureIdx, startNoteIdx, skipTies) {
      const stream = [];
      let started = startNoteIdx < 0;
      for (let i = startMeasureIdx; i < part.measures.length; i++) {
        for (const n of part.measures[i].notes) {
          if (!started) {
            if (i === startMeasureIdx && n.index === startNoteIdx) started = true;
            else continue;
          }
          if (!n.isRest && (!skipTies || !n.isTieStop)) {
            stream.push(n);
          }
        }
      }
      return stream;
    }

    function pushLyricUndo() {
      const part = getActivePart();
      if (!part) return;
      const snap = {
        partId: part.id,
        measures: part.measures.map((m) => m.notes.map((n) => ({ l: n.lyric || '', d: Boolean(n.dirty) }))),
      };
      lyricUndoStack.push(snap);
      if (lyricUndoStack.length > 25) lyricUndoStack.shift();
      if (undoLyricBtn) undoLyricBtn.disabled = false;
    }

    function undoLastLyricAction() {
      if (lyricUndoStack.length === 0) return;
      const snap = lyricUndoStack.pop();
      const part = currentSong?.parts.find((p) => p.id === snap.partId);
      if (part) {
        part.measures.forEach((m, mi) => {
          const row = snap.measures[mi];
          if (!row) return;
          m.notes.forEach((n, ni) => {
            if (row[ni]) {
              n.lyric = row[ni].l;
              n.dirty = true;
            }
          });
        });
        renderMeasures();
        setStatus('已復原上一步歌詞變更');
      }
      if (undoLyricBtn) undoLyricBtn.disabled = lyricUndoStack.length === 0;
    }

    function getEligibleMeasureNotes(measure, skipTies) {
      return measure.notes.filter((n) => !n.isRest && (!skipTies || !n.isTieStop));
    }

    function shiftMeasureLyrics(measureIdx, dir) {
      const part = getActivePart();
      const m = part?.measures[measureIdx];
      if (!m) return;
      const stream = getEligibleMeasureNotes(m, skipTiesCheck.checked);
      if (stream.length === 0) return;
      pushLyricUndo();
      if (dir > 0) {
        for (let i = stream.length - 1; i >= 1; i--) {
          stream[i].lyric = stream[i - 1].lyric;
          stream[i].dirty = true;
        }
        stream[0].lyric = '';
        stream[0].dirty = true;
        setStatus(`已只將第 ${m.number} 小節歌詞往右推 1 格（不影響後面小節）`);
      } else {
        for (let i = 0; i < stream.length - 1; i++) {
          stream[i].lyric = stream[i + 1].lyric;
          stream[i].dirty = true;
        }
        stream[stream.length - 1].lyric = '';
        stream[stream.length - 1].dirty = true;
        setStatus(`已只將第 ${m.number} 小節歌詞往左拉 1 格（不影響後面小節）`);
      }
      renderMeasures();
    }

    function shiftLyrics(fromMeasureIdx, fromNoteIdx, dir) {
      const part = getActivePart();
      if (!part) return;
      const stream = getNoteStreamFrom(part, fromMeasureIdx, fromNoteIdx, skipTiesCheck.checked);
      if (stream.length === 0) return;
      pushLyricUndo();

      if (dir > 0) {
        for (let i = stream.length - 1; i >= 1; i--) {
          if (stream[i].lyric !== stream[i - 1].lyric) {
            stream[i].lyric = stream[i - 1].lyric;
            stream[i].dirty = true;
          }
        }
        stream[0].lyric = '';
        stream[0].dirty = true;
        setStatus('已將歌詞從該音符起往後移 1 格（留白當作延音）');
      } else {
        for (let i = 0; i < stream.length - 1; i++) {
          if (stream[i].lyric !== stream[i + 1].lyric) {
            stream[i].lyric = stream[i + 1].lyric;
            stream[i].dirty = true;
          }
        }
        stream[stream.length - 1].lyric = '';
        stream[stream.length - 1].dirty = true;
        setStatus('已將後方歌詞往前拉 1 格');
      }
      renderMeasures();
    }

      const CHORD_INTERVALS = {
        '': [0, 4, 7],
        'm': [0, 3, 7],
        '7': [0, 4, 7, 10],
        'maj7': [0, 4, 7, 11],
        'm7': [0, 3, 7, 10],
        'dim': [0, 3, 6],
        'dim7': [0, 3, 6, 9],
        'm7b5': [0, 3, 6, 10],
        'aug': [0, 4, 8],
        'sus2': [0, 2, 7],
        'sus4': [0, 5, 7],
        '7sus4': [0, 5, 7, 10],
        '6': [0, 4, 7, 9],
        'm6': [0, 3, 7, 9],
        'add9': [0, 4, 7, 14],
        '9': [0, 4, 7, 10, 14],
        'm9': [0, 3, 7, 10, 14],
        'maj9': [0, 4, 7, 11, 14],
      };

      function parseChordToMidis(token) {
        const clean = (token || '').trim().replace(/♭/g, 'b').replace(/♯/g, '#');
        const m = /^([A-G])([#b]?)(.*?)(?:\\/([A-G][#b]?))?$/.exec(clean);
        if (!m) return [];
        const alt = m[2] === '#' ? 1 : m[2] === 'b' ? -1 : 0;
        const rootPc = ((STEP_SEMITONE[m[1]] + alt) % 12 + 12) % 12;
        const qualRaw = (m[3] || '').trim();
        const intervals = CHORD_INTERVALS[qualRaw] || CHORD_INTERVALS[qualRaw.toLowerCase()] || CHORD_INTERVALS[''];
        const rootMidi = 48 + rootPc; // C3..B3
        const notes = intervals.map((iv) => rootMidi + iv);
        if (m[4]) {
          const bm = /^([A-G])([#b]?)$/.exec(m[4]);
          if (bm) {
            const bAlt = bm[2] === '#' ? 1 : bm[2] === 'b' ? -1 : 0;
            const bassPc = ((STEP_SEMITONE[bm[1]] + bAlt) % 12 + 12) % 12;
            notes.unshift(36 + bassPc); // C2..B2 bass
          }
        }
        return notes;
      }

      function playChordTone(midi, offsetSec, durSec, gainLevel = 0.055) {
        if (!audioCtx || midi == null) return;
        const t = audioCtx.currentTime + 0.015 + offsetSec;
        const d = Math.max(0.12, durSec);
        const freq = 440 * Math.pow(2, (midi - 69) / 12);
        const osc = audioCtx.createOscillator();
        osc.type = 'triangle';
        osc.frequency.setValueAtTime(freq, t);
        const env = audioCtx.createGain();
        env.gain.setValueAtTime(0.0001, t);
        env.gain.linearRampToValueAtTime(gainLevel, t + 0.018);
        env.gain.exponentialRampToValueAtTime(Math.max(0.0002, gainLevel * 0.35), t + Math.min(d, 0.9));
        env.gain.exponentialRampToValueAtTime(0.0001, t + d + 0.06);
        osc.connect(env);
        env.connect(audioComp || audioCtx.destination);
        const rec = { osc, env };
        activeToneNodes.push(rec);
        osc.onended = () => {
          activeToneNodes = activeToneNodes.filter((item) => item !== rec);
          try { osc.disconnect(); env.disconnect(); } catch (_e) {}
        };
        osc.start(t);
        osc.stop(t + d + 0.08);
      }

      function scheduleMeasureStep(measureIndex, continuous, runId) {
      if (!currentSong || runId !== playRunId) return;
      const focusPart = getActivePart();
      if (!focusPart || measureIndex >= focusPart.measures.length) {
        stopAudition(false);
        if (continuous) setStatus('連續試聽完畢');
        return;
      }

      playbackState.active = true;
      playbackState.continuous = continuous;
      playbackState.measureIndex = measureIndex;
      if (continuous) playbackState.resumeMeasureIndex = measureIndex;
      updatePlayButtonsUI();

      const cardEl = measuresList.querySelector(`.m-card[data-measure-index="${measureIndex}"]`);
      if (playingBarEl) playingBarEl.classList.remove('is-playing-bar');
      playingBarEl = cardEl || null;
      if (playingBarEl) {
        playingBarEl.classList.add('is-playing-bar');
        if (continuous) {
          playingBarEl.scrollIntoView({ behavior: 'smooth', block: 'center' });
        }
      }

      const bpm = parseInt(bpmInput.value, 10) || currentSong.bpm || 72;
      const secPerBeat = 60 / bpm;
      const partsToPlay = auditionAllPartsCheck.checked ? currentSong.parts : [focusPart];
      const focusM = focusPart.measures[measureIndex];
      const noteDurSum = focusM ? focusM.notes.reduce((acc, n) => acc + (n.durationBeats || 0), 0) : 0;
      const barBeats = Math.max(1, focusM?.measureBeats || noteDurSum || 4);
      const barDurSec = barBeats * secPerBeat;
      let maxDurSec = barDurSec;

      if (auditionChordsCheck.checked) {
        const chordStr = (currentSong.measureChords?.[measureIndex] || '').trim();
        if (chordStr) {
          const tokens = chordStr.split(/\\s+/).filter(Boolean);
          const sliceSec = barDurSec / Math.max(1, tokens.length);
          tokens.forEach((tok, idx) => {
            const midis = parseChordToMidis(tok);
            const offSec = idx * sliceSec;
            const dSec = Math.max(0.18, sliceSec * 0.94);
            midis.forEach((mNote) => playChordTone(mNote, offSec, dSec, 0.055));
          });
        }
      }

      partsToPlay.forEach((p) => {
        if (!p) return;
        const m = p.measures[measureIndex];
        if (!m) return;
        const isFocus = p.id === activePartId;
        const vol = isFocus ? 0.25 : 0.08;
        m.notes.forEach((n) => {
          const dSec = Math.max(0.12, (n.durationBeats || 1) * secPerBeat * 0.92);
          const offSec = (n.offsetBeats || 0) * secPerBeat;
          maxDurSec = Math.max(maxDurSec, offSec + dSec);
          if (!n.isRest && n.midi != null) {
            playSingleTone(n.midi, offSec, dSec, vol);
          }
        });
      });

      if (focusM && cardEl) {
        const noteEls = cardEl.querySelectorAll('.note-cell');
        focusM.notes.forEach((n, idx) => {
          const offMs = (n.offsetBeats || 0) * secPerBeat * 1000;
          const id = setTimeout(() => {
            if (runId !== playRunId) return;
            if (playingHighlightEl) playingHighlightEl.classList.remove('is-playing');
            playingHighlightEl = noteEls[idx] || null;
            if (playingHighlightEl) playingHighlightEl.classList.add('is-playing');
          }, offMs);
          stopTimerIds.push(id);
        });
      }

      if (continuous) {
        const nextId = setTimeout(() => scheduleMeasureStep(measureIndex + 1, true, runId), barDurSec * 1000);
        stopTimerIds.push(nextId);
      } else {
        const endId = setTimeout(() => {
          if (runId === playRunId) stopAudition(false);
        }, (maxDurSec + 0.15) * 1000);
        stopTimerIds.push(endId);
      }
    }

    function auditionMeasure(measureIndex) {
      stopAudition(false);
      ensureAudio();
      scheduleMeasureStep(measureIndex, false, playRunId);
    }

    function startContinuousPlayback(startMeasureIndex = null) {
      if (!currentSong) return;
      const part = getActivePart();
      if (!part || part.measures.length === 0) return;
      let startIdx = startMeasureIndex;
      if (startIdx == null) {
        if (playbackState.resumeMeasureIndex != null && playbackState.resumeMeasureIndex < part.measures.length) {
          startIdx = playbackState.resumeMeasureIndex;
        } else {
          const list = getFilteredMeasures();
          startIdx = list[0] ? list[0].index : 0;
        }
      }
      stopAudition(false);
      ensureAudio();
      setStatus(`連續試聽中（第 ${startIdx + 1} 小節起）— 發現錯字按暫停即可調整`);
      scheduleMeasureStep(startIdx, true, playRunId);
    }

    function toggleContinuousPlayback() {
      if (playbackState.active && playbackState.continuous) {
        stopAudition(true);
      } else {
        startContinuousPlayback();
      }
    }

    function renderMeasures() {
      measuresList.innerHTML = '';
      const list = getFilteredMeasures();
      if (list.length === 0) {
        const msg = document.createElement('div');
        msg.className = 'sub';
        msg.textContent = '此篩選下無小節可顯示（可取消勾選「僅顯示有音符小節」檢視全部）。';
        measuresList.appendChild(msg);
        return;
      }

      const preferFlat = (currentSong.keyFifths || 0) < 0;

      list.forEach((m) => {
        const card = document.createElement('div');
        const allRest = !m.notes.some((n) => !n.isRest);
        card.className = 'm-card' + (allRest ? ' is-all-rest' : '');
        card.dataset.measureIndex = String(m.index);

        const head = document.createElement('div');
        head.className = 'm-head';

        const leftHead = document.createElement('div');
        leftHead.className = 'row';
        const badge = document.createElement('span');
        badge.className = 'm-badge';
        badge.textContent = `第 ${m.number} 小節`;

        const playM = document.createElement('button');
        playM.type = 'button';
        playM.className = 'btn btn-sm';
        playM.textContent = '▶ 試聽本節';
        playM.addEventListener('click', () => auditionMeasure(m.index));

        const playFromBtn = document.createElement('button');
        playFromBtn.type = 'button';
        playFromBtn.className = 'btn btn-sm btn-ghost';
        playFromBtn.textContent = '▶▶ 從此連播';
        playFromBtn.title = '從此小節起連續播放以邊聽邊核對歌詞（可隨時暫停修改）';
        playFromBtn.addEventListener('click', () => startContinuousPlayback(m.index));

        leftHead.append(badge, playM, playFromBtn);

        const headRight = document.createElement('div');
        headRight.className = 'm-head-right';

        if (lyricEditEnabled) {
          const barLyrWrap = document.createElement('label');
          barLyrWrap.className = 'lyric-inline';
          barLyrWrap.textContent = '詞 ';
          const eligNotes = getEligibleMeasureNotes(m, skipTiesCheck.checked);
          const barLyrIn = document.createElement('input');
          barLyrIn.type = 'text';
          barLyrIn.placeholder = '整節快修歌詞';
          barLyrIn.title = '直接改這小節歌詞並按 Enter（不影響後面小節）';
          barLyrIn.value = eligNotes.map((n) => n.lyric || '').join('');
          const commitBarLyric = () => {
            const curVal = eligNotes.map((n) => n.lyric || '').join('');
            const chars = extractTokens(barLyrIn.value);
            if (chars.join('') === curVal) return;
            pushLyricUndo();
            eligNotes.forEach((n, idx) => {
              n.lyric = chars[idx] || '';
              n.dirty = true;
            });
            renderMeasures();
            setStatus(`已更新第 ${m.number} 小節歌詞（共 ${chars.length} 字）`);
          };
          barLyrIn.addEventListener('keydown', (e) => {
            if (e.key === 'Enter') {
              e.preventDefault();
              commitBarLyric();
            }
          });
          barLyrIn.addEventListener('change', commitBarLyric);

          const mPullBtn = document.createElement('button');
          mPullBtn.type = 'button';
          mPullBtn.className = 'mini-act';
          mPullBtn.textContent = '本節⇤';
          mPullBtn.title = '只將本小節歌詞左拉 1 格（不改動後續小節）';
          mPullBtn.addEventListener('click', () => shiftMeasureLyrics(m.index, -1));

          const mPushBtn = document.createElement('button');
          mPushBtn.type = 'button';
          mPushBtn.className = 'mini-act';
          mPushBtn.textContent = '本節⇥';
          mPushBtn.title = '只將本小節歌詞右推 1 格（不改動後續小節）';
          mPushBtn.addEventListener('click', () => shiftMeasureLyrics(m.index, 1));

          barLyrWrap.append(barLyrIn, mPullBtn, mPushBtn);
          headRight.appendChild(barLyrWrap);
        }

        const chordWrap = document.createElement('label');
        chordWrap.className = 'chord-inline';
        chordWrap.textContent = '和弦 ';
        const chordIn = document.createElement('input');
        chordIn.type = 'text';
        chordIn.placeholder = '例如 C G/B Am';
        chordIn.value = currentSong.measureChords[m.index] || '';
        chordIn.addEventListener('input', () => {
          currentSong.measureChords[m.index] = chordIn.value.trim();
          currentSong.metaDirty = true;
        });
        chordWrap.appendChild(chordIn);
        headRight.appendChild(chordWrap);
        head.append(leftHead, headRight);
        card.appendChild(head);

        const totalNoteBeats = m.notes.reduce((acc, n) => acc + (n.durationBeats || 0), 0);
        const barSteps = Math.max(4, Math.round(Math.max(m.measureBeats || 4, totalNoteBeats) * 4));
        const stepsPerBeat = Math.max(1, Math.round((4 / (m.beatType || 4)) * 4));

        const ruler = document.createElement('div');
        ruler.className = 'step-ruler';
        ruler.style.setProperty('--bar-steps', String(barSteps));
        for (let s = 0; s < barSteps; s++) {
          const tick = document.createElement('div');
          const isBeat = s % stepsPerBeat === 0;
          tick.className = 'step-tick' + (isBeat ? ' is-beat' : '');
          tick.textContent = isBeat ? String(Math.floor(s / stepsPerBeat) + 1) : '·';
          ruler.appendChild(tick);
        }
        card.appendChild(ruler);

        const strip = document.createElement('div');
        strip.className = 'notes-strip';
        strip.style.setProperty('--bar-steps', String(barSteps));
        m.notes.forEach((n) => {
          const noteSteps = Math.max(1, Math.round((n.durationBeats || 0.25) * 4));
          const isAnchor = lyricEditEnabled && pasteAnchor.measureIdx === m.index && pasteAnchor.noteIdx === n.index;
          const cell = document.createElement('div');
          const hasBarLyrics = m.notes.some((x) => Boolean(x.lyric));
          const needsLyric = lyricEditEnabled && !n.isRest && !n.isTieStop && hasBarLyrics && !n.lyric;
          cell.className =
            'note-cell' +
            (n.isRest ? ' is-rest' : '') +
            (n.isTieStop ? ' is-tie' : '') +
            (isAnchor ? ' is-paste-anchor' : '') +
            (needsLyric ? ' needs-lyric' : '');
          cell.style.setProperty('--note-steps', String(noteSteps));

          const stepRow = document.createElement('div');
          stepRow.className = 'step-mini-row';
          const upBtn = document.createElement('button');
          upBtn.type = 'button';
          upBtn.className = 'mini-act';
          upBtn.textContent = '▲';
          upBtn.title = '升高半音 (+1)';

          const dnBtn = document.createElement('button');
          dnBtn.type = 'button';
          dnBtn.className = 'mini-act';
          dnBtn.textContent = '▼';
          dnBtn.title = '降低半音 (-1)';

          const restBtn = document.createElement('button');
          restBtn.type = 'button';
          restBtn.className = 'mini-act';
          restBtn.textContent = '休';
          restBtn.title = '切換為休止符 (REST)';
          stepRow.append(upBtn, dnBtn, restBtn);

          const solEl = document.createElement('div');
          solEl.className = 'solfege-tag';
          solEl.textContent = n.isRest ? '休止' : midiToSolfege(n.midi);
          solEl.title = '點擊試聽此音';
          solEl.addEventListener('click', () => {
            if (!n.isRest && n.midi != null) playSingleTone(n.midi, 0, 0.45, 0.28);
          });

          const pIn = document.createElement('input');
          pIn.type = 'text';
          pIn.className = 'pitch-in';
          pIn.value = n.pitchLabel;

          const lIn = document.createElement('input');
          lIn.type = 'text';
          lIn.className = 'lyric-in';
          lIn.placeholder = n.isRest ? '—' : '詞';
          lIn.value = n.lyric || '';
          lIn.disabled = n.isRest;

          function applyPitch(newMidi) {
            if (newMidi == null) {
              n.isRest = true;
              n.midi = null;
              n.pitchLabel = 'REST';
            } else {
              const clamped = Math.max(36, Math.min(96, newMidi));
              n.isRest = false;
              n.midi = clamped;
              n.pitchLabel = midiToLabel(clamped, preferFlat);
              playSingleTone(clamped, 0, 0.4, 0.26);
            }
            n.dirty = true;
            pIn.value = n.pitchLabel;
            solEl.textContent = n.isRest ? '休止' : midiToSolfege(n.midi);
            lIn.disabled = n.isRest;
          }

          upBtn.addEventListener('click', () => applyPitch((n.midi ?? 60) + 1));
          dnBtn.addEventListener('click', () => applyPitch((n.midi ?? 60) - 1));
          restBtn.addEventListener('click', () => applyPitch(n.isRest ? 60 : null));
          pIn.addEventListener('change', () => {
            const val = pIn.value.trim().toUpperCase();
            if (val === 'REST') applyPitch(null);
            else {
              const parsed = pitchLabelToMidi(pIn.value.trim());
              if (parsed != null) applyPitch(parsed);
            }
          });
          lIn.addEventListener('input', () => {
            n.lyric = lIn.value.trim();
            n.dirty = true;
          });
          lIn.addEventListener('keydown', (e) => {
            if (e.key === 'ArrowRight' || e.key === 'Enter' || e.key === 'ArrowLeft') {
              const allInputs = Array.from(measuresList.querySelectorAll('input.lyric-in:not(:disabled)'));
              const curIdx = allInputs.indexOf(lIn);
              if (curIdx >= 0) {
                const nextIdx = e.key === 'ArrowLeft' ? curIdx - 1 : curIdx + 1;
                if (allInputs[nextIdx]) {
                  e.preventDefault();
                  allInputs[nextIdx].focus();
                  allInputs[nextIdx].select();
                }
              }
            }
          });

          const durBar = document.createElement('div');
          durBar.className = 'dur-bar';
          const durLbl = document.createElement('div');
          durLbl.className = 'dur-label';
          durLbl.textContent = `${Number((n.durationBeats || 0.25).toFixed(2))}拍 (${noteSteps}/16)`;

          if (lyricEditEnabled) {
            const lyrOps = document.createElement('div');
            lyrOps.className = 'step-mini-row';
            const pullBtn = document.createElement('button');
            pullBtn.type = 'button';
            pullBtn.className = 'mini-act';
            pullBtn.textContent = '⇤';
            pullBtn.title = '刪除此字並把後方歌詞往前拉一格';
            pullBtn.disabled = n.isRest;
            pullBtn.addEventListener('click', () => shiftLyrics(m.index, n.index, -1));

            const anchorBtn = document.createElement('button');
            anchorBtn.type = 'button';
            anchorBtn.className = 'mini-act';
            anchorBtn.textContent = '貼';
            anchorBtn.title = '設為批量貼詞起點';
            anchorBtn.disabled = n.isRest;
            anchorBtn.addEventListener('click', () => {
              pasteAnchor = { measureIdx: m.index, noteIdx: n.index };
              lyricStartMeasure.value = String(m.index + 1);
              updatePasteAnchorBadge();
              updateLyricStats();
              renderMeasures();
            });

            const pushBtn = document.createElement('button');
            pushBtn.type = 'button';
            pushBtn.className = 'mini-act';
            pushBtn.textContent = '⇥';
            pushBtn.title = '此格留白（延音），後方歌詞往右推一格';
            pushBtn.disabled = n.isRest;
            pushBtn.addEventListener('click', () => shiftLyrics(m.index, n.index, 1));

            lyrOps.append(pullBtn, anchorBtn, pushBtn);
            cell.append(stepRow, solEl, pIn, lIn, lyrOps, durBar, durLbl);
          } else {
            cell.append(stepRow, solEl, pIn, durBar, durLbl);
          }
          if (n.isTieStop) {
            const tag = document.createElement('span');
            tag.className = 'tie-tag';
            tag.textContent = '延音線';
            cell.appendChild(tag);
          }
          strip.appendChild(cell);
        });
        card.appendChild(strip);
        measuresList.appendChild(card);
      });
    }

    function extractTokens(text) {
      const noTags = (text || '').replace(/\\[M[^\\]]*\\]/gi, ' ');
      const cleaned = noTags.replace(/[\\s，。、；：！？「」『』（）()\\[\\].,!?;:"'—\\-]/g, '');
      return Array.from(cleaned);
    }

    function updateLyricStats() {
      const part = getActivePart();
      if (!part) return;
      const stream = getNoteStreamFrom(part, pasteAnchor.measureIdx, pasteAnchor.noteIdx, skipTiesCheck.checked);
      const tokens = extractTokens(lyricPasteArea.value);
      lyricStats.textContent = `貼上字數：${tokens.length} 字 · 自起始點起可用音符格：${stream.length} 格`;
    }

    lyricModeBtn.addEventListener('click', () => {
      lyricEditEnabled = !lyricEditEnabled;
      lyricModeBtn.classList.toggle('active', lyricEditEnabled);
      lyricModeBtn.setAttribute('aria-pressed', String(lyricEditEnabled));
      lyricModeBtn.textContent = lyricEditEnabled ? '📝 歌詞編輯：開' : '📝 歌詞編輯：關';
      lyricCard.classList.toggle('hidden', !lyricEditEnabled);
      renderMeasures();
    });

    onlyActiveCheck.addEventListener('change', () => {
      renderMeasures();
    });
    document.getElementById('jumpMeasureBtn').addEventListener('click', () => {
      const targetM = Math.max(1, parseInt(jumpMeasureInput.value, 10) || 1) - 1;
      const list = getFilteredMeasures();
      let targetObj = list.find((m) => m.index >= targetM) || list[list.length - 1];
      if (!targetObj) return;
      const el = measuresList.querySelector(`.m-card[data-measure-index="${targetObj.index}"]`);
      if (el) {
        el.scrollIntoView({ behavior: 'smooth', block: 'center' });
        el.classList.add('is-playing-bar');
        setTimeout(() => {
          if (playingBarEl !== el) el.classList.remove('is-playing-bar');
        }, 1400);
      }
    });
    document.getElementById('continuousPlayBtn').addEventListener('click', toggleContinuousPlayback);
    document.getElementById('stopAudioBtn').addEventListener('click', () => stopAudition(false));
    document.addEventListener('keydown', (e) => {
      if (e.code !== 'Space') return;
      const tag = document.activeElement?.tagName;
      if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
      e.preventDefault();
      toggleContinuousPlayback();
    });

    lyricStartMeasure.addEventListener('change', () => {
      const mIdx = Math.max(0, (parseInt(lyricStartMeasure.value, 10) || 1) - 1);
      pasteAnchor = { measureIdx: mIdx, noteIdx: -1 };
      updatePasteAnchorBadge();
      updateLyricStats();
      renderMeasures();
    });
    document.getElementById('resetPasteAnchorBtn').addEventListener('click', () => {
      pasteAnchor.noteIdx = -1;
      updatePasteAnchorBadge();
      updateLyricStats();
      renderMeasures();
    });
    lyricPasteArea.addEventListener('input', updateLyricStats);
    skipTiesCheck.addEventListener('change', updateLyricStats);

    if (undoLyricBtn) {
      undoLyricBtn.addEventListener('click', undoLastLyricAction);
    }
    document.getElementById('loadExistingLyricsBtn').addEventListener('click', () => {
      const part = getActivePart();
      if (!part) return;
      const lines = [];
      let started = pasteAnchor.noteIdx < 0;
      for (let i = pasteAnchor.measureIdx; i < part.measures.length; i++) {
        const m = part.measures[i];
        const barChars = [];
        for (const n of m.notes) {
          if (!started) {
            if (i === pasteAnchor.measureIdx && n.index === pasteAnchor.noteIdx) started = true;
            else continue;
          }
          if (!n.isRest && (!skipTiesCheck.checked || !n.isTieStop)) {
            if (n.lyric) barChars.push(n.lyric);
          }
        }
        if (barChars.length > 0) {
          lines.push(`[M${m.number}] ${barChars.join('')}`);
        }
      }
      lyricPasteArea.value = lines.join('\\n');
      updateLyricStats();
      setStatus(`已載入第 ${pasteAnchor.measureIdx + 1} 小節起之歌詞至文字框，可直接修改後按「填入歌詞」`);
    });

    document.getElementById('applyLyricsBtn').addEventListener('click', () => {
      const part = getActivePart();
      if (!part) return;
      const tokens = extractTokens(lyricPasteArea.value);
      const stream = getNoteStreamFrom(part, pasteAnchor.measureIdx, pasteAnchor.noteIdx, skipTiesCheck.checked);
      pushLyricUndo();
      let count = 0;
      for (let i = 0; i < tokens.length && i < stream.length; i++) {
        stream[i].lyric = tokens[i];
        stream[i].dirty = true;
        count++;
      }
      if (clearTailLyricsCheck && clearTailLyricsCheck.checked) {
        for (let i = tokens.length; i < stream.length; i++) {
          if (stream[i].lyric) {
            stream[i].lyric = '';
            stream[i].dirty = true;
          }
        }
      }
      renderMeasures();
      setStatus(`已填入 ${count} 個字至 ${part.name || part.id}（可用「本節⇤/⇥」或「復原歌詞」調整）`);
    });

    document.getElementById('clearLyricsBtn').addEventListener('click', () => {
      const part = getActivePart();
      if (!part) return;
      pushLyricUndo();
      part.measures.forEach((m) => m.notes.forEach((n) => {
        if (n.lyric) {
          n.lyric = '';
          n.dirty = true;
        }
      }));
      renderMeasures();
      setStatus(`已清空 ${part.name || part.id} 的歌詞`);
    });

    async function reorderSong(direction) {
      if (!currentSong) return;
      const res = await fetch('/api/reorder', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ file: currentSong.file, direction }),
      });
      const data = await res.json();
      if (!res.ok) {
        setStatus(data.error || '排序失敗', true);
        return;
      }
      BOOT.songs = data.songs;
      BOOT.songs.forEach((s) => { s.origHidden = Boolean(s.hidden); });
      initSongPicker(currentSong.file);
      setStatus('已更新曲庫排序（可按「儲存並推上 GitHub」同步）');
    }

    async function deleteCurrentSong() {
      if (!currentSong) return;
      if (!window.confirm(`確定要從曲庫刪除「${currentSong.title}」並移除檔案嗎？`)) return;
      const res = await fetch('/api/delete', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ file: currentSong.file }),
      });
      const data = await res.json();
      if (!res.ok) {
        setStatus(data.error || '刪除失敗', true);
        return;
      }
      pendingVisibility.delete(currentSong.file);
      songDrafts.delete(currentSong.file);
      BOOT.songs = data.songs;
      BOOT.songs.forEach((s) => { s.origHidden = Boolean(s.hidden); });
      const nextFile = BOOT.songs[0]?.file || '';
      initSongPicker(nextFile);
      if (nextFile) {
        await loadSong(nextFile);
        setStatus(`已刪除「${data.removedTitle}」（可按「儲存並推上 GitHub」同步）`);
      } else {
        currentSong = null;
        measuresList.innerHTML = '';
        setStatus(`已刪除「${data.removedTitle}」，曲庫目前已空（可按「同步」或關閉）`);
      }
    }

    document.getElementById('moveUpBtn').addEventListener('click', () => reorderSong('up'));
    document.getElementById('moveDownBtn').addEventListener('click', () => reorderSong('down'));
    document.getElementById('deleteSongBtn').addEventListener('click', deleteCurrentSong);

    function buildSongSavePayload(song) {
      const noteUpdates = [];
      song.parts.forEach((p) => {
        p.measures.forEach((m) => {
          m.notes.forEach((n) => {
            if (n.dirty) {
              noteUpdates.push({
                partId: p.id,
                measureIdx: m.index,
                noteIdx: n.index,
                pitchLabel: n.pitchLabel,
                lyric: n.lyric || '',
              });
            }
          });
        });
      });
      const partNames = {};
      song.parts.forEach((p) => { partNames[p.id] = p.name; });
      return {
        file: song.file,
        title: (song.title || '').trim(),
        bpm: parseInt(song.bpm, 10) || 72,
        hidden: Boolean(song.hidden),
        partNames,
        measureChords: song.measureChords,
        noteUpdates,
      };
    }

    async function saveSong(pushToGit) {
      if (!currentSong && !pushToGit && pendingVisibility.size === 0 && songDrafts.size === 0) return;
      if (currentSong) stashCurrentSongDraft();
      const visibilityUpdates = Object.fromEntries(pendingVisibility);
      setStatus(pushToGit ? '正在儲存並推送至 GitHub...' : '儲存中...');
      if (!currentSong && pushToGit) {
        const res = await fetch('/api/save', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ onlyPush: true, pushToGit: true, visibilityUpdates }),
        });
        const data = await res.json();
        if (res.ok) {
          pendingVisibility.clear();
          BOOT.songs.forEach((s) => { s.origHidden = Boolean(s.hidden); });
          initSongPicker('');
        }
        setStatus(data.message || data.error || '完成', !res.ok);
        return;
      }

      const songUpdates = [];
      songDrafts.forEach((draft) => {
        songUpdates.push(buildSongSavePayload(draft));
      });
      if (!songDrafts.has(currentSong.file)) {
        songUpdates.push(buildSongSavePayload(currentSong));
      }

      const res = await fetch('/api/save', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          file: currentSong.file,
          title: titleInput.value.trim(),
          bpm: parseInt(bpmInput.value, 10) || currentSong.bpm,
          hidden: Boolean(currentSong.hidden),
          visibilityUpdates,
          songUpdates,
          pushToGit,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        setStatus(data.error || '儲存失敗', true);
        return;
      }
      songDrafts.forEach((draft) => {
        draft.metaDirty = false;
        draft.parts.forEach((p) => mClearDirty(p));
      });
      const bootItem = BOOT.songs.find((s) => s.file === currentSong.file);
      if (bootItem && titleInput.value.trim()) {
        bootItem.title = titleInput.value.trim();
      }
      Object.entries(visibilityUpdates).forEach(([fileRef, isHidden]) => {
        const item = BOOT.songs.find((s) => s.file === fileRef);
        if (item) {
          item.hidden = Boolean(isHidden);
          item.origHidden = Boolean(isHidden);
        }
      });
      if (bootItem) bootItem.origHidden = Boolean(currentSong.hidden);
      currentSong.origHidden = Boolean(currentSong.hidden);
      currentSong.metaDirty = false;
      currentSong.parts.forEach((p) => mClearDirty(p));
      pendingVisibility.clear();
      songDrafts.clear();
      initSongPicker(currentSong.file);
      setStatus(data.message || '已儲存');
    }

    function mClearDirty(p) {
      p.measures.forEach((m) => m.notes.forEach((n) => { n.dirty = false; }));
    }

    document.getElementById('saveLocalBtn').addEventListener('click', () => saveSong(false));
    document.getElementById('savePushBtn').addEventListener('click', () => saveSong(true));
    document.getElementById('closeBtn').addEventListener('click', async () => {
      stopAudition();
      await fetch('/api/close', { method: 'POST' }).catch(() => {});
      document.body.innerHTML = '<div style="text-align:center;padding:60px;color:#34d399;font-family:sans-serif;"><h2>已關閉本機調校視窗</h2><p style="color:#98a2b8;">可以關閉此分頁並回到 Yazi。</p></div>';
    });

    initSongPicker();
    if (BOOT.initialFile) loadSong(BOOT.initialFile);
    else setStatus('曲庫目前尚無歌曲，請先匯入樂譜', true);
  </script>
</body>
</html>
"""


def _open_browser_quietly(url: str) -> bool:
    try:
        if webbrowser.open(url, new=2):
            return True
    except Exception:
        pass
    xdg = shutil.which('xdg-open')
    if xdg and (os.environ.get('DISPLAY') or os.environ.get('WAYLAND_DISPLAY')):
        try:
            subprocess.Popen(
                [xdg, url],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            return True
        except Exception:
            pass
    return False


def load_song_list(explicit_file: Path | None) -> tuple[list[dict], str]:
    songs: list[dict] = []
    if INDEX_PATH.exists():
        data = json.loads(INDEX_PATH.read_text(encoding='utf-8'))
        for item in data.get('songs', []):
            if isinstance(item, dict) and item.get('file'):
                songs.append({
                    'title': item.get('title', item['file']),
                    'file': item['file'],
                    'hidden': bool(item.get('hidden')),
                })

    initial = songs[0]['file'] if songs else ''
    if explicit_file is not None:
        try:
            rel = str(explicit_file.resolve().relative_to(ROOT_DIR))
        except ValueError:
            rel = str(explicit_file.resolve())
        if not any(s['file'] == rel for s in songs):
            songs.insert(0, {'title': explicit_file.stem, 'file': rel, 'hidden': False})
        initial = rel
    return songs, initial


def resolve_song_path(file_ref: str, allowed_explicit: Path | None) -> Path:
    cand = Path(file_ref)
    if not cand.is_absolute():
        cand = (ROOT_DIR / cand).resolve()
    else:
        cand = cand.resolve()

    lib_resolved = LIBRARY_DIR.resolve()
    if cand.parent == lib_resolved and cand.suffix.lower() in ('.musicxml', '.xml') and cand.exists():
        return cand
    if allowed_explicit is not None and cand == allowed_explicit.resolve() and cand.exists():
        return cand
    raise ValueError('只允許讀取或修改 library/ 內的樂譜或指定開啟的檔案')


def _is_generic_part_name(name: str) -> bool:
    return not name or bool(re.match(r'^(voice|vocal|melody|part\s*\d*|staff\s*\d*|聲部\s*\d*)$', name.strip().lower()))


def infer_smart_part_names(parts_meta: list[dict]) -> dict[str, str]:
    """Label generic Voice tracks as Soprano/Alto/Tenor/Bass/Piano for easier desktop tuning."""
    names = {p['id']: p['rawName'] for p in parts_meta}
    vocals = [p for p in parts_meta if p['role'] == 'vocal']
    generic_vocals = [p for p in vocals if _is_generic_part_name(p['rawName'])]

    if len(generic_vocals) >= 2 or (len(vocals) >= 2 and len({p['rawName'] for p in vocals}) < len(vocals)):
        remaining = []
        for p in vocals:
            if not _is_generic_part_name(p['rawName']) and sum(1 for x in vocals if x['rawName'] == p['rawName']) == 1:
                continue
            if p['clefSign'] == 'G' and p['clefOctave'] == -1:
                names[p['id']] = 'Tenor (男高音)'
            elif p['clefSign'] == 'F':
                names[p['id']] = 'Bass (男低音)'
            else:
                remaining.append(p)
        labels_by_count = {
            1: ['Soprano / Melody (女高音)'],
            2: ['Soprano (女高音)', 'Alto (女低音)'],
            3: ['Soprano (女高音)', 'Alto (女低音)', 'Tenor (男高音)'],
            4: ['Soprano (女高音)', 'Alto (女低音)', 'Tenor (男高音)', 'Bass (男低音)'],
        }
        labels = labels_by_count.get(len(remaining), [f'Vocal {i + 1}' for i in range(len(remaining))])
        for idx, p in enumerate(remaining):
            names[p['id']] = labels[idx]
    elif len(vocals) == 1 and _is_generic_part_name(vocals[0]['rawName']):
        names[vocals[0]['id']] = '主唱旋律 (Voice)'

    for p in parts_meta:
        if p['role'] == 'piano' and re.fullmatch(r'piano', p['rawName'].strip(), re.I):
            names[p['id']] = 'Piano (鋼琴伴奏)'
    return names


def parse_song_for_ui(xml_path: Path, file_ref: str) -> dict:
    tree = ET.parse(xml_path)
    root = tree.getroot()
    title = (root.findtext('.//work/work-title') or root.findtext('.//movement-title') or xml_path.stem).strip()
    tempo_el = root.find('.//sound[@tempo]')
    bpm = 72
    if tempo_el is not None:
        try:
            bpm = max(40, min(200, round(float(tempo_el.get('tempo')))))
        except ValueError:
            pass

    raw_part_names = {}
    for sp in root.findall('.//part-list/score-part'):
        pid = sp.get('id', '')
        raw_part_names[pid] = (sp.findtext('part-name') or pid).strip()

    key_fifths = 0
    measure_chords: dict[int, str] = {}
    parts_meta = []
    parsed_parts = []

    for p_idx, part_el in enumerate(root.findall('.//part')):
        pid = part_el.get('id') or f'P{p_idx + 1}'
        raw_name = raw_part_names.get(pid, pid)
        staves = max(1, int(float(part_el.findtext('.//attributes/staves') or '1')))
        clef_sign = (part_el.findtext('.//attributes/clef/sign') or 'G').strip()
        clef_oct = int(float(part_el.findtext('.//attributes/clef/clef-octave-change') or '0'))
        lower = raw_name.lower()
        role = 'piano' if (staves >= 2 or re.search(r'(piano|pno|keyboard|伴奏|鋼琴)', lower)) else 'vocal'
        parts_meta.append({
            'id': pid,
            'rawName': raw_name,
            'role': role,
            'clefSign': clef_sign,
            'clefOctave': clef_oct,
        })

        divisions = 4
        beats = 4
        beat_type = 4
        measures_data = []
        singing_measures = 0

        for m_idx, m_el in enumerate(part_el.findall('measure')):
            div_text = m_el.findtext('attributes/divisions')
            if div_text:
                divisions = max(1, int(float(div_text)))
            beats_text = m_el.findtext('attributes/time/beats')
            if beats_text:
                beats = max(1, int(float(beats_text)))
            bt_text = m_el.findtext('attributes/time/beat-type')
            if bt_text:
                beat_type = max(1, int(float(bt_text)))
            fifths_text = m_el.findtext('attributes/key/fifths')
            if p_idx == 0 and fifths_text is not None:
                key_fifths = int(float(fifths_text))
            if p_idx == 0:
                harms = m_el.findall('harmony')
                if harms:
                    harms_sorted = sorted(
                        harms,
                        key=lambda h: float(h.findtext('offset') or '0'),
                    )
                    labels = [lbl for lbl in (format_harmony_element(h) for h in harms_sorted) if lbl]
                    if labels:
                        measure_chords[m_idx] = ' '.join(labels)

            notes_data = []
            offset_divs = 0
            has_sung_note = False
            for n_idx, n_el in enumerate(m_el.findall('note')):
                if n_el.find('chord') is not None:
                    continue
                dur_divs = float(n_el.findtext('duration') or '0')
                dur_beats = max(0.125, dur_divs / divisions)
                offset_beats = offset_divs / divisions
                offset_divs += dur_divs

                is_rest = n_el.find('rest') is not None
                if is_rest:
                    pitch_label = 'REST'
                    midi = None
                else:
                    has_sung_note = True
                    step = (n_el.findtext('pitch/step') or 'C').strip()
                    alter = int(float(n_el.findtext('pitch/alter') or '0'))
                    octave = int(float(n_el.findtext('pitch/octave') or '4'))
                    alt_str = '#' if alter > 0 else 'b' if alter < 0 else ''
                    pitch_label = f'{step}{alt_str}{octave}'
                    midi = (octave + 1) * 12 + STEP_TO_SEMITONE.get(step, 0) + alter

                tie_types = {t.get('type') for t in n_el.findall('tie')}
                is_tie_stop = 'stop' in tie_types and 'start' not in tie_types
                lyric = (n_el.findtext('lyric/text') or '').strip()
                notes_data.append({
                    'index': n_idx,
                    'isRest': is_rest,
                    'isTieStop': is_tie_stop,
                    'pitchLabel': pitch_label,
                    'midi': midi,
                    'offsetBeats': round(offset_beats, 4),
                    'durationBeats': round(dur_beats, 4),
                    'lyric': lyric,
                })

            if has_sung_note:
                singing_measures += 1
            measures_data.append({
                'index': m_idx,
                'number': m_el.get('number') or str(m_idx + 1),
                'beats': beats,
                'beatType': beat_type,
                'measureBeats': round(beats * (4.0 / beat_type), 4),
                'notes': notes_data,
            })

        parsed_parts.append({
            'id': pid,
            'singingMeasures': singing_measures,
            'measures': measures_data,
        })

    smart_names = infer_smart_part_names(parts_meta)
    for part_obj in parsed_parts:
        part_obj['name'] = smart_names.get(part_obj['id'], part_obj['id'])

    hidden = False
    try:
        rel_file = str(xml_path.resolve().relative_to(ROOT_DIR))
    except ValueError:
        rel_file = file_ref
    if rel_file and INDEX_PATH.exists():
        idx_data = json.loads(INDEX_PATH.read_text(encoding='utf-8'))
        for entry in idx_data.get('songs', []) if isinstance(idx_data, dict) else []:
            if isinstance(entry, dict) and entry.get('file') == rel_file:
                hidden = bool(entry.get('hidden'))
                break

    return {
        'file': file_ref,
        'title': title,
        'bpm': bpm,
        'hidden': hidden,
        'keyFifths': key_fifths,
        'parts': parsed_parts,
        'measureChords': measure_chords,
    }


def apply_song_edits(xml_path: Path, payload: dict) -> tuple[str, int]:
    tree = ET.parse(xml_path)
    root = tree.getroot()

    title = str(payload.get('title') or '').strip()
    if title:
        work = root.find('work')
        if work is None:
            work = ET.Element('work')
            root.insert(0, work)
        wt = work.find('work-title')
        if wt is None:
            wt = ET.SubElement(work, 'work-title')
        wt.text = title

    bpm = max(40, min(200, int(payload.get('bpm') or 72)))
    tempo_el = root.find('.//sound[@tempo]')
    if tempo_el is not None:
        tempo_el.set('tempo', str(bpm))
    else:
        first_m = root.find('.//part/measure')
        if first_m is not None:
            first_m.insert(0, ET.Element('sound', tempo=str(bpm)))

    part_names = payload.get('partNames') or {}
    for sp in root.findall('.//part-list/score-part'):
        pid = sp.get('id', '')
        if pid in part_names and str(part_names[pid]).strip():
            pn = sp.find('part-name')
            if pn is None:
                pn = ET.SubElement(sp, 'part-name')
            pn.text = str(part_names[pid]).strip()

    parts_by_id = {p.get('id') or f'P{i + 1}': p for i, p in enumerate(root.findall('.//part'))}

    measure_chords = payload.get('measureChords') or {}
    primary_part = root.find('.//part')
    if primary_part is not None:
        p_measures = primary_part.findall('measure')
        divisions = 4
        beats = 4
        for m_idx, m_el in enumerate(p_measures):
            div_t = m_el.findtext('attributes/divisions')
            if div_t:
                divisions = max(1, int(float(div_t)))
            b_t = m_el.findtext('attributes/time/beats')
            if b_t:
                beats = max(1, int(float(b_t)))
            if str(m_idx) not in measure_chords:
                continue
            chord_str = str(measure_chords.get(str(m_idx)) or '').strip().replace('♭', 'b').replace('♯', '#')
            old_harms = sorted(list(m_el.findall('harmony')), key=lambda h: float(h.findtext('offset') or '0'))
            old_offsets = [int(float(h.findtext('offset') or '0')) for h in old_harms]
            for old_h in old_harms:
                m_el.remove(old_h)
            if chord_str:
                tokens = [t for t in chord_str.split() if t]
                matches = []
                for tok in tokens:
                    m_tok = parse_chord_match(tok)
                    if not m_tok:
                        raise ValueError(f'第 {m_el.get("number") or m_idx + 1} 小節和弦格式無效：{tok}')
                    matches.append(m_tok)
                insert_pos = 0
                for child in m_el:
                    if child.tag in ('print', 'attributes', 'sound'):
                        insert_pos += 1
                    else:
                        break
                use_old_offsets = len(matches) == len(old_offsets) and len(old_offsets) > 0
                for c_idx, m_tok in enumerate(matches):
                    if use_old_offsets:
                        off_divs = old_offsets[c_idx]
                    elif len(matches) == 1:
                        off_divs = 0
                    elif len(matches) <= beats:
                        off_divs = int(round((c_idx * (beats / len(matches))) * divisions))
                    else:
                        off_divs = int(round((c_idx * (beats / len(matches))) * divisions))
                    m_el.insert(insert_pos, build_harmony_element(m_tok, off_divs))
                    insert_pos += 1

    for upd in payload.get('noteUpdates') or []:
        part_el = parts_by_id.get(upd.get('partId'))
        if part_el is None:
            continue
        measures = part_el.findall('measure')
        m_idx = int(upd.get('measureIdx', -1))
        n_idx = int(upd.get('noteIdx', -1))
        if not (0 <= m_idx < len(measures)):
            continue
        notes = measures[m_idx].findall('note')
        if not (0 <= n_idx < len(notes)):
            continue
        n_el = notes[n_idx]

        pitch_str = str(upd.get('pitchLabel') or '').strip().replace('♭', 'b').replace('♯', '#')
        if pitch_str.upper() == 'REST':
            old_pitch = n_el.find('pitch')
            if old_pitch is not None:
                n_el.remove(old_pitch)
            if n_el.find('rest') is None:
                n_el.insert(0, ET.Element('rest'))
            for old_l in list(n_el.findall('lyric')):
                n_el.remove(old_l)
            continue

        pm = PITCH_RE.match(pitch_str[0].upper() + pitch_str[1:]) if pitch_str else None
        if not pm:
            raise ValueError(f'無法識別音高格式：{pitch_str}（請輸入如 D4、F#4 或 REST）')
        step, alt, octv = pm.groups()
        old_rest = n_el.find('rest')
        if old_rest is not None:
            n_el.remove(old_rest)
        pitch_el = n_el.find('pitch')
        if pitch_el is None:
            pitch_el = ET.Element('pitch')
            n_el.insert(0, pitch_el)
        for tag in ('step', 'alter', 'octave'):
            el = pitch_el.find(tag)
            if el is not None:
                pitch_el.remove(el)
        ET.SubElement(pitch_el, 'step').text = step
        if alt == '#':
            ET.SubElement(pitch_el, 'alter').text = '1'
        elif alt == 'b':
            ET.SubElement(pitch_el, 'alter').text = '-1'
        ET.SubElement(pitch_el, 'octave').text = octv

        lyric_txt = str(upd.get('lyric') or '').strip()
        for old_l in list(n_el.findall('lyric')):
            n_el.remove(old_l)
        if lyric_txt:
            lyr = ET.SubElement(n_el, 'lyric', number='1')
            ET.SubElement(lyr, 'syllabic').text = 'single'
            ET.SubElement(lyr, 'text').text = lyric_txt

    tree.write(xml_path, encoding='utf-8', xml_declaration=True)

    try:
        rel_file = str(xml_path.resolve().relative_to(ROOT_DIR))
    except ValueError:
        rel_file = ''
    if rel_file and INDEX_PATH.exists():
        data = json.loads(INDEX_PATH.read_text(encoding='utf-8'))
        songs = data.get('songs', []) if isinstance(data, dict) else []
        for entry in songs:
            if isinstance(entry, dict) and entry.get('file') == rel_file:
                if title:
                    entry['title'] = title
                entry['defaultBpm'] = bpm
                if 'hidden' in payload:
                    if bool(payload.get('hidden')):
                        entry['hidden'] = True
                    else:
                        entry.pop('hidden', None)
                entry['updatedAt'] = datetime.now(timezone.utc).isoformat()
        INDEX_PATH.write_text(json.dumps({'songs': songs}, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

    return title or xml_path.stem, bpm


def apply_visibility_updates(updates: dict) -> int:
    """Batch-update hidden flags in library/index.json for multiple songs."""
    if not updates or not INDEX_PATH.exists():
        return 0
    data = json.loads(INDEX_PATH.read_text(encoding='utf-8'))
    songs = data.get('songs', []) if isinstance(data, dict) else []
    changed = 0
    now_iso = datetime.now(timezone.utc).isoformat()
    for entry in songs:
        if not isinstance(entry, dict):
            continue
        file_ref = entry.get('file')
        if file_ref in updates:
            if bool(updates[file_ref]):
                entry['hidden'] = True
            else:
                entry.pop('hidden', None)
            entry['updatedAt'] = now_iso
            changed += 1
    if changed:
        INDEX_PATH.write_text(json.dumps({'songs': songs}, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return changed


def run_tuner(explicit_file: Path | None) -> int:
    songs, initial_file = load_song_list(explicit_file)
    boot_json = json.dumps({'songs': songs, 'initialFile': initial_file}, ensure_ascii=False).replace('</', '<\\/')
    html_bytes = HTML_TEMPLATE.replace('__BOOT_JSON__', boot_json).encode('utf-8')
    done_event = threading.Event()

    class TunerHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

        def _send_json(self, status: int, obj: dict) -> None:
            body = json.dumps(obj, ensure_ascii=False).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path in ('/', '/index.html'):
                self.send_response(200)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
                self.send_header('Content-Length', str(len(html_bytes)))
                self.end_headers()
                self.wfile.write(html_bytes)
                return

            if parsed.path == '/api/song':
                qs = urllib.parse.parse_qs(parsed.query)
                file_ref = (qs.get('file') or [''])[0]
                try:
                    path = resolve_song_path(file_ref, explicit_file)
                    self._send_json(200, parse_song_for_ui(path, file_ref))
                except Exception as exc:
                    self._send_json(400, {'error': str(exc)})
                return

            self.send_error(404)

        def do_POST(self) -> None:  # noqa: N802
            if self.path == '/api/close':
                self._send_json(200, {'ok': True})
                done_event.set()
                return

            if self.path == '/api/reorder':
                try:
                    length = int(self.headers.get('Content-Length', '0'))
                    payload = json.loads(self.rfile.read(length).decode('utf-8'))
                    updated = move_song_entry(
                        INDEX_PATH,
                        str(payload.get('file') or ''),
                        str(payload.get('direction') or ''),
                    )
                    songs_list = [
                        {'title': s.get('title', s['file']), 'file': s['file'], 'hidden': bool(s.get('hidden'))}
                        for s in updated if isinstance(s, dict) and s.get('file')
                    ]
                    self._send_json(200, {'ok': True, 'songs': songs_list})
                except Exception as exc:
                    self._send_json(400, {'error': str(exc)})
                return

            if self.path == '/api/delete':
                try:
                    length = int(self.headers.get('Content-Length', '0'))
                    payload = json.loads(self.rfile.read(length).decode('utf-8'))
                    updated, removed_title = delete_song_entry(
                        ROOT_DIR,
                        INDEX_PATH,
                        str(payload.get('file') or ''),
                    )
                    songs_list = [
                        {'title': s.get('title', s['file']), 'file': s['file'], 'hidden': bool(s.get('hidden'))}
                        for s in updated if isinstance(s, dict) and s.get('file')
                    ]
                    self._send_json(200, {'ok': True, 'songs': songs_list, 'removedTitle': removed_title})
                except Exception as exc:
                    self._send_json(400, {'error': str(exc)})
                return

            if self.path != '/api/save':
                self.send_error(404)
                return

            try:
                length = int(self.headers.get('Content-Length', '0'))
                payload = json.loads(self.rfile.read(length).decode('utf-8'))
                vis_updates = payload.get('visibilityUpdates')
                if not isinstance(vis_updates, dict):
                    vis_updates = {}

                if payload.get('onlyPush'):
                    apply_visibility_updates(vis_updates)
                    pushed = git_publish_library(ROOT_DIR, 'library: sync deletions/reorder/visibility')
                    msg = '已推送曲庫變更至 GitHub！' if pushed else '曲庫沒有新的變更需要推送。'
                    self._send_json(200, {'ok': True, 'message': msg})
                    return

                song_updates = payload.get('songUpdates')
                if isinstance(song_updates, list) and song_updates:
                    saved_titles = []
                    updated_files = set()
                    for item in song_updates:
                        if not isinstance(item, dict):
                            continue
                        file_ref = str(item.get('file') or '')
                        path = resolve_song_path(file_ref, explicit_file)
                        st, _ = apply_song_edits(path, item)
                        saved_titles.append(st)
                        updated_files.add(file_ref)
                    extra_vis = apply_visibility_updates({
                        k: v for k, v in vis_updates.items()
                        if k not in updated_files
                    })
                    summary = '、'.join(saved_titles[:3]) + (f' 等 {len(saved_titles)} 首' if len(saved_titles) > 3 else '')
                    if payload.get('pushToGit'):
                        git_publish_library(ROOT_DIR, f'tune: {summary}')
                        msg = f'已儲存「{summary}」並推送至 GitHub！'
                    else:
                        msg = f'已儲存「{summary}」至本機曲庫。'
                    if extra_vis:
                        msg += f'（含另外 {extra_vis} 首公開／隱藏狀態）'
                    self._send_json(200, {'ok': True, 'message': msg})
                    return

                path = resolve_song_path(str(payload.get('file') or ''), explicit_file)
                saved_title, _ = apply_song_edits(path, payload)
                extra_vis = apply_visibility_updates({
                    k: v for k, v in vis_updates.items()
                    if k != str(payload.get('file') or '')
                })

                if payload.get('pushToGit'):
                    git_publish_library(ROOT_DIR, f'tune: {saved_title}')
                    msg = f'已儲存「{saved_title}」並推送至 GitHub！'
                else:
                    msg = f'已儲存「{saved_title}」至本機曲庫。'
                if extra_vis:
                    msg += f'（含另外 {extra_vis} 首公開／隱藏狀態）'
                self._send_json(200, {'ok': True, 'message': msg})
            except Exception as exc:
                self._send_json(400, {'error': str(exc)})

    server = ThreadingHTTPServer(('127.0.0.1', 0), TunerHandler)
    port = server.server_address[1]
    url = f'http://127.0.0.1:{port}/'
    srv_thread = threading.Thread(target=server.serve_forever, daemon=True)
    srv_thread.start()

    opened = _open_browser_quietly(url)
    print(f'Singphony 樂譜微調工具已啟動：{url}')
    if not opened:
        print('（未能自動開啟瀏覽器，請手動打開上方本機網址）')
    print('在瀏覽器編輯儲存完成後點擊「完成並關閉」，或在此按 Enter 結束...')

    try:
        is_tty = sys.stdin.isatty()
        while not done_event.is_set():
            if is_tty:
                ready, _, _ = select.select([sys.stdin], [], [], 0.15)
                if ready:
                    sys.stdin.readline()
                    break
            else:
                done_event.wait(0.15)
    finally:
        server.shutdown()
        server.server_close()

    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description='Tune Singphony MusicXML scores and lyrics locally')
    ap.add_argument('files', nargs='*', help='Optional .musicxml file to edit')
    args = ap.parse_args()
    explicit = None
    for raw in args.files:
        cand = Path(raw).resolve()
        if cand.is_file() and cand.suffix.lower() in ('.musicxml', '.xml'):
            explicit = cand
            break
    return run_tuner(explicit)


if __name__ == '__main__':
    raise SystemExit(main())
