#!/usr/bin/env python3
"""
Local CLI helper to process PDF / photo / MusicXML scores at home,
save them into Singphony's static library/, and optionally push to GitHub.
"""

import argparse
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
LIBRARY_DIR = ROOT_DIR / 'library'
INDEX_PATH = LIBRARY_DIR / 'index.json'

sys.path.insert(0, str(ROOT_DIR / 'tools'))
from musicxml_utils import (  # noqa: E402
    CHORD_RE,
    build_harmony_element,
    git_publish_library,
    load_library_songs,
    save_library_songs,
)
from omr_to_musicxml import run_omr_pipeline  # noqa: E402
from visual_confirm import run_visual_confirmation  # noqa: E402


def save_or_replace_song(
    title: str,
    final_xml: str,
    bpm: int,
    parts_count: int,
    measures_count: int,
    replace_existing: bool = False,
) -> tuple[str, bool]:
    songs = load_library_songs(INDEX_PATH)
    LIBRARY_DIR.mkdir(parents=True, exist_ok=True)
    matched = next(
        (s for s in songs if isinstance(s, dict) and (s.get('title') or '').strip() == title),
        None,
    )

    if replace_existing and matched is not None:
        song_id = matched['id']
        rel_file = matched.get('file') or f'library/{song_id}.musicxml'
        target_path = (ROOT_DIR / rel_file).resolve()
        target_path.write_text(final_xml, encoding='utf-8')
        matched.update({
            'title': title,
            'subtitle': f'{parts_count} 聲部 · {measures_count} 小節',
            'defaultBpm': bpm,
            'partsCount': parts_count,
            'measuresCount': measures_count,
            'file': rel_file,
            'updatedAt': datetime.now(timezone.utc).isoformat(),
        })
        save_library_songs(INDEX_PATH, songs)
        return rel_file, True

    existing_ids = {s['id'] for s in songs if isinstance(s, dict) and 'id' in s}
    song_id = make_song_id(title, existing_ids)
    rel_file = f'library/{song_id}.musicxml'
    (ROOT_DIR / rel_file).write_text(final_xml, encoding='utf-8')
    entry = {
        'id': song_id,
        'title': title,
        'subtitle': f'{parts_count} 聲部 · {measures_count} 小節',
        'defaultBpm': bpm,
        'partsCount': parts_count,
        'measuresCount': measures_count,
        'file': rel_file,
        'updatedAt': datetime.now(timezone.utc).isoformat(),
    }
    songs.insert(0, entry)
    save_library_songs(INDEX_PATH, songs)
    return rel_file, False


def make_song_id(title: str, existing: set[str]) -> str:
    slug = re.sub(r'[^a-zA-Z0-9]+', '-', title).strip('-').lower()[:32] or 'song'
    ts = datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')
    cand = f'{slug}-{ts}'
    i = 1
    while cand in existing:
        cand = f'{slug}-{ts}-{i}'
        i += 1
    return cand


def apply_chord_decisions(
    xml_text: str,
    clarifications: list[dict],
    decisions: dict[str, str],
) -> tuple[str, int]:
    """Insert confirmed chord <harmony> elements into MusicXML measures."""
    if not clarifications or not decisions:
        return xml_text, 0
    root = ET.fromstring(xml_text)
    part = root.find('.//part')
    if part is None:
        return xml_text, 0
    measures = part.findall('measure')
    divisions = 4
    applied = 0

    for item in clarifications:
        raw_chord = decisions.get(item['id'])
        if not raw_chord:
            continue
        m_idx = item['measureIndex']
        if not (0 <= m_idx < len(measures)):
            continue
        m_el = measures[m_idx]
        div_el = m_el.find('attributes/divisions')
        if div_el is not None and div_el.text:
            divisions = max(1, int(float(div_el.text)))

        ans = raw_chord.strip().replace('♭', 'b').replace('♯', '#')
        match = CHORD_RE.match(ans)
        if not match:
            continue
        offset_divs = int((item.get('beatOffset') or 0) * divisions)
        harm_el = build_harmony_element(match, offset_divs)
        insert_pos = 0
        for child in m_el:
            if child.tag in ('print', 'attributes', 'sound'):
                insert_pos += 1
            else:
                break
        m_el.insert(insert_pos, harm_el)
        applied += 1

    return ET.tostring(root, encoding='unicode', xml_declaration=True), applied


def apply_terminal_clarifications(xml_text: str, clarifications: list[dict]) -> str:
    if not clarifications:
        return xml_text
    decisions: dict[str, str] = {}
    print(f'\n發現 {len(clarifications)} 處低信心和弦位置（可直接輸入和弦如 Bb、或按 Enter 略過）：')
    for item in clarifications:
        cands = item.get('candidates') or []
        hint = f"候選 {cands}" if cands else '無候選'
        ans = input(f"  第 {item['measureNumber']} 小節 (OCR={item.get('ocrText')!r}, {hint}) -> ").strip()
        if not ans:
            continue
        normalized = ans.replace('♭', 'b').replace('♯', '#')
        if not CHORD_RE.match(normalized):
            print(f'    跳過：無法識別和弦格式 {ans!r}')
            continue
        decisions[item['id']] = normalized
        print(f'    已套用 {normalized}')

    updated, _ = apply_chord_decisions(xml_text, clarifications, decisions)
    return updated


def inspect_xml_stats(xml_text: str, fallback_title: str) -> tuple[str, int, int, int]:
    root = ET.fromstring(xml_text)
    title = (
        root.findtext('.//work/work-title')
        or root.findtext('.//movement-title')
        or fallback_title
    ).strip()
    parts = root.findall('.//part')
    parts_count = max(1, len(parts))
    measures_count = len(parts[0].findall('measure')) if parts else 1
    tempo_el = root.find('.//sound[@tempo]')
    bpm = 72
    if tempo_el is not None:
        try:
            bpm = max(40, min(200, round(float(tempo_el.get('tempo')))))
        except ValueError:
            pass
    return title, bpm, parts_count, measures_count


def main() -> int:
    ap = argparse.ArgumentParser(description='Process sheet music and add to Singphony library')
    ap.add_argument('files', nargs='+', help='PDF, image(s), or .musicxml/.xml file')
    ap.add_argument('--title', help='Override song title')
    ap.add_argument('--replace', action='store_true', help='Replace existing song with the same title')
    ap.add_argument('--push', action='store_true', help='Automatically git commit and push library/')
    ap.add_argument('--no-prompt', action='store_true', help='Skip interactive prompts')
    ap.add_argument('--terminal-confirm', action='store_true', help='Use terminal text prompt instead of browser visual UI')
    args = ap.parse_args()

    in_paths = [Path(p).resolve() for p in args.files]
    for p in in_paths:
        if not p.exists():
            print(f'找不到檔案：{p}', file=sys.stderr)
            return 1

    # Sync latest song library from GitHub first so multi-machine index.json stays conflict-free
    if (ROOT_DIR / '.git').exists():
        pull_res = subprocess.run(
            ['git', '-C', str(ROOT_DIR), 'pull', '--rebase', 'origin', 'main'],
            capture_output=True,
            text=True,
        )
        if pull_res.returncode != 0:
            print('提醒：略過自動 git pull（可能離線或尚無遠端分支），將直接寫入本地曲庫。')

    print(f'=== Singphony 樂譜匯入工具（共 {len(in_paths)} 個檔案）===')
    if len(in_paths) == 1 and in_paths[0].suffix.lower() in ('.musicxml', '.xml'):
        xml_text = in_paths[0].read_text(encoding='utf-8')
        clarifications = []
        detected_bpm = None
    else:
        print('正在進行影像去噪與 OMR 辨識（請稍候 10–30 秒）...')
        with tempfile.TemporaryDirectory() as tmp:
            out_xml = Path(tmp) / 'out.musicxml'
            res = run_omr_pipeline(in_paths, out_xml)
            xml_text = res['musicxml']
            clarifications = res['clarifications']
            detected_bpm = res['tempo']
            print(f"辨識完成：{res['pages_processed']} 頁，偵測速度={detected_bpm or '預設'}")

    default_title, bpm, parts_count, measures_count = inspect_xml_stats(xml_text, in_paths[0].stem)
    if detected_bpm:
        bpm = detected_bpm

    visual_title_override = None
    if clarifications and not args.no_prompt:
        if args.terminal_confirm:
            xml_text = apply_terminal_clarifications(xml_text, clarifications)
        else:
            decisions, visual_title_override, fell_back = run_visual_confirmation(
                clarifications,
                default_title=args.title or default_title,
                validate_chord=lambda c: bool(CHORD_RE.match(c)),
            )
            if fell_back:
                xml_text = apply_terminal_clarifications(xml_text, clarifications)
            else:
                xml_text, applied_count = apply_chord_decisions(xml_text, clarifications, decisions)
                print(f'已完成視覺確認，共套用 {applied_count} 處和弦。')

    title = (args.title or visual_title_override or default_title).strip()
    if not args.no_prompt and not args.title and not visual_title_override:
        entered = input(f'\n歌曲名稱 [{title}]（直接 Enter 沿用）：').strip()
        if entered:
            title = entered

    root = ET.fromstring(xml_text)
    work = root.find('work')
    if work is None:
        work = ET.Element('work')
        root.insert(0, work)
    wt = work.find('work-title')
    if wt is None:
        wt = ET.SubElement(work, 'work-title')
    wt.text = title
    final_xml = ET.tostring(root, encoding='unicode', xml_declaration=True)

    songs_existing = load_library_songs(INDEX_PATH)
    has_dup = any(isinstance(s, dict) and (s.get('title') or '').strip() == title for s in songs_existing)
    do_replace = args.replace
    if has_dup and not do_replace and not args.no_prompt:
        ans = input(f'曲庫已有同名歌曲「{title}」，是否直接覆蓋取代舊檔？[Y/n]：').strip().lower()
        do_replace = ans in ('', 'y', 'yes')

    rel_file, replaced = save_or_replace_song(
        title=title,
        final_xml=final_xml,
        bpm=bpm,
        parts_count=parts_count,
        measures_count=measures_count,
        replace_existing=do_replace,
    )
    action_label = '已覆蓋更新曲庫' if replaced else '已儲存至曲庫'
    print(f'\n{action_label}：{rel_file}（{parts_count} 聲部 · {measures_count} 小節）')

    do_push = args.push
    if not do_push and not args.no_prompt:
        ans = input('是否立即 commit 並 push 到 GitHub 公開曲庫？[y/N]：').strip().lower()
        do_push = ans in ('y', 'yes')

    if do_push:
        print('正在推送至 GitHub...')
        verb = 'replace' if replaced else 'add'
        git_publish_library(ROOT_DIR, f'library: {verb} {title}')
        print('已完成推送！約 30–60 秒後即可在 GitHub Pages 播放。')

    return 0


if __name__ == '__main__':
    raise SystemExit(main())
