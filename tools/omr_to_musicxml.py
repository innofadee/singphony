#!/usr/bin/env python3
"""
Singphony OMR Enhancement Pipeline:
1. Renders PDF pages at 300 DPI (or accepts image files).
2. Removes isolated photocopy speckle noise (area <= 9 px) & normalizes contrast.
3. Runs `homr` per page with `--write-staff-positions`.
4. Uses RapidOCR on cropped strips above each staff to extract printed chord symbols & tempo.
5. Emits visual clarification items (cropped image snippets + candidate chords) for low-confidence/ambiguous spots.
"""

import argparse
import base64
import re
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

import cv2
import numpy as np
from rapidocr import RapidOCR

from musicxml_utils import CHORD_RE, KIND_MAP, build_harmony_element  # noqa: E402

AMBIGUOUS_TOKEN_RE = re.compile(r'^[A-Za-z0-9#b♭♯/]{1,6}$')


def clean_scan(in_path: Path, out_path: Path) -> None:
    img = cv2.imread(str(in_path), cv2.IMREAD_GRAYSCALE)
    if img is None:
        raise RuntimeError(f'Failed to read image: {in_path}')
    _, inv = cv2.threshold(img, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    num, labels, stats, _ = cv2.connectedComponentsWithStats(inv)
    cleaned = img.copy()
    for i in range(1, num):
        if stats[i, cv2.CC_STAT_AREA] <= 9:
            x, y, w, h, _ = stats[i]
            roi = cleaned[y : y + h, x : x + w]
            roi[labels[y : y + h, x : x + w] == i] = 255
    p_low, p_high = np.percentile(cleaned, (1, 95))
    if p_high > p_low:
        cleaned = np.clip(
            (cleaned.astype(np.float32) - p_low) * (255.0 / (p_high - p_low)), 0, 255
        ).astype(np.uint8)
    cv2.imwrite(str(out_path), cleaned)


def load_staffs(txt_path: Path, img_h: int, img_w: int):
    staffs = []
    if not txt_path.exists():
        return staffs
    for line in txt_path.read_text(encoding='utf-8').splitlines():
        parts = line.strip().split()
        if len(parts) == 5:
            _, xc, yc, w, h = map(float, parts)
            x1 = max(0, int((xc - w / 2) * img_w))
            x2 = min(img_w, int((xc + w / 2) * img_w))
            y1 = max(0, int((yc - h / 2) * img_h))
            y2 = min(img_h, int((yc + h / 2) * img_h))
            staffs.append((x1, y1, x2, y2))
    staffs.sort(key=lambda b: (b[1], b[0]))
    return staffs


def detect_barlines(gray: np.ndarray, box: tuple[int, int, int, int], expected_count: int | None = None) -> list[int]:
    x1, y1, x2, y2 = box
    roi = gray[y1:y2, x1:x2]
    _, inv = cv2.threshold(roi, 185, 255, cv2.THRESH_BINARY_INV)
    bh, bw = inv.shape
    min_x = int(0.05 * bw)

    raw_cands = []
    for cx in range(min_x, bw - 8):
        wx1, wx2 = max(0, cx - 30), min(bw, cx + 30)
        local_rows = np.where((inv[:, wx1:wx2].mean(axis=1) / 255.0) >= 0.48)[0]
        if len(local_rows) < 2:
            continue
        ly1, ly2 = int(local_rows[0]), int(local_rows[-1])
        if ly2 - ly1 < 32:
            continue
        fill = inv[ly1 : ly2 + 1, cx].mean() / 255.0
        if fill < 0.86:
            continue
        above = inv[max(0, ly1 - 8) : max(0, ly1 - 2), cx].mean() / 255.0 if ly1 >= 8 else 0.0
        below = inv[min(bh, ly2 + 3) : min(bh, ly2 + 9), cx].mean() / 255.0 if ly2 + 9 <= bh else 0.0
        if above >= 0.30 or below >= 0.30:
            continue
        inner_y1, inner_y2 = ly1 + 3, max(ly1 + 5, ly2 - 2)
        lg = inv[inner_y1:inner_y2, max(0, cx - 10) : max(1, cx - 3)].mean() / 255.0
        rg = inv[inner_y1:inner_y2, min(bw - 1, cx + 4) : min(bw, cx + 11)].mean() / 255.0
        if lg < 0.25 and rg < 0.25:
            gx = x1 + cx
            score = fill - (lg + rg)
            if not raw_cands or gx - raw_cands[-1][0] > 45:
                raw_cands.append((gx, score))
            elif score > raw_cands[-1][1]:
                raw_cands[-1] = (gx, score)

    # Remove final end-of-staff barline if within 4% of x2, then re-append x2 cleanly
    internal = [(gx, sc) for gx, sc in raw_cands if gx < x2 - int(0.04 * bw)]
    if expected_count is not None and expected_count > 1:
        need = expected_count - 1
        if len(internal) > need:
            # Keep the cleanest `need` barlines separated by >= 110px (or >= 45px for pickup at start)
            selected = []
            for gx, sc in sorted(internal, key=lambda item: item[1], reverse=True):
                if all(abs(gx - sx) >= 110 for sx in selected):
                    selected.append(gx)
                    if len(selected) == need:
                        break
            internal_xs = sorted(selected)
        else:
            internal_xs = [gx for gx, _ in internal]
    else:
        internal_xs = [gx for gx, _ in internal]

    return internal_xs + [x2]


def suggest_chord_candidates(raw_txt: str, valid_match: re.Match | None) -> list[str]:
    candidates = []
    if valid_match:
        candidates.append(raw_txt)
    swaps = {
        '96': ['Bb', 'B', 'G6'],
        'B6': ['Bb', 'B', 'B7'],
        '8b': ['Bb', 'B'],
        '8': ['B', 'Bb'],
        '67': ['G7', 'C7'],
        '6': ['G', 'G7'],
        'C6': ['C', 'Cm', 'C/G'],
        'F6': ['F', 'Fm', 'F/C'],
    }
    if raw_txt in swaps:
        candidates.extend(swaps[raw_txt])

    if not valid_match:
        guess = (
            raw_txt.replace('9', 'B')
            .replace('6', 'b')
            .replace('8', 'B')
            .replace('0', 'D')
        )
        if CHORD_RE.match(guess):
            candidates.append(guess)
        if len(raw_txt) >= 1 and raw_txt[0] in 'ABCDEFG':
            base = raw_txt[0]
            candidates.extend([base, base + 'm', base + '7', base + 'b'])

    seen = []
    for c in candidates:
        if CHORD_RE.match(c) and c not in seen:
            seen.append(c)
    return seen[:4]


def crop_to_data_url(img: np.ndarray, x1: int, y1: int, x2: int, y2: int) -> str:
    h, w = img.shape[:2]
    cx1, cy1 = max(0, x1), max(0, y1)
    cx2, cy2 = min(w, x2), min(h, y2)
    crop = img[cy1:cy2, cx1:cx2]
    if crop.shape[1] > 420:
        scale = 420.0 / crop.shape[1]
        crop = cv2.resize(crop, (420, max(40, int(crop.shape[0] * scale))), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode('.png', crop)
    if not ok:
        return ''
    return 'data:image/png;base64,' + base64.b64encode(buf.tobytes()).decode('ascii')


def extract_staff_lyrics(ocr: RapidOCR, img: np.ndarray, x1: int, y1: int, x2: int, y2: int, next_y1: int | None = None):
    """Extract top CJK lyric characters below a vocal staff with estimated x-centers."""
    h, w = img.shape[:2]
    sh = max(40, y2 - y1)
    band_y1 = max(0, int(y2 - 0.05 * sh))
    max_y2 = int(y2 + 2.1 * sh)
    if next_y1 is not None and next_y1 > y2 + 12:
        max_y2 = min(max_y2, int(next_y1 - 0.08 * sh))
    band_y2 = min(h, max_y2)
    if band_y2 <= band_y1 + 8:
        return []
    pad_x1 = max(0, x1 - 30)
    strip = img[band_y1:band_y2, pad_x1 : min(w, x2 + 20)]
    strip_pad = cv2.copyMakeBorder(
        strip, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=(255, 255, 255)
    )
    res = ocr(strip_pad)
    if not res or not res.txts:
        return []

    raw_items = []
    for box, txt, score in zip(res.boxes, res.txts, res.scores):
        if score < 0.35:
            continue
        chars = [c for c in txt if '\u4e00' <= c <= '\u9fff']
        if not chars:
            continue
        bx1 = min(pt[0] for pt in box) - 20 + pad_x1
        bx2 = max(pt[0] for pt in box) - 20 + pad_x1
        cy = sum(pt[1] for pt in box) / 4.0
        raw_items.append((cy, bx1, bx2, chars))

    if not raw_items:
        return []

    # Keep only the topmost lyric verse line below the staff to avoid mixing multi-verse rows
    top_cy = min(item[0] for item in raw_items)
    first_line = [item for item in raw_items if item[0] <= top_cy + 0.42 * sh]

    out = []
    for _, bx1, bx2, chars in first_line:
        span = max(8.0, bx2 - bx1)
        step = span / len(chars)
        for idx, ch in enumerate(chars):
            out.append((float(bx1 + (idx + 0.5) * step), ch))
    out.sort(key=lambda item: item[0])
    return out


def extract_tempo_and_chords(ocr: RapidOCR, img: np.ndarray, staffs):
    h, w = img.shape[:2]
    tempo = None

    top_strip = img[0 : int(h * 0.25), 0:w]
    res_top = ocr(top_strip)
    if res_top and res_top.txts:
        for txt in res_top.txts:
            m = re.search(r'=\s*(\d{2,3})\b', txt)
            if m:
                val = int(m.group(1))
                if 35 <= val <= 240:
                    tempo = val
                    break

    staff_chords = []
    staff_suspects = []
    staff_lyrics = []
    for idx, (x1, y1, x2, y2) in enumerate(staffs):
        sh = max(40, y2 - y1)
        band_y1 = max(0, int(y1 - 1.5 * sh))
        band_y2 = max(band_y1 + 10, int(y1 + 0.1 * sh))
        pad_x1 = max(0, x1 - 30)
        strip = img[band_y1:band_y2, pad_x1 : min(w, x2 + 20)]
        strip_pad = cv2.copyMakeBorder(
            strip, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=(255, 255, 255)
        )
        res = ocr(strip_pad)
        chords = []
        suspects = []
        if res and res.txts:
            for box, txt, score in zip(res.boxes, res.txts, res.scores):
                raw = txt.strip().replace('♭', 'b').replace('♯', '#')
                if raw.startswith('(') and raw.endswith(')'):
                    continue
                if re.fullmatch(r'\d+', raw) and int(raw) not in (96, 67, 6, 8):
                    continue
                cleaned = re.sub(r'^\d+\s*', '', raw).replace(' ', '')
                if not cleaned or len(cleaned) > 6:
                    continue
                if re.match(r'^(intro|verse|chorus|coda|outro|bridge|pre|vcis)', cleaned.lower()):
                    continue

                cx = sum(pt[0] for pt in box) / 4.0 - 20 + pad_x1
                bx1 = int(min(pt[0] for pt in box) - 20 + pad_x1)
                bx2 = int(max(pt[0] for pt in box) - 20 + pad_x1)

                m = CHORD_RE.match(cleaned)
                if m and score >= 0.72:
                    chords.append((float(cx), m))
                elif (m and score < 0.72) or (not m and AMBIGUOUS_TOKEN_RE.match(cleaned)):
                    cands = suggest_chord_candidates(cleaned, m)
                    if cands:
                        snip_url = crop_to_data_url(
                            img,
                            bx1 - 95,
                            band_y1,
                            bx2 + 125,
                            min(h, y2 + int(0.45 * sh)),
                        )
                        suspects.append({
                            'cx': float(cx),
                            'ocrText': cleaned,
                            'confidence': round(float(score), 2),
                            'candidates': cands,
                            'imageDataUrl': snip_url,
                        })
                        if m and score >= 0.45:
                            chords.append((float(cx), m))

        chords.sort(key=lambda c: c[0])
        suspects.sort(key=lambda s: s['cx'])
        staff_chords.append(chords)
        staff_suspects.append(suspects)
        next_y1 = staffs[idx + 1][1] if idx + 1 < len(staffs) else None
        staff_lyrics.append(extract_staff_lyrics(ocr, img, x1, y1, x2, y2, next_y1))

    return tempo, staff_chords, staff_suspects, staff_lyrics


def compute_measure_edges(gray: np.ndarray, box, sys_measures) -> list[int]:
    x1, _, x2, _ = box
    n_m = len(sys_measures)
    bars = detect_barlines(gray, box, expected_count=n_m)
    start_x = x1 + int(0.06 * (x2 - x1))
    if len(bars) == n_m:
        return [start_x] + bars

    weights = []
    for m_el in sys_measures:
        dur_sum = sum(
            float(n.findtext('duration') or '0')
            for n in m_el.findall('note')
            if n.find('chord') is None
        )
        weights.append(max(0.25, dur_sum))
    total_w = sum(weights) or 1.0
    edges = [start_x]
    acc_w = 0.0
    for w_val in weights:
        acc_w += w_val
        edges.append(int(start_x + (x2 - start_x) * (acc_w / total_w)))
    return edges


def inject_lyrics_for_measure(m_el: ET.Element, chars: list[str]) -> int:
    if not chars:
        return 0
    melody_notes = []
    for n in m_el.findall('note'):
        if n.find('rest') is not None or n.find('chord') is not None:
            continue
        tie_types = {t.get('type') for t in n.findall('tie')}
        if 'stop' in tie_types and 'start' not in tie_types:
            continue
        if n.find('lyric') is not None:
            continue
        melody_notes.append(n)

    count = 0
    for n, ch in zip(melody_notes, chars):
        lyr = ET.SubElement(n, 'lyric', number='1')
        ET.SubElement(lyr, 'syllabic').text = 'single'
        ET.SubElement(lyr, 'text').text = ch
        count += 1
    return count


def cluster_page_staffs(staff_entries: list[tuple], sys_count: int, staves_per_sys: int) -> list[list[tuple]]:
    """Split a page's sorted staff detections into `sys_count` vertical system groups."""
    if sys_count <= 0 or not staff_entries:
        return []
    if len(staff_entries) == sys_count * staves_per_sys:
        return [staff_entries[i * staves_per_sys : (i + 1) * staves_per_sys] for i in range(sys_count)]
    if sys_count == 1 or len(staff_entries) <= sys_count:
        return [staff_entries[i : i + 1] for i in range(min(sys_count, len(staff_entries)))]

    gaps = [
        (staff_entries[i + 1][1][1] - staff_entries[i][1][3], i + 1)
        for i in range(len(staff_entries) - 1)
    ]
    split_indices = sorted(idx for _, idx in sorted(gaps, key=lambda g: g[0], reverse=True)[: sys_count - 1])
    groups = []
    prev = 0
    for s_idx in split_indices:
        groups.append(staff_entries[prev:s_idx])
        prev = s_idx
    groups.append(staff_entries[prev:])
    return groups


def inject_enhancements(xml_path: Path, page_infos, page_measure_counts, out_path: Path):
    tree = ET.parse(xml_path)
    root = tree.getroot()
    parts = root.findall('.//part')
    if not parts:
        tree.write(out_path, encoding='utf-8', xml_declaration=True)
        return None, []

    part = parts[0]
    measures = part.findall('measure')
    page_starts = set()
    if len(page_measure_counts) > 1 and sum(page_measure_counts) == len(measures):
        acc = 0
        for cnt in page_measure_counts[:-1]:
            acc += cnt
            page_starts.add(acc)

    systems = []
    current_sys = []
    for idx, m in enumerate(measures):
        p = m.find('print')
        is_break = idx in page_starts or (
            p is not None and (p.get('new-system') == 'yes' or p.get('new-page') == 'yes')
        )
        if is_break and current_sys:
            systems.append(current_sys)
            current_sys = [m]
        else:
            current_sys.append(m)
    if current_sys:
        systems.append(current_sys)

    all_staff_data = []
    detected_tempo = None
    for tempo, gray, staffs, chords_list, suspects_list, lyrics_list in page_infos:
        if detected_tempo is None and tempo is not None:
            detected_tempo = tempo
        for box, chords, suspects, lyrics in zip(staffs, chords_list, suspects_list, lyrics_list):
            all_staff_data.append((gray, box, chords, suspects, lyrics))

    if detected_tempo and measures:
        sound = ET.Element('sound', tempo=str(detected_tempo))
        measures[0].insert(0, sound)

    # Inject lyrics per page & vertical system cluster (handles partial intro systems cleanly)
    stave_counts = [
        max(1, int(float(p.findtext('.//attributes/staves') or '1')))
        for p in parts
    ]
    staves_per_sys = sum(stave_counts)
    vocal_part_indices = []
    for p_idx, p_el in enumerate(parts):
        p_id = p_el.get('id', '')
        p_name = (root.findtext(f'.//score-part[@id="{p_id}"]/part-name') or '').lower()
        is_piano = stave_counts[p_idx] >= 2 or bool(re.search(r'(piano|pno|伴奏|鋼琴)', p_name))
        if not is_piano:
            vocal_part_indices.append(p_idx)

    # Split global systems per page using measure boundaries from page_measure_counts
    page_system_groups = []
    if len(page_measure_counts) == len(page_infos) and sum(page_measure_counts) == len(measures):
        acc = 0
        page_ranges = []
        for cnt in page_measure_counts:
            page_ranges.append((acc, acc + cnt))
            acc += cnt
        sys_idx_cursor = 0
        m_global_cursor = 0
        for p_start, p_end in page_ranges:
            p_sys_list = []
            while sys_idx_cursor < len(systems) and m_global_cursor < p_end:
                sys_m = systems[sys_idx_cursor]
                p_sys_list.append((m_global_cursor, sys_m))
                m_global_cursor += len(sys_m)
                sys_idx_cursor += 1
            page_system_groups.append(p_sys_list)
    elif page_infos:
        # Fallback: single group if page counts didn't match cleanly
        m_cur = 0
        single_group = []
        for sys_m in systems:
            single_group.append((m_cur, sys_m))
            m_cur += len(sys_m)
        page_system_groups = [single_group]

    total_ocr_chars = 0
    total_injected_lyrics = 0
    for p_num, p_sys_list in enumerate(page_system_groups):
        if p_num >= len(page_infos):
            break
        _, gray, staffs, chords_list, suspects_list, lyrics_list = page_infos[p_num]
        page_entries = [
            (gray, box, ch, su, ly)
            for box, ch, su, ly in zip(staffs, chords_list, suspects_list, lyrics_list)
        ]
        total_ocr_chars += sum(len(entry[4]) for entry in page_entries)
        sys_staff_groups = cluster_page_staffs(page_entries, len(p_sys_list), staves_per_sys)
        for (m_start_idx, sys_measures), sys_staffs in zip(p_sys_list, sys_staff_groups):
            if not sys_staffs or not sys_measures:
                continue
            # If this system has fewer staves than all parts (e.g. piano intro), map only if vocal count fits
            if len(sys_staffs) < len(vocal_part_indices) or len(sys_staffs) == 2 and len(parts) > 2:
                continue
            staff_offset = 0
            for p_idx in range(len(parts)):
                if staff_offset >= len(sys_staffs):
                    break
                if p_idx in vocal_part_indices:
                    gray_s, box_s, _, _, lyrics_s = sys_staffs[staff_offset]
                    p_measures = parts[p_idx].findall('measure')
                    sys_p_measures = p_measures[m_start_idx : m_start_idx + len(sys_measures)]
                    if lyrics_s and sys_p_measures:
                        edges = compute_measure_edges(gray_s, box_s, sys_p_measures)
                        remaining_lyr = list(lyrics_s)
                        for m_idx, pm_el in enumerate(sys_p_measures):
                            mx1, mx2 = edges[m_idx], edges[m_idx + 1]
                            left_tol = 35 if m_idx == 0 else 16
                            m_chars = [ch for (cx, ch) in remaining_lyr if (mx1 - left_tol) <= cx < (mx2 - 12)]
                            remaining_lyr = [item for item in remaining_lyr if not ((mx1 - left_tol) <= item[0] < (mx2 - 12))]
                            total_injected_lyrics += inject_lyrics_for_measure(pm_el, m_chars)
                staff_offset += stave_counts[p_idx]

    print(f'[OMR] 歌詞偵測：{total_ocr_chars} 字，寫入譜面：{total_injected_lyrics} 個音符')

    clarifications = []
    empty_chord_measures = []
    chorded_measures = 0
    if len(parts) == 1:
        divisions = 4
        beats = 4
        sys_cursor = 0
        global_m_idx = 0
        for sys_measures in systems:
            if sys_cursor >= len(all_staff_data):
                break
            gray, box, chords, suspects, _ = all_staff_data[sys_cursor]
            sys_cursor += 1
            edges = compute_measure_edges(gray, box, sys_measures)

            for m_idx, m_el in enumerate(sys_measures):
                div_el = m_el.find('attributes/divisions')
                if div_el is not None and div_el.text:
                    divisions = max(1, int(float(div_el.text)))
                beats_el = m_el.find('attributes/time/beats')
                if beats_el is not None and beats_el.text:
                    beats = max(1, int(beats_el.text))

                mx1, mx2 = edges[m_idx], edges[m_idx + 1]
                left_tol = 45 if m_idx == 0 else 22
                m_chords = [
                    (cx, match)
                    for (cx, match) in chords
                    if (mx1 - left_tol) <= cx < (mx2 - 18)
                ]
                chords = [c for c in chords if c not in m_chords]

                m_suspects = [
                    s for s in suspects if (mx1 - left_tol) <= s['cx'] < (mx2 - 18)
                ]
                suspects = [s for s in suspects if s not in m_suspects]

                insert_pos = 0
                for child in m_el:
                    if child.tag in ('print', 'attributes', 'sound'):
                        insert_pos += 1
                    else:
                        break

                for cx, match in m_chords:
                    frac = max(0.0, min(0.95, (cx - mx1) / max(1.0, mx2 - mx1)))
                    beat_pos = 0 if frac < 0.28 else round(frac * beats)
                    if beat_pos >= beats:
                        beat_pos = max(0, beats - 1)
                    offset_divs = int(beat_pos * divisions)
                    harm_el = build_harmony_element(match, offset_divs)
                    m_el.insert(insert_pos, harm_el)
                    insert_pos += 1

                for s in m_suspects:
                    frac = max(0.0, min(0.95, (s['cx'] - mx1) / max(1.0, mx2 - mx1)))
                    beat_pos = 0 if frac < 0.28 else round(frac * beats)
                    if beat_pos >= beats:
                        beat_pos = max(0, beats - 1)
                    clarifications.append({
                        'id': f'clarify-{len(clarifications) + 1}',
                        'kind': 'chord',
                        'measureIndex': global_m_idx,
                        'measureNumber': m_el.get('number') or str(global_m_idx + 1),
                        'beatOffset': beat_pos,
                        'ocrText': s['ocrText'],
                        'confidence': s['confidence'],
                        'candidates': s['candidates'],
                        'imageDataUrl': s['imageDataUrl'],
                    })

                if m_chords:
                    chorded_measures += 1
                elif not m_suspects and (global_m_idx > 0 or len(m_el.findall('note')) >= 2):
                    empty_chord_measures.append((global_m_idx, m_el, gray, box, mx1, mx2))

                global_m_idx += 1

        if chorded_measures >= max(3, int(len(measures) * 0.45)) and empty_chord_measures:
            for m_idx, m_el, gray_img, (bx1, by1, bx2, by2), mx1, mx2 in empty_chord_measures[:8]:
                sh = max(40, by2 - by1)
                snip = crop_to_data_url(
                    gray_img,
                    mx1 - 25,
                    max(0, int(by1 - 1.3 * sh)),
                    mx2 + 25,
                    min(gray_img.shape[0], int(by2 + 0.35 * sh)),
                )
                clarifications.append({
                    'id': f'clarify-{len(clarifications) + 1}',
                    'kind': 'chord',
                    'measureIndex': m_idx,
                    'measureNumber': m_el.get('number') or str(m_idx + 1),
                    'beatOffset': 0,
                    'ocrText': '',
                    'confidence': 0.0,
                    'candidates': ['C', 'Dm', 'Em', 'F', 'G', 'Am'],
                    'imageDataUrl': snip,
                })

    tree.write(out_path, encoding='utf-8', xml_declaration=True)
    return detected_tempo, clarifications


def run_omr_pipeline(
    input_paths: list[Path],
    out_xml_path: Path,
    homr_bin: Path | None = None,
    ocr: RapidOCR | None = None,
) -> dict:
    if homr_bin is None:
        sibling_homr = Path(sys.executable).resolve().parent / 'homr'
        homr_bin = sibling_homr if sibling_homr.exists() else (Path(__file__).resolve().parent.parent / '.venv' / 'bin' / 'homr')
    if ocr is None:
        ocr = RapidOCR()

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        raw_pages = []
        for idx, p in enumerate(input_paths, start=1):
            if p.suffix.lower() == '.pdf':
                prefix = tmp_dir / f'raw-{idx:02d}'
                subprocess.run(
                    ['pdftoppm', '-png', '-r', '300', str(p), str(prefix)],
                    check=True,
                )
                raw_pages.extend(sorted(tmp_dir.glob(f'raw-{idx:02d}-*.png')))
            else:
                raw_pages.append(p)

        if not raw_pages:
            raise RuntimeError('找不到可辨識的頁面影像')

        clean_pages = []
        for idx, p in enumerate(raw_pages, start=1):
            cp = tmp_dir / f'clean-{idx:02d}.png'
            clean_scan(p, cp)
            clean_pages.append(cp)

        page_infos = []
        page_xmls = []
        for idx, cp in enumerate(clean_pages):
            proc = subprocess.run(
                [str(homr_bin), str(cp), '--write-staff-positions', *(['--no-title'] if page_xmls else [])],
                capture_output=True,
                text=True,
            )
            page_xml = cp.with_suffix('.musicxml')
            if proc.returncode != 0 or not page_xml.exists():
                continue

            img = cv2.imread(str(cp))
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            h, w = gray.shape
            staffs = load_staffs(cp.with_suffix('.txt'), h, w)
            if not staffs:
                continue

            page_xmls.append(page_xml)
            tempo, chords_list, suspects_list, lyrics_list = extract_tempo_and_chords(ocr, img, staffs)
            page_infos.append((tempo, gray, staffs, chords_list, suspects_list, lyrics_list))

        if not page_xmls:
            raise RuntimeError('樂譜中未偵測到任何五線譜，請確認圖片清晰度或重新拍攝。')

        base_tree = ET.parse(page_xmls[0])
        base_root = base_tree.getroot()
        base_parts = base_root.findall('.//part')
        first_count = len(base_parts[0].findall('measure')) if base_parts else 0
        page_measure_counts = [first_count]
        next_num = first_count + 1

        for extra_xml in page_xmls[1:]:
            ex_tree = ET.parse(extra_xml)
            ex_parts = ex_tree.findall('.//part')
            if not ex_parts or len(ex_parts) != len(base_parts):
                continue
            ex_count = len(ex_parts[0].findall('measure'))
            page_measure_counts.append(ex_count)
            for p_idx, ex_part in enumerate(ex_parts):
                base_part = base_parts[p_idx]
                cur_num = next_num
                for m_idx, m_el in enumerate(ex_part.findall('measure')):
                    m_el.set('number', str(cur_num))
                    cur_num += 1
                    if m_idx == 0:
                        if m_el.find('print') is None:
                            m_el.insert(0, ET.Element('print', {'new-page': 'yes', 'new-system': 'yes'}))
                        else:
                            m_el.find('print').set('new-page', 'yes')
                    base_part.append(m_el)
            next_num += ex_count

        merged_xml = tmp_dir / 'merged.musicxml'
        base_tree.write(merged_xml, encoding='utf-8', xml_declaration=True)
        detected_tempo, clarifications = inject_enhancements(
            merged_xml, page_infos, page_measure_counts, out_xml_path
        )
        title = base_root.findtext('.//work/work-title') or input_paths[0].stem
        return {
            'musicxml': out_xml_path.read_text(encoding='utf-8'),
            'title': title,
            'tempo': detected_tempo,
            'pages_processed': len(page_xmls),
            'clarifications': clarifications,
        }


def main():
    ap = argparse.ArgumentParser(description='Run denoised homr + chord/tempo OCR pipeline')
    ap.add_argument('input', nargs='+', help='Path(s) to PDF or image')
    ap.add_argument('-o', '--output', required=True, help='Output .musicxml path')
    args = ap.parse_args()

    in_paths = [Path(p).resolve() for p in args.input]
    out_path = Path(args.output).resolve()
    result = run_omr_pipeline(in_paths, out_path)
    print(f"Tuned MusicXML saved to: {out_path}")
    print(f"Pages: {result['pages_processed']}, Tempo: {result['tempo']}, Clarifications: {len(result['clarifications'])}")
    for c in result['clarifications']:
        print(f"  - {c['id']} M{c['measureNumber']}@{c['beatOffset']}: ocr={c['ocrText']!r} ({c['confidence']}) -> {c['candidates']}")


if __name__ == '__main__':
    main()
