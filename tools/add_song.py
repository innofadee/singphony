#!/usr/bin/env python3
"""
Local CLI helper to process PDF / photo / MusicXML scores at home,
save them into Singphony's static library/, and optionally push to GitHub.
"""

import argparse
import re
import shutil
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
    clean_song_title_from_filename,
    git_publish_library,
    load_library_songs,
    normalize_chord_text,
    ocr_similarity_key,
    parse_chord_match,
    remember_ocr_decisions,
    save_library_songs,
    split_chord_input,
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
    hidden: bool = False,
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
        if hidden:
            matched['hidden'] = True
        else:
            matched.pop('hidden', None)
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
    if hidden:
        entry['hidden'] = True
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
    div_by_measure: list[int] = []
    beats_by_measure: list[int] = []
    cur_div = 4
    cur_beats = 4
    for m_el in measures:
        div_el = m_el.find('attributes/divisions')
        if div_el is not None and div_el.text:
            cur_div = max(1, int(float(div_el.text)))
        b_el = m_el.find('attributes/time/beats')
        if b_el is not None and b_el.text:
            cur_beats = max(1, int(float(b_el.text)))
        div_by_measure.append(cur_div)
        beats_by_measure.append(cur_beats)

    applied = 0
    for item in clarifications:
        raw_chord = decisions.get(item['id'])
        if not raw_chord:
            continue
        tokens = split_chord_input(raw_chord)
        matches = [parse_chord_match(tok) for tok in tokens]
        valid_matches = [m for m in matches if m is not None]
        if not valid_matches:
            continue
        m_idx = item['measureIndex']
        if not (0 <= m_idx < len(measures)):
            continue
        m_el = measures[m_idx]
        divisions = div_by_measure[m_idx]
        beats = beats_by_measure[m_idx]
        start_beat = float(item.get('beatOffset') or 0)
        rem_beats = max(0.5, float(beats) - start_beat)
        n_ch = len(valid_matches)
        if n_ch == 1:
            beat_positions = [start_beat]
        else:
            step = rem_beats / n_ch
            beat_positions = []
            prev_b = -1.0
            for k in range(n_ch):
                bp = start_beat + k * step
                # Snap to half-beat grid while keeping strictly monotonic
                bp = round(bp * 2.0) / 2.0
                if bp <= prev_b:
                    bp = prev_b + 0.5
                bp = min(max(0.0, float(beats) - 0.5), bp)
                prev_b = bp
                beat_positions.append(bp)

        # Replace any stale/low-confidence harmony near each target beat offset instead of colliding
        tol = max(1, divisions // 4)
        offset_list = [int(round(bp * divisions)) for bp in beat_positions]
        for old_h in list(m_el.findall('harmony')):
            old_off = int(round(float(old_h.findtext('offset') or '0')))
            if any(abs(old_off - off_d) <= tol for off_d in offset_list):
                m_el.remove(old_h)

        insert_pos = 0
        for child in m_el:
            if child.tag in ('print', 'attributes', 'sound'):
                insert_pos += 1
            else:
                break
        for match, offset_divs in zip(valid_matches, offset_list):
            harm_el = build_harmony_element(match, offset_divs)
            m_el.insert(insert_pos, harm_el)
            insert_pos += 1
            applied += 1

    return ET.tostring(root, encoding='unicode', xml_declaration=True), applied


def apply_terminal_clarifications(xml_text: str, clarifications: list[dict]) -> str:
    if not clarifications:
        return xml_text
    decisions: dict[str, str] = {}
    session_rules: dict[str, str] = {}
    print(f'\n發現 {len(clarifications)} 處低信心和弦位置（可輸入單一或多個和弦如 Bb Eb、或按 Enter 略過）：')
    for item in clarifications:
        sim_key = item.get('similarityKey') or ocr_similarity_key(item.get('ocrText', ''))
        if sim_key and sim_key in session_rules:
            decisions[item['id']] = session_rules[sim_key]
            print(f"  第 {item['measureNumber']} 小節 (OCR={item.get('ocrText')!r}) -> 自動套用相似決定 {session_rules[sim_key]}")
            continue
        cands = item.get('candidates') or []
        hint = f"候選 {cands}" if cands else '無候選'
        ans = input(f"  第 {item['measureNumber']} 小節 (OCR={item.get('ocrText')!r}, {hint}) -> ").strip()
        if not ans:
            continue
        tokens = split_chord_input(ans)
        norm_tokens = [normalize_chord_text(t) for t in tokens]
        bad = [raw_t for raw_t, nt in zip(tokens, norm_tokens) if not CHORD_RE.match(nt)]
        if not norm_tokens or bad:
            print(f'    跳過：無法識別和弦格式 {bad or ans!r}')
            continue
        normalized = ' '.join(norm_tokens)
        decisions[item['id']] = normalized
        print(f'    已套用 {normalized}')
        if sim_key and len(norm_tokens) == 1:
            same_count = sum(
                1 for x in clarifications
                if x['id'] != item['id']
                and (x.get('similarityKey') or ocr_similarity_key(x.get('ocrText', ''))) == sim_key
            )
            if same_count > 0:
                apply_all = input(f"    發現還有 {same_count} 處相似 OCR ({item.get('ocrText')!r})，是否全部套用 {normalized}？[Y/n] ").strip().lower()
                if apply_all in ('', 'y', 'yes'):
                    session_rules[sim_key] = normalized
            else:
                session_rules[sim_key] = normalized

    if decisions:
        remember_ocr_decisions(clarifications, decisions)
    updated, _ = apply_chord_decisions(xml_text, clarifications, decisions)
    return updated


def inspect_xml_stats(xml_text: str, fallback_title: str, prefer_filename: bool = False) -> tuple[str, int, int, int]:
    root = ET.fromstring(xml_text)
    raw_xml_title = (
        root.findtext('.//work/work-title')
        or root.findtext('.//movement-title')
        or ''
    ).strip()
    is_placeholder = not raw_xml_title or bool(
        re.match(r'^(out|untitled|score|part|clean-\d+|曲/|詞/|words\b|music\b|copyright)', raw_xml_title, re.IGNORECASE)
    )
    use_fallback = prefer_filename or is_placeholder
    title = clean_song_title_from_filename(fallback_title if use_fallback else raw_xml_title)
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
    ap.add_argument('--hidden', action='store_true', help='Mark song as hidden in library index.json')
    ap.add_argument('--gui', action='store_true', help='Run without terminal prompts and use browser GUI for confirmation & actions')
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
    is_xml_input = len(in_paths) == 1 and in_paths[0].suffix.lower() in ('.musicxml', '.xml')
    if is_xml_input:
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

    default_title, bpm, parts_count, measures_count = inspect_xml_stats(
        xml_text, in_paths[0].stem, prefer_filename=not is_xml_input
    )
    if detected_bpm:
        bpm = detected_bpm

    def finalize_xml_with_title(raw_xml: str, final_title: str) -> str:
        xroot = ET.fromstring(raw_xml)
        wk = xroot.find('work')
        if wk is None:
            wk = ET.Element('work')
            xroot.insert(0, wk)
        wt_el = wk.find('work-title')
        if wt_el is None:
            wt_el = ET.SubElement(wk, 'work-title')
        wt_el.text = final_title
        return ET.tostring(xroot, encoding='unicode', xml_declaration=True)

    if args.gui:
        songs_existing = load_library_songs(INDEX_PATH)
        existing_titles = [
            (s.get('title') or '').strip()
            for s in songs_existing
            if isinstance(s, dict) and (s.get('title') or '').strip()
        ]
        notify_bin = shutil.which('notify-send')

        def notify_desktop(summary: str, body: str) -> None:
            if notify_bin:
                subprocess.Popen(
                    [notify_bin, summary, body],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )

        def on_gui_submit(sub: dict) -> str:
            action = sub.get('action', 'save')
            if action == 'cancel':
                notify_desktop('Singphony 已取消匯入', '未更動曲庫。')
                return '已取消匯入，未更動任何曲庫檔案。'

            sub_title = (sub.get('title') or args.title or default_title).strip()
            sub_hidden = bool(sub.get('hidden'))
            sub_replace = bool(sub.get('replace'))
            updated_xml, _ = apply_chord_decisions(xml_text, clarifications, sub.get('decisions') or {})
            final_gui_xml = finalize_xml_with_title(updated_xml, sub_title)

            rel_path, was_replaced = save_or_replace_song(
                title=sub_title,
                final_xml=final_gui_xml,
                bpm=bpm,
                parts_count=parts_count,
                measures_count=measures_count,
                replace_existing=sub_replace,
                hidden=sub_hidden,
            )
            target_lbl = '隱藏曲庫' if sub_hidden else '公開曲庫'

            if action == 'push':
                verb = 'replace' if was_replaced else 'add'
                git_publish_library(ROOT_DIR, f'library: {verb} {sub_title}')
                notify_desktop('Singphony 已推上 GitHub', f'「{sub_title}」({target_lbl}) 約 30–60 秒後可播放')
                return f'✅ 已儲存「{sub_title}」至{target_lbl}並推送至 GitHub！'

            if action == 'tune':
                subprocess.Popen(
                    [sys.executable, str(ROOT_DIR / 'tools' / 'tune_song.py'), str((ROOT_DIR / rel_path).resolve())],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    start_new_session=True,
                )
                notify_desktop('Singphony 已開啟微調器', f'「{sub_title}」已儲存至{target_lbl}')
                return f'✅ 已儲存「{sub_title}」至{target_lbl}，並已開啟微調編輯器！'

            notify_desktop('Singphony 已儲存至本機', f'「{sub_title}」({target_lbl})')
            return f'✅ 已儲存「{sub_title}」至本機{target_lbl}（尚未推送至 GitHub）。'

        run_visual_confirmation(
            clarifications,
            default_title=args.title or default_title,
            validate_chord=lambda c: bool(parse_chord_match(c)),
            gui_mode=True,
            stats_text=f'{parts_count} 聲部 · {measures_count} 小節 · 預設 {bpm} BPM',
            existing_titles=existing_titles,
            default_hidden=args.hidden,
            default_replace=args.replace,
            on_submit=on_gui_submit,
        )
        return 0

    visual_title_override = None
    if clarifications and not args.no_prompt:
        if args.terminal_confirm:
            xml_text = apply_terminal_clarifications(xml_text, clarifications)
        else:
            decisions, visual_title_override, fell_back = run_visual_confirmation(
                clarifications,
                default_title=args.title or default_title,
                validate_chord=lambda c: bool(parse_chord_match(c)),
            )
            if fell_back:
                print('已略過和弦確認，直接繼續。')
            else:
                xml_text, applied_count = apply_chord_decisions(xml_text, clarifications, decisions)
                print(f'已完成視覺確認，共套用 {applied_count} 處和弦。')

    title = (args.title or visual_title_override or default_title).strip()
    if not args.no_prompt and not args.title and not visual_title_override:
        entered = input(f'\n歌曲名稱 [{title}]（直接 Enter 沿用）：').strip()
        if entered:
            title = entered

    final_xml = finalize_xml_with_title(xml_text, title)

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
        hidden=args.hidden,
    )
    target_lib = '隱藏曲庫' if args.hidden else '公開曲庫'
    action_label = f'已覆蓋更新{target_lib}' if replaced else f'已儲存至{target_lib}'
    print(f'\n{action_label}：{rel_file}（{parts_count} 聲部 · {measures_count} 小節）')

    do_push = args.push
    if not do_push and not args.no_prompt:
        ans = input('是否立即 commit 並 push 到 GitHub 公開曲庫？[Y/n]：').strip().lower()
        do_push = ans in ('', 'y', 'yes')

    if do_push:
        print('正在推送至 GitHub...')
        verb = 'replace' if replaced else 'add'
        git_publish_library(ROOT_DIR, f'library: {verb} {title}')
        print('已完成推送！約 30–60 秒後即可在 GitHub Pages 播放。')

    return 0


if __name__ == '__main__':
    raise SystemExit(main())
