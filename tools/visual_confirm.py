#!/usr/bin/env python3
"""
Ephemeral localhost (127.0.0.1) visual confirmation UI for Singphony OMR.
Opens automatically in the user's browser for low-confidence chord regions,
validates chord input, and shuts down immediately after submission or skip.
"""

from __future__ import annotations

import json
import os
import select
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable

from musicxml_utils import ocr_similarity_key, remember_ocr_decisions, split_chord_input

HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-Hant">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Singphony 和弦視覺確認</title>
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
      --red: #f87171;
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      background: var(--bg);
      color: var(--text);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "Noto Sans TC", sans-serif;
      padding: 20px 14px 48px;
    }
    .wrap {
      max-width: 780px;
      margin: 0 auto;
      display: flex;
      flex-direction: column;
      gap: 14px;
    }
    .header {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      justify-content: space-between;
      gap: 10px;
    }
    h1 { margin: 0; font-size: 1.2rem; }
    .sub { font-size: 0.84rem; color: var(--muted); }
    .card {
      background: var(--surface);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 14px;
      display: flex;
      flex-direction: column;
      gap: 10px;
    }
    .title-row {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 10px;
    }
    .title-row label { font-size: 0.86rem; color: var(--muted); font-weight: 700; }
    input[type="text"] {
      background: var(--surface-2);
      border: 1px solid var(--border);
      border-radius: 10px;
      color: var(--text);
      padding: 8px 12px;
      font-size: 0.94rem;
      font-weight: 700;
    }
    .title-row input[type="text"] { flex: 1; min-width: 200px; }
    .item-head {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8px;
    }
    .badge {
      font-size: 0.78rem;
      font-weight: 700;
      padding: 3px 10px;
      border-radius: 999px;
      background: rgba(96, 165, 250, 0.16);
      color: var(--blue);
    }
    .ocr-pill {
      font-size: 0.76rem;
      color: var(--muted);
    }
    .crop-box {
      background: #fff;
      border-radius: 10px;
      padding: 8px;
      text-align: center;
      overflow-x: auto;
    }
    .crop-box img {
      max-width: 100%;
      max-height: 170px;
      image-rendering: auto;
      vertical-align: middle;
    }
    .cands {
      display: flex;
      flex-wrap: wrap;
      gap: 7px;
      align-items: center;
    }
    .cand-btn {
      border: 1px solid var(--border);
      background: var(--surface-2);
      color: var(--text);
      border-radius: 999px;
      padding: 6px 13px;
      font-size: 0.86rem;
      font-weight: 700;
      cursor: pointer;
    }
    .cand-btn.active {
      background: linear-gradient(135deg, #3b82f6, #8b5cf6);
      border-color: transparent;
      color: #fff;
    }
    .input-row {
      display: flex;
      flex-wrap: wrap;
      align-items: center;
      gap: 8px;
    }
    .input-row input[type="text"] {
      width: 220px;
    }
    .btn {
      border: 1px solid var(--border);
      background: var(--surface-2);
      color: var(--text);
      border-radius: 12px;
      padding: 10px 16px;
      font-size: 0.92rem;
      font-weight: 700;
      cursor: pointer;
    }
    .btn:disabled {
      opacity: 0.55;
      cursor: wait;
    }
    .btn-primary {
      background: linear-gradient(135deg, #3b82f6, #8b5cf6);
      border-color: transparent;
      color: #fff;
    }
    .btn-green {
      background: linear-gradient(135deg, #059669, #10b981);
      border-color: transparent;
      color: #ecfdf5;
    }
    .btn-ghost {
      background: transparent;
      color: var(--muted);
    }
    .seg-group {
      display: inline-flex;
      gap: 6px;
      flex-wrap: wrap;
    }
    .seg-btn {
      border: 1px solid var(--border);
      background: var(--surface-2);
      color: var(--muted);
      border-radius: 999px;
      padding: 6px 13px;
      font-size: 0.84rem;
      font-weight: 700;
      cursor: pointer;
    }
    .seg-btn.active {
      background: rgba(96, 165, 250, 0.2);
      border-color: rgba(96, 165, 250, 0.6);
      color: #dbeafe;
    }
    .seg-btn.active.is-hidden-opt {
      background: rgba(167, 139, 250, 0.22);
      border-color: rgba(167, 139, 250, 0.65);
      color: #ede9fe;
    }
    .dup-row {
      display: flex;
      align-items: center;
      gap: 8px;
      font-size: 0.85rem;
      color: #fde68a;
      background: rgba(251, 191, 36, 0.1);
      border: 1px solid rgba(251, 191, 36, 0.35);
      border-radius: 10px;
      padding: 8px 12px;
    }
    .dup-row input[type="checkbox"] {
      width: 16px;
      height: 16px;
      accent-color: #fbbf24;
    }
    .summary-ok {
      font-size: 0.9rem;
      color: var(--green);
      font-weight: 700;
    }
    .actions {
      display: flex;
      flex-wrap: wrap;
      justify-content: flex-end;
      gap: 10px;
      position: sticky;
      bottom: 12px;
      background: rgba(13, 15, 23, 0.92);
      backdrop-filter: blur(8px);
      border: 1px solid var(--border);
      border-radius: 14px;
      padding: 12px 14px;
    }
    .error-msg {
      color: var(--red);
      font-size: 0.86rem;
      font-weight: 700;
      display: none;
    }
    .done-box {
      text-align: center;
      padding: 36px 20px;
    }
    .done-box h2 { color: var(--green); margin-top: 0; }
  </style>
</head>
<body>
  <div id="app" class="wrap"></div>
  <script>
    const PAYLOAD = __PAYLOAD_JSON__;
    const app = document.getElementById('app');
    const decisions = {};

    function render() {
      app.innerHTML = '';
      const isGui = Boolean(PAYLOAD.guiMode);

      const head = document.createElement('div');
      head.className = 'header';
      const subText = isGui
        ? `${PAYLOAD.statsText || ''}${PAYLOAD.clarifications.length ? ` · 發現 ${PAYLOAD.clarifications.length} 處待確認和弦` : ' · 全部自動辨識完成'}`
        : `共 ${PAYLOAD.clarifications.length} 處低信心和弦；點擊候選或直接輸入（留空表示略過）`;
      head.innerHTML = `
        <div>
          <h1>${isGui ? 'Singphony 樂譜匯入確認' : 'Singphony 樂譜和弦確認'}</h1>
          <div class="sub"></div>
        </div>
      `;
      head.querySelector('.sub').textContent = subText;
      app.appendChild(head);

      const titleCard = document.createElement('div');
      titleCard.className = 'card';
      titleCard.innerHTML = `
        <div class="title-row">
          <label for="songTitleInput">歌曲名稱</label>
          <input id="songTitleInput" type="text" />
        </div>
      `;
      const titleInput = titleCard.querySelector('#songTitleInput');
      titleInput.value = PAYLOAD.defaultTitle || '';

      let chosenHidden = Boolean(PAYLOAD.defaultHidden);
      let replaceExisting = Boolean(PAYLOAD.defaultReplace);
      const existingSet = new Set(PAYLOAD.existingTitles || []);

      if (isGui) {
        const visRow = document.createElement('div');
        visRow.className = 'title-row';
        visRow.innerHTML = `<label>曲庫分類</label><div class="seg-group"></div>`;
        const segGroup = visRow.querySelector('.seg-group');
        const pubBtn = document.createElement('button');
        pubBtn.type = 'button';
        pubBtn.className = 'seg-btn';
        pubBtn.textContent = '🌐 公開歌單';
        const hidBtn = document.createElement('button');
        hidBtn.type = 'button';
        hidBtn.className = 'seg-btn is-hidden-opt';
        hidBtn.textContent = '🔒 隱藏歌單';
        const syncVis = () => {
          pubBtn.classList.toggle('active', !chosenHidden);
          hidBtn.classList.toggle('active', chosenHidden);
        };
        pubBtn.addEventListener('click', () => { chosenHidden = false; syncVis(); });
        hidBtn.addEventListener('click', () => { chosenHidden = true; syncVis(); });
        syncVis();
        segGroup.append(pubBtn, hidBtn);
        titleCard.appendChild(visRow);

        const dupWrap = document.createElement('label');
        dupWrap.className = 'dup-row';
        dupWrap.style.display = 'none';
        dupWrap.innerHTML = `<input type="checkbox" id="replaceDupChk" /><span></span>`;
        const dupChk = dupWrap.querySelector('#replaceDupChk');
        const dupTxt = dupWrap.querySelector('span');
        const syncDup = () => {
          const curTitle = titleInput.value.trim();
          const hasDup = Boolean(curTitle && existingSet.has(curTitle));
          dupWrap.style.display = hasDup ? 'flex' : 'none';
          if (hasDup) {
            dupTxt.textContent = `曲庫已有同名歌曲「${curTitle}」，勾選此項直接覆蓋取代舊檔`;
          }
        };
        dupChk.checked = true;
        replaceExisting = true;
        dupChk.addEventListener('change', () => { replaceExisting = dupChk.checked; });
        titleInput.addEventListener('input', syncDup);
        syncDup();
        titleCard.appendChild(dupWrap);
      }

      app.appendChild(titleCard);

      if (isGui && PAYLOAD.clarifications.length === 0) {
        const okCard = document.createElement('div');
        okCard.className = 'card';
        okCard.innerHTML = `<div class="summary-ok">✅ 未偵測到模糊和弦，可直接選擇儲存、微調或推送至 GitHub。</div>`;
        app.appendChild(okCard);
      }

      const simCounts = {};
      const simControllers = {};
      PAYLOAD.clarifications.forEach((item) => {
        const sk = item.similarityKey || '';
        if (sk) simCounts[sk] = (simCounts[sk] || 0) + 1;
      });
      let rememberRules = true;

      PAYLOAD.clarifications.forEach((item, idx) => {
        const card = document.createElement('div');
        card.className = 'card';

        const itemHead = document.createElement('div');
        itemHead.className = 'item-head';
        const badge = document.createElement('span');
        badge.className = 'badge';
        badge.textContent = `第 ${item.measureNumber} 小節`;
        const ocrPill = document.createElement('span');
        ocrPill.className = 'ocr-pill';
        ocrPill.textContent = `OCR：${item.ocrText ? item.ocrText : '空白 / 未偵測'}`;
        itemHead.appendChild(badge);
        itemHead.appendChild(ocrPill);
        const simKey = item.similarityKey || '';
        const simTotal = simKey ? (simCounts[simKey] || 1) : 1;
        if (simTotal > 1) {
          const simPill = document.createElement('span');
          simPill.className = 'ocr-pill';
          simPill.textContent = `相似項 ×${simTotal}`;
          itemHead.appendChild(simPill);
        }
        card.appendChild(itemHead);

        if (item.imageDataUrl) {
          const crop = document.createElement('div');
          crop.className = 'crop-box';
          const img = document.createElement('img');
          img.src = item.imageDataUrl;
          img.alt = `第 ${item.measureNumber} 小節截圖`;
          crop.appendChild(img);
          card.appendChild(crop);
        }

        const inputRow = document.createElement('div');
        inputRow.className = 'input-row';
        const input = document.createElement('input');
        input.type = 'text';
        input.placeholder = '例如 Bb，或多個如 Bb Eb';
        input.value = decisions[item.id] || '';
        input.addEventListener('input', () => {
          decisions[item.id] = input.value.trim();
          syncButtons();
        });

        const multiHint = document.createElement('span');
        multiHint.className = 'ocr-pill';
        multiHint.textContent = '支援多和弦（空格分隔，Shift+點選附加）';

        const clearBtn = document.createElement('button');
        clearBtn.type = 'button';
        clearBtn.className = 'btn btn-ghost';
        clearBtn.textContent = '略過此格';
        clearBtn.addEventListener('click', () => {
          decisions[item.id] = '';
          input.value = '';
          syncButtons();
        });

        const cands = document.createElement('div');
        cands.className = 'cands';
        const btns = [];
        (item.candidates || []).forEach((cand) => {
          const b = document.createElement('button');
          b.type = 'button';
          b.className = 'cand-btn';
          b.textContent = cand;
          b.addEventListener('click', (ev) => {
            const curToks = (decisions[item.id] || '').trim().split(/[\\s,;|]+/).filter(Boolean);
            if (ev.shiftKey && curToks.length > 0) {
              const nextVal = curToks.concat([cand]).join(' ');
              decisions[item.id] = nextVal;
              input.value = nextVal;
            } else {
              decisions[item.id] = cand;
              input.value = cand;
            }
            syncButtons();
          });
          btns.push(b);
          cands.appendChild(b);
        });

        function syncButtons() {
          const curSet = new Set(
            (decisions[item.id] || '').trim().split(/[\\s,;|]+/).filter(Boolean)
          );
          btns.forEach((b) => b.classList.toggle('active', curSet.has(b.textContent)));
        }

        if (simKey) {
          if (!simControllers[simKey]) simControllers[simKey] = [];
          simControllers[simKey].push({
            id: item.id,
            setVal: (v) => {
              decisions[item.id] = v;
              input.value = v;
              syncButtons();
            },
          });
        }

        if (btns.length > 0) card.appendChild(cands);
        inputRow.appendChild(input);
        if (simTotal > 1) {
          const applySimBtn = document.createElement('button');
          applySimBtn.type = 'button';
          applySimBtn.className = 'btn btn-ghost';
          applySimBtn.textContent = `套用到全部相似項 (${simTotal})`;
          applySimBtn.addEventListener('click', () => {
            const val = (decisions[item.id] || input.value || '').trim();
            (simControllers[simKey] || []).forEach((ctrl) => ctrl.setVal(val));
          });
          inputRow.appendChild(applySimBtn);
        }
        inputRow.appendChild(clearBtn);
        inputRow.appendChild(multiHint);
        card.appendChild(inputRow);
        app.appendChild(card);
      });

      if (PAYLOAD.clarifications.some((item) => Boolean(item.similarityKey))) {
        const ruleCard = document.createElement('div');
        ruleCard.className = 'card';
        const ruleLabel = document.createElement('label');
        ruleLabel.style.display = 'flex';
        ruleLabel.style.alignItems = 'center';
        ruleLabel.style.gap = '8px';
        ruleLabel.style.cursor = 'pointer';
        ruleLabel.style.fontSize = '0.9rem';
        const ruleChk = document.createElement('input');
        ruleChk.type = 'checkbox';
        ruleChk.checked = true;
        ruleChk.addEventListener('change', () => { rememberRules = ruleChk.checked; });
        const ruleText = document.createElement('span');
        ruleText.textContent = '記住本次 OCR 修正規則，下次匯入相似項目時自動套用';
        ruleLabel.append(ruleChk, ruleText);
        ruleCard.appendChild(ruleLabel);
        app.appendChild(ruleCard);
      }

      const errEl = document.createElement('div');
      errEl.className = 'error-msg';
      app.appendChild(errEl);

      const actions = document.createElement('div');
      actions.className = 'actions';
      const actionBtns = [];

      if (isGui) {
        const cancelBtn = document.createElement('button');
        cancelBtn.type = 'button';
        cancelBtn.className = 'btn btn-ghost';
        cancelBtn.textContent = '✕ 取消';
        cancelBtn.addEventListener('click', () => submitPayload({}, true, 'cancel'));

        const saveBtn = document.createElement('button');
        saveBtn.type = 'button';
        saveBtn.className = 'btn';
        saveBtn.textContent = '💾 僅儲存本機';
        saveBtn.addEventListener('click', () => submitPayload(decisions, false, 'save'));

        const tuneBtn = document.createElement('button');
        tuneBtn.type = 'button';
        tuneBtn.className = 'btn btn-green';
        tuneBtn.textContent = '🎹 儲存並微調音高/歌詞';
        tuneBtn.addEventListener('click', () => submitPayload(decisions, false, 'tune'));

        const pushBtn = document.createElement('button');
        pushBtn.type = 'button';
        pushBtn.className = 'btn btn-primary';
        pushBtn.textContent = '🚀 儲存並推上 GitHub';
        pushBtn.addEventListener('click', () => submitPayload(decisions, false, 'push'));

        actionBtns.push(cancelBtn, saveBtn, tuneBtn, pushBtn);
        actions.append(cancelBtn, saveBtn, tuneBtn, pushBtn);
      } else {
        const skipAllBtn = document.createElement('button');
        skipAllBtn.type = 'button';
        skipAllBtn.className = 'btn btn-ghost';
        skipAllBtn.textContent = '全部略過';
        skipAllBtn.addEventListener('click', () => submitPayload({}, true, 'confirm'));

        const applyBtn = document.createElement('button');
        applyBtn.type = 'button';
        applyBtn.className = 'btn btn-primary';
        applyBtn.textContent = '套用並繼續';
        applyBtn.addEventListener('click', () => submitPayload(decisions, false, 'confirm'));

        actionBtns.push(skipAllBtn, applyBtn);
        actions.append(skipAllBtn, applyBtn);
      }
      app.appendChild(actions);

      async function submitPayload(chosen, skipped, action) {
        errEl.style.display = 'none';
        actionBtns.forEach((b) => { b.disabled = true; });
        try {
          const res = await fetch('/submit', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              decisions: chosen,
              title: titleInput.value.trim(),
              skipped,
              action,
              hidden: chosenHidden,
              replace: replaceExisting,
              rememberRules,
            }),
          });
          const data = await res.json();
          if (!res.ok) {
            errEl.textContent = data.error || '提交失敗';
            errEl.style.display = 'block';
            actionBtns.forEach((b) => { b.disabled = false; });
            return;
          }
          app.innerHTML = `
            <div class="card done-box">
              <h2>${action === 'cancel' ? '已取消匯入' : '處理完成'}</h2>
              <p class="sub">${data.message || '您可以關閉此分頁。'}</p>
            </div>
          `;
        } catch (err) {
          errEl.textContent = '連線失敗，請重試。';
          errEl.style.display = 'block';
          actionBtns.forEach((b) => { b.disabled = false; });
        }
      }
    }

    render();
  </script>
</body>
</html>
"""


def _open_browser_quietly(url: str) -> bool:
    """Try opening the local confirmation URL without blocking or spamming stdout."""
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


def run_visual_confirmation(
    clarifications: list[dict],
    default_title: str,
    validate_chord: Callable[[str], bool],
    *,
    gui_mode: bool = False,
    stats_text: str = '',
    existing_titles: list[str] | None = None,
    default_hidden: bool = False,
    default_replace: bool = False,
    on_submit: Callable[[dict], str] | None = None,
) -> tuple[dict[str, str], str | None, bool]:
    """
    Launch a one-shot 127.0.0.1 HTTP page for visual chord confirmation (and full post-OMR GUI when gui_mode=True).
    Returns (decisions_by_id, title_override, fell_back_to_terminal).
    """
    done_event = threading.Event()
    result: dict = {'decisions': {}, 'title': None, 'cancelled': False}

    payload = {
        'guiMode': gui_mode,
        'statsText': stats_text,
        'existingTitles': existing_titles or [],
        'defaultHidden': default_hidden,
        'defaultReplace': default_replace,
        'defaultTitle': default_title,
        'clarifications': [
            {
                'id': item['id'],
                'measureNumber': item.get('measureNumber', ''),
                'ocrText': item.get('ocrText', ''),
                'similarityKey': item.get('similarityKey') or ocr_similarity_key(item.get('ocrText', '')),
                'candidates': item.get('candidates') or [],
                'imageDataUrl': item.get('imageDataUrl') or '',
            }
            for item in clarifications
        ],
    }
    safe_json = json.dumps(payload, ensure_ascii=False).replace('</', '<\\/')
    html_bytes = HTML_TEMPLATE.replace('__PAYLOAD_JSON__', safe_json).encode('utf-8')

    class ConfirmHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:  # noqa: A002
            return

        def do_GET(self) -> None:  # noqa: N802
            if self.path not in ('/', '/index.html'):
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(html_bytes)))
            self.end_headers()
            self.wfile.write(html_bytes)

        def do_POST(self) -> None:  # noqa: N802
            if self.path != '/submit':
                self.send_error(404)
                return
            try:
                length = int(self.headers.get('Content-Length', '0'))
                raw = self.rfile.read(length)
                data = json.loads(raw.decode('utf-8'))
            except Exception:
                self._send_json(400, {'error': '無效的 JSON 請求'})
                return

            decisions_raw = data.get('decisions') or {}
            cleaned: dict[str, str] = {}
            if not data.get('skipped') and data.get('action') != 'cancel':
                for cid, val in decisions_raw.items():
                    tokens = split_chord_input(str(val or ''))
                    if not tokens:
                        continue
                    for tok in tokens:
                        if not validate_chord(tok):
                            self._send_json(400, {'error': f'無法識別和弦格式：{tok}'})
                            return
                    cleaned[str(cid)] = ' '.join(tokens)

            title_val = str(data.get('title') or '').strip()
            result['decisions'] = cleaned
            result['title'] = title_val or None
            if data.get('rememberRules', True) and cleaned:
                remember_ocr_decisions(clarifications, cleaned)
            message = '您可以關閉此分頁，返回終端機完成曲庫儲存與推送。'
            if on_submit is not None:
                try:
                    message = on_submit({
                        'decisions': cleaned,
                        'title': title_val or default_title,
                        'action': str(data.get('action') or 'save'),
                        'hidden': bool(data.get('hidden')),
                        'replace': bool(data.get('replace')),
                    })
                except Exception as exc:
                    self._send_json(500, {'error': str(exc)})
                    return
            self._send_json(200, {'ok': True, 'message': message})
            done_event.set()

        def _send_json(self, status: int, obj: dict) -> None:
            body = json.dumps(obj, ensure_ascii=False).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    server = ThreadingHTTPServer(('127.0.0.1', 0), ConfirmHandler)
    port = server.server_address[1]
    url = f'http://127.0.0.1:{port}/'
    srv_thread = threading.Thread(target=server.serve_forever, daemon=True)
    srv_thread.start()

    opened = _open_browser_quietly(url)
    print(f'\n發現 {len(clarifications)} 處低信心和弦，已啟動一次性本機視覺確認頁：')
    print(f'  {url}')
    if not opened:
        print('（未能自動開啟瀏覽器，請手動打開上方本機網址）')
    print('請在瀏覽器看圖選擇和弦並送出；或按 Enter 直接略過並繼續...')

    fell_back = False
    try:
        is_tty = sys.stdin.isatty()
        while not done_event.is_set():
            if is_tty:
                ready, _, _ = select.select([sys.stdin], [], [], 0.15)
                if ready:
                    sys.stdin.readline()
                    fell_back = True
                    break
            else:
                done_event.wait(0.15)
    finally:
        time.sleep(0.15)
        server.shutdown()
        server.server_close()

    return result['decisions'], result['title'], fell_back
