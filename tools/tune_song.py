#!/usr/bin/env python3
"""
Lightweight localhost (127.0.0.1) MusicXML score tuner & lyric aligner for Singphony.
Allows editing song title, BPM, part names, batch-aligning lyrics, and tweaking notes/chords,
then saving back to library/ and optionally pushing to GitHub.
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
)

PITCH_RE = re.compile(r'^([A-G])([#b]?)(\d)$')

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
      padding: 18px 14px 86px;
    }
    .wrap {
      max-width: 960px;
      margin: 0 auto;
      display: flex;
      flex-direction: column;
      gap: 14px;
    }
    h1 { margin: 0; font-size: 1.2rem; }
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
    textarea { width: 100%; min-height: 76px; font-weight: 500; resize: vertical; }
    .parts-grid {
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
      gap: 8px;
    }
    .btn {
      border: 1px solid var(--border);
      background: var(--surface-2);
      color: var(--text);
      border-radius: 10px;
      padding: 8px 14px;
      font-size: 0.88rem;
      font-weight: 700;
      cursor: pointer;
    }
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
    .m-head {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
    }
    .m-badge {
      font-size: 0.82rem;
      font-weight: 800;
      color: var(--blue);
    }
    .chord-inline {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      font-size: 0.78rem;
      color: var(--violet);
      font-weight: 700;
    }
    .chord-inline input { width: 92px; padding: 4px 8px; font-size: 0.84rem; }
    .notes-strip {
      display: flex;
      flex-wrap: wrap;
      gap: 6px;
    }
    .note-cell {
      background: rgba(255, 255, 255, 0.03);
      border: 1px solid var(--border);
      border-radius: 9px;
      padding: 5px;
      display: flex;
      flex-direction: column;
      gap: 4px;
      width: 72px;
      align-items: center;
    }
    .note-cell.is-tie { border-color: rgba(251, 191, 36, 0.35); }
    .note-cell input.pitch-in {
      width: 100%;
      text-align: center;
      padding: 4px;
      font-size: 0.82rem;
      color: var(--blue);
    }
    .note-cell input.lyric-in {
      width: 100%;
      text-align: center;
      padding: 4px;
      font-size: 0.86rem;
      color: var(--amber);
    }
    .note-cell .tie-tag { font-size: 0.65rem; color: var(--muted); }
    .sticky-bar {
      position: fixed;
      left: 0;
      right: 0;
      bottom: 0;
      background: rgba(13, 15, 23, 0.94);
      backdrop-filter: blur(8px);
      border-top: 1px solid var(--border);
      padding: 10px 16px;
      display: flex;
      flex-wrap: wrap;
      justify-content: center;
      align-items: center;
      gap: 10px;
      z-index: 20;
    }
    .status { font-size: 0.86rem; font-weight: 700; color: var(--green); }
    .status.err { color: var(--red); }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="row" style="justify-content: space-between;">
      <div>
        <h1>Singphony 樂譜微調與填詞工具</h1>
        <div class="sub">修改歌名、BPM、聲部名稱、批量填詞或微調單小節音高與和弦</div>
      </div>
      <div class="row">
        <select id="songSelect"></select>
        <button id="moveUpBtn" class="btn" type="button" title="上移排序">↑</button>
        <button id="moveDownBtn" class="btn" type="button" title="下移排序">↓</button>
        <button id="deleteSongBtn" class="btn btn-ghost" type="button" style="color:#f87171;">🗑 刪除此曲</button>
      </div>
    </div>

    <div class="card">
      <h2>基本資訊與聲部名稱</h2>
      <div class="row">
        <label class="field" style="flex: 1; min-width: 200px;">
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

    <div class="card">
      <h2>快速批量貼上歌詞（自動對齊音符）</h2>
      <div class="row">
        <label class="field">
          <span>目標聲部</span>
          <select id="partSelect"></select>
        </label>
        <label class="field" style="width: 110px;">
          <span>起始小節</span>
          <input id="lyricStartMeasure" type="number" min="1" value="1" />
        </label>
        <label class="row" style="font-size: 0.82rem; color: var(--muted); cursor: pointer;">
          <input id="skipTiesCheck" type="checkbox" checked />
          跳過延音線後段 (tie stop)
        </label>
        <button id="clearLyricsBtn" class="btn btn-ghost" type="button">清空此聲部歌詞</button>
      </div>
      <textarea id="lyricPasteArea" placeholder="在此貼上歌詞文字（會自動略過空白與標點，按字填入所選聲部的有效音符）"></textarea>
      <div class="row" style="justify-content: space-between;">
        <span id="lyricStats" class="sub"></span>
        <button id="applyLyricsBtn" class="btn btn-primary" type="button">填入下方音符</button>
      </div>
    </div>

    <div class="card">
      <div class="row" style="justify-content: space-between;">
        <h2>逐小節音符 / 歌詞 / 和弦微調</h2>
        <div class="row">
          <label class="row" style="font-size: 0.8rem; color: var(--muted);">
            顯示區間
            <select id="pageSelect"></select>
          </label>
        </div>
      </div>
      <div id="measuresList" class="measures-list"></div>
    </div>
  </div>

  <div class="sticky-bar">
    <span id="statusMsg" class="status"></span>
    <button id="saveLocalBtn" class="btn btn-primary" type="button">💾 儲存至本機</button>
    <button id="savePushBtn" class="btn btn-green" type="button">🚀 儲存並推上 GitHub</button>
    <button id="closeBtn" class="btn btn-ghost" type="button">完成並關閉</button>
  </div>

  <script>
    const BOOT = __BOOT_JSON__;
    let currentSong = null;
    let activePartId = null;
    let pageOffset = 0;
    const PAGE_SIZE = 16;

    const songSelect = document.getElementById('songSelect');
    const titleInput = document.getElementById('titleInput');
    const bpmInput = document.getElementById('bpmInput');
    const partsGrid = document.getElementById('partsGrid');
    const partSelect = document.getElementById('partSelect');
    const lyricStartMeasure = document.getElementById('lyricStartMeasure');
    const skipTiesCheck = document.getElementById('skipTiesCheck');
    const lyricPasteArea = document.getElementById('lyricPasteArea');
    const lyricStats = document.getElementById('lyricStats');
    const pageSelect = document.getElementById('pageSelect');
    const measuresList = document.getElementById('measuresList');
    const statusMsg = document.getElementById('statusMsg');

    function setStatus(msg, isErr = false) {
      statusMsg.textContent = msg;
      statusMsg.className = isErr ? 'status err' : 'status';
    }

    function initSongPicker(selectedFile = BOOT.initialFile) {
      songSelect.innerHTML = '';
      BOOT.songs.forEach((s) => {
        const opt = document.createElement('option');
        opt.value = s.file;
        opt.textContent = `${s.title} (${s.file})`;
        if (s.file === selectedFile) opt.selected = true;
        songSelect.appendChild(opt);
      });
    }
    songSelect.addEventListener('change', () => loadSong(songSelect.value));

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
      BOOT.songs = data.songs;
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

    async function loadSong(file) {
      setStatus('讀取中...');
      const res = await fetch('/api/song?file=' + encodeURIComponent(file));
      const data = await res.json();
      if (!res.ok) {
        setStatus(data.error || '讀取失敗', true);
        return;
      }
      currentSong = data;
      activePartId = currentSong.parts[0]?.id || null;
      pageOffset = 0;
      renderAll();
      setStatus('已載入：' + currentSong.title);
    }

    function renderAll() {
      titleInput.value = currentSong.title;
      bpmInput.value = String(currentSong.bpm);

      partsGrid.innerHTML = '';
      partSelect.innerHTML = '';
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
          const opt = partSelect.querySelector(`option[value="${p.id}"]`);
          if (opt) opt.textContent = p.name || p.id;
        });
        lbl.append(span, inp);
        partsGrid.appendChild(lbl);

        const opt = document.createElement('option');
        opt.value = p.id;
        opt.textContent = p.name || p.id;
        if (p.id === activePartId) opt.selected = true;
        partSelect.appendChild(opt);
      });

      const part = getActivePart();
      const totalM = part ? part.measures.length : 0;
      lyricStartMeasure.max = String(Math.max(1, totalM));

      pageSelect.innerHTML = '';
      for (let start = 0; start < totalM; start += PAGE_SIZE) {
        const end = Math.min(totalM, start + PAGE_SIZE);
        const opt = document.createElement('option');
        opt.value = String(start);
        opt.textContent = `M${start + 1} – M${end}`;
        if (start === pageOffset) opt.selected = true;
        pageSelect.appendChild(opt);
      }

      renderMeasures();
      updateLyricStats();
    }

    function getActivePart() {
      return currentSong?.parts.find((p) => p.id === activePartId) || currentSong?.parts[0];
    }

    function renderMeasures() {
      measuresList.innerHTML = '';
      const part = getActivePart();
      if (!part) return;
      const slice = part.measures.slice(pageOffset, pageOffset + PAGE_SIZE);

      slice.forEach((m) => {
        const card = document.createElement('div');
        card.className = 'm-card';

        const head = document.createElement('div');
        head.className = 'm-head';
        const badge = document.createElement('span');
        badge.className = 'm-badge';
        badge.textContent = `第 ${m.number} 小節`;

        const chordWrap = document.createElement('label');
        chordWrap.className = 'chord-inline';
        chordWrap.textContent = '和弦 ';
        const chordIn = document.createElement('input');
        chordIn.type = 'text';
        chordIn.placeholder = '例如 G';
        chordIn.value = currentSong.measureChords[m.index] || '';
        chordIn.addEventListener('input', () => {
          currentSong.measureChords[m.index] = chordIn.value.trim();
        });
        chordWrap.appendChild(chordIn);
        head.append(badge, chordWrap);
        card.appendChild(head);

        const strip = document.createElement('div');
        strip.className = 'notes-strip';
        m.notes.forEach((n) => {
          const cell = document.createElement('div');
          cell.className = 'note-cell' + (n.isTieStop ? ' is-tie' : '');

          const pIn = document.createElement('input');
          pIn.type = 'text';
          pIn.className = 'pitch-in';
          pIn.value = n.pitchLabel;
          pIn.title = '輸入音名如 D4 / F#4，或 REST';
          pIn.addEventListener('change', () => {
            n.pitchLabel = pIn.value.trim().toUpperCase();
            if (n.pitchLabel === 'REST') n.isRest = true;
            else n.isRest = false;
            n.dirty = true;
          });

          const lIn = document.createElement('input');
          lIn.type = 'text';
          lIn.className = 'lyric-in';
          lIn.placeholder = n.isRest ? '休' : '詞';
          lIn.value = n.lyric || '';
          lIn.disabled = n.isRest;
          lIn.addEventListener('input', () => {
            n.lyric = lIn.value.trim();
            n.dirty = true;
          });

          cell.append(pIn, lIn);
          if (n.isTieStop) {
            const tag = document.createElement('span');
            tag.className = 'tie-tag';
            tag.textContent = '延音';
            cell.appendChild(tag);
          }
          strip.appendChild(cell);
        });
        card.appendChild(strip);
        measuresList.appendChild(card);
      });
    }

    function extractTokens(text) {
      // Split CJK single chars and Latin/numbered syllables cleanly, ignoring punctuation
      const cleaned = text.replace(/[\\s，。、；：！？「」『』（）()\\[\\].,!?;:"'—\\-]/g, '');
      const tokens = [];
      for (const ch of cleaned) {
        tokens.push(ch);
      }
      return tokens;
    }

    function updateLyricStats() {
      const part = getActivePart();
      if (!part) return;
      const startM = Math.max(1, parseInt(lyricStartMeasure.value, 10) || 1) - 1;
      const skipTies = skipTiesCheck.checked;
      let slots = 0;
      for (let i = startM; i < part.measures.length; i++) {
        for (const n of part.measures[i].notes) {
          if (!n.isRest && (!skipTies || !n.isTieStop)) slots++;
        }
      }
      const tokens = extractTokens(lyricPasteArea.value);
      lyricStats.textContent = `貼上字數：${tokens.length} 字 · 自 M${startM + 1} 起可用音符格：${slots} 格`;
    }

    partSelect.addEventListener('change', () => {
      activePartId = partSelect.value;
      pageOffset = 0;
      renderAll();
    });
    pageSelect.addEventListener('change', () => {
      pageOffset = parseInt(pageSelect.value, 10) || 0;
      renderMeasures();
    });
    lyricPasteArea.addEventListener('input', updateLyricStats);
    lyricStartMeasure.addEventListener('input', updateLyricStats);
    skipTiesCheck.addEventListener('change', updateLyricStats);

    document.getElementById('applyLyricsBtn').addEventListener('click', () => {
      const part = getActivePart();
      if (!part) return;
      const tokens = extractTokens(lyricPasteArea.value);
      const startM = Math.max(1, parseInt(lyricStartMeasure.value, 10) || 1) - 1;
      const skipTies = skipTiesCheck.checked;
      let cursor = 0;
      for (let i = startM; i < part.measures.length && cursor < tokens.length; i++) {
        for (const n of part.measures[i].notes) {
          if (cursor >= tokens.length) break;
          if (!n.isRest && (!skipTies || !n.isTieStop)) {
            n.lyric = tokens[cursor++];
            n.dirty = true;
          }
        }
      }
      renderMeasures();
      setStatus(`已填入 ${cursor} 個字至 ${part.name || part.id}（請確認對齊後儲存）`);
    });

    document.getElementById('clearLyricsBtn').addEventListener('click', () => {
      const part = getActivePart();
      if (!part) return;
      part.measures.forEach((m) => m.notes.forEach((n) => {
        if (n.lyric) {
          n.lyric = '';
          n.dirty = true;
        }
      }));
      renderMeasures();
      setStatus(`已清空 ${part.name || part.id} 的歌詞`);
    });

    async function saveSong(pushToGit) {
      if (!currentSong && !pushToGit) return;
      setStatus(pushToGit ? '正在儲存並推送至 GitHub...' : '儲存中...');
      if (!currentSong && pushToGit) {
        const res = await fetch('/api/save', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ onlyPush: true, pushToGit: true }),
        });
        const data = await res.json();
        setStatus(data.message || data.error || '完成', !res.ok);
        return;
      }
      const noteUpdates = [];
      currentSong.parts.forEach((p) => {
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
      currentSong.parts.forEach((p) => { partNames[p.id] = p.name; });

      const res = await fetch('/api/save', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          file: currentSong.file,
          title: titleInput.value.trim(),
          bpm: parseInt(bpmInput.value, 10) || currentSong.bpm,
          partNames,
          measureChords: currentSong.measureChords,
          noteUpdates,
          pushToGit,
        }),
      });
      const data = await res.json();
      if (!res.ok) {
        setStatus(data.error || '儲存失敗', true);
        return;
      }
      currentSong.parts.forEach((p) => p.measures.forEach((m) => m.notes.forEach((n) => { n.dirty = false; })));
      setStatus(data.message || '已儲存');
    }

    document.getElementById('saveLocalBtn').addEventListener('click', () => saveSong(false));
    document.getElementById('savePushBtn').addEventListener('click', () => saveSong(true));
    document.getElementById('closeBtn').addEventListener('click', async () => {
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
                songs.append({'title': item.get('title', item['file']), 'file': item['file']})

    initial = songs[0]['file'] if songs else ''
    if explicit_file is not None:
        try:
            rel = str(explicit_file.resolve().relative_to(ROOT_DIR))
        except ValueError:
            rel = str(explicit_file.resolve())
        if not any(s['file'] == rel for s in songs):
            songs.insert(0, {'title': explicit_file.stem, 'file': rel})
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

    part_names = {}
    for sp in root.findall('.//part-list/score-part'):
        pid = sp.get('id', '')
        part_names[pid] = (sp.findtext('part-name') or pid).strip()

    measure_chords: dict[int, str] = {}
    parts_data = []
    for p_idx, part_el in enumerate(root.findall('.//part')):
        pid = part_el.get('id') or f'P{p_idx + 1}'
        measures_data = []
        for m_idx, m_el in enumerate(part_el.findall('measure')):
            if p_idx == 0:
                harm = m_el.find('harmony')
                if harm is not None:
                    measure_chords[m_idx] = format_harmony_element(harm)

            notes_data = []
            for n_idx, n_el in enumerate(m_el.findall('note')):
                if n_el.find('chord') is not None:
                    continue
                is_rest = n_el.find('rest') is not None
                if is_rest:
                    pitch_label = 'REST'
                else:
                    step = (n_el.findtext('pitch/step') or 'C').strip()
                    alter = int(float(n_el.findtext('pitch/alter') or '0'))
                    octave = (n_el.findtext('pitch/octave') or '4').strip()
                    alt_str = '#' if alter > 0 else 'b' if alter < 0 else ''
                    pitch_label = f'{step}{alt_str}{octave}'

                tie_types = {t.get('type') for t in n_el.findall('tie')}
                is_tie_stop = 'stop' in tie_types and 'start' not in tie_types
                lyric = (n_el.findtext('lyric/text') or '').strip()
                notes_data.append({
                    'index': n_idx,
                    'isRest': is_rest,
                    'isTieStop': is_tie_stop,
                    'pitchLabel': pitch_label,
                    'lyric': lyric,
                })

            measures_data.append({
                'index': m_idx,
                'number': m_el.get('number') or str(m_idx + 1),
                'notes': notes_data,
            })

        parts_data.append({
            'id': pid,
            'name': part_names.get(pid, pid),
            'measures': measures_data,
        })

    return {
        'file': file_ref,
        'title': title,
        'bpm': bpm,
        'parts': parts_data,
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

    # Update measure chords on primary part
    measure_chords = payload.get('measureChords') or {}
    primary_part = root.find('.//part')
    if primary_part is not None:
        p_measures = primary_part.findall('measure')
        for m_idx_str, chord_raw in measure_chords.items():
            m_idx = int(m_idx_str)
            if not (0 <= m_idx < len(p_measures)):
                continue
            m_el = p_measures[m_idx]
            chord_str = str(chord_raw or '').strip().replace('♭', 'b').replace('♯', '#')
            for old_h in list(m_el.findall('harmony')):
                m_el.remove(old_h)
            if chord_str:
                match = CHORD_RE.match(chord_str)
                if not match:
                    raise ValueError(f'第 {m_el.get("number") or m_idx + 1} 小節和弦格式無效：{chord_str}')
                insert_pos = 0
                for child in m_el:
                    if child.tag in ('print', 'attributes', 'sound'):
                        insert_pos += 1
                    else:
                        break
                m_el.insert(insert_pos, build_harmony_element(match, 0))

    # Apply note & lyric updates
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

        pitch_str = str(upd.get('pitchLabel') or '').strip().upper().replace('♭', 'B')
        if pitch_str == 'REST':
            old_pitch = n_el.find('pitch')
            if old_pitch is not None:
                n_el.remove(old_pitch)
            if n_el.find('rest') is None:
                n_el.insert(0, ET.Element('rest'))
            for old_l in list(n_el.findall('lyric')):
                n_el.remove(old_l)
            continue

        pm = PITCH_RE.match(pitch_str)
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

    # Sync index.json metadata if this file lives inside library/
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
                entry['updatedAt'] = datetime.now(timezone.utc).isoformat()
        INDEX_PATH.write_text(json.dumps({'songs': songs}, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

    return title or xml_path.stem, bpm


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
                    songs_list = [{'title': s.get('title', s['file']), 'file': s['file']} for s in updated if isinstance(s, dict) and s.get('file')]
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
                    songs_list = [{'title': s.get('title', s['file']), 'file': s['file']} for s in updated if isinstance(s, dict) and s.get('file')]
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
                if payload.get('onlyPush'):
                    pushed = git_publish_library(ROOT_DIR, 'library: sync deletions/reorder')
                    msg = '已推送曲庫變更至 GitHub！' if pushed else '曲庫沒有新的變更需要推送。'
                    self._send_json(200, {'ok': True, 'message': msg})
                    return

                path = resolve_song_path(str(payload.get('file') or ''), explicit_file)
                saved_title, _ = apply_song_edits(path, payload)

                if payload.get('pushToGit'):
                    git_publish_library(ROOT_DIR, f'tune: {saved_title}')
                    msg = f'已儲存「{saved_title}」並推送至 GitHub！'
                else:
                    msg = f'已儲存「{saved_title}」至本機曲庫。'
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
    ap.add_argument('file', nargs='?', help='Optional .musicxml file to edit')
    args = ap.parse_args()
    explicit = None
    if args.file:
        cand = Path(args.file).resolve()
        if cand.is_file() and cand.suffix.lower() in ('.musicxml', '.xml'):
            explicit = cand
    return run_tuner(explicit)


if __name__ == '__main__':
    raise SystemExit(main())
