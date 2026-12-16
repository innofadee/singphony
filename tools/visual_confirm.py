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
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable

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
      width: 140px;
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
    .btn-primary {
      background: linear-gradient(135deg, #3b82f6, #8b5cf6);
      border-color: transparent;
      color: #fff;
    }
    .btn-ghost {
      background: transparent;
      color: var(--muted);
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

      const head = document.createElement('div');
      head.className = 'header';
      head.innerHTML = `
        <div>
          <h1>Singphony 樂譜和弦確認</h1>
          <div class="sub">共 ${PAYLOAD.clarifications.length} 處低信心和弦；點擊候選或直接輸入（留空表示略過）</div>
        </div>
      `;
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
      app.appendChild(titleCard);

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
        input.placeholder = '例如 Bb、F#m7';
        input.value = decisions[item.id] || '';
        input.addEventListener('input', () => {
          decisions[item.id] = input.value.trim();
          syncButtons();
        });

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
          b.addEventListener('click', () => {
            decisions[item.id] = cand;
            input.value = cand;
            syncButtons();
          });
          btns.push(b);
          cands.appendChild(b);
        });

        function syncButtons() {
          const cur = (decisions[item.id] || '').trim();
          btns.forEach((b) => b.classList.toggle('active', b.textContent === cur));
        }

        if (btns.length > 0) card.appendChild(cands);
        inputRow.appendChild(input);
        inputRow.appendChild(clearBtn);
        card.appendChild(inputRow);
        app.appendChild(card);
      });

      const errEl = document.createElement('div');
      errEl.className = 'error-msg';
      app.appendChild(errEl);

      const actions = document.createElement('div');
      actions.className = 'actions';
      const skipAllBtn = document.createElement('button');
      skipAllBtn.type = 'button';
      skipAllBtn.className = 'btn btn-ghost';
      skipAllBtn.textContent = '全部略過';
      skipAllBtn.addEventListener('click', () => submitPayload({}, true));

      const applyBtn = document.createElement('button');
      applyBtn.type = 'button';
      applyBtn.className = 'btn btn-primary';
      applyBtn.textContent = '套用並繼續';
      applyBtn.addEventListener('click', () => submitPayload(decisions, false));

      actions.appendChild(skipAllBtn);
      actions.appendChild(applyBtn);
      app.appendChild(actions);

      async function submitPayload(chosen, skipped) {
        errEl.style.display = 'none';
        try {
          const res = await fetch('/submit', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              decisions: chosen,
              title: titleInput.value.trim(),
              skipped,
            }),
          });
          const data = await res.json();
          if (!res.ok) {
            errEl.textContent = data.error || '提交失敗';
            errEl.style.display = 'block';
            return;
          }
          app.innerHTML = `
            <div class="card done-box">
              <h2>已完成確認</h2>
              <p class="sub">您可以關閉此分頁，返回終端機完成曲庫儲存與推送。</p>
            </div>
          `;
        } catch (err) {
          errEl.textContent = '連線失敗，請返回終端機處理。';
          errEl.style.display = 'block';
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
) -> tuple[dict[str, str], str | None, bool]:
    """
    Launch a one-shot 127.0.0.1 HTTP page for visual chord confirmation.
    Returns (decisions_by_id, title_override, fell_back_to_terminal).
    """
    done_event = threading.Event()
    result: dict = {'decisions': {}, 'title': None, 'cancelled': False}

    payload = {
        'defaultTitle': default_title,
        'clarifications': [
            {
                'id': item['id'],
                'measureNumber': item.get('measureNumber', ''),
                'ocrText': item.get('ocrText', ''),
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
            if not data.get('skipped'):
                for cid, val in decisions_raw.items():
                    chord = str(val or '').strip().replace('♭', 'b').replace('♯', '#')
                    if not chord:
                        continue
                    if not validate_chord(chord):
                        self._send_json(400, {'error': f'無法識別和弦格式：{chord}'})
                        return
                    cleaned[str(cid)] = chord

            title_val = str(data.get('title') or '').strip()
            result['decisions'] = cleaned
            result['title'] = title_val or None
            self._send_json(200, {'ok': True})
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
    print('請在瀏覽器看圖選擇和弦並送出；或按 Enter 改用終端機文字確認...')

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
        server.shutdown()
        server.server_close()

    return result['decisions'], result['title'], fell_back
