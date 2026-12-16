#!/usr/bin/env python3
"""
Singphony OMR Enhancement Pipeline:
1. Renders PDF (if needed) at 300 DPI via pdftoppm.
2. Removes isolated photocopy speckle noise (area <= 9 px) & normalizes contrast.
3. Runs `homr` with `--write-staff-positions` to produce base MusicXML + staff boxes.
4. Uses RapidOCR on cropped strips above each staff to extract printed chord symbols & tempo.
5. Maps chords to measures/beats via vertical barline detection and injects <harmony> & <sound tempo>.
"""

import argparse
import os
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path

import cv2
import numpy as np
from rapidocr import RapidOCR

CHORD_RE = re.compile(
    r'^([A-G])([#b]?)(maj7|maj|min|m7b5|m7|m|dim7|dim|aug|sus4|sus2|add9|7|6|9|5)?(?:/([A-G])([#b]?))?$'
)

KIND_MAP = {
    '': 'major',
    'maj': 'major',
    'm': 'minor',
    'min': 'minor',
    '7': 'dominant',
    'maj7': 'major-seventh',
    'm7': 'minor-seventh',
    'dim': 'diminished',
    'dim7': 'diminished-seventh',
    'm7b5': 'half-diminished',
    'aug': 'augmented',
    'sus4': 'suspended-fourth',
    'sus2': 'suspended-second',
    '5': 'power',
    '6': 'major-sixth',
    '9': 'dominant-ninth',
    'add9': 'major',
}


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
    return staffs


def detect_barlines(gray: np.ndarray, box: tuple[int, int, int, int], expected_count: int | None = None) -> list[int]:
    x1, y1, x2, y2 = box
    margin = max(2, int((y2 - y1) * 0.08))
    roi = gray[y1 + margin : max(y1 + margin + 5, y2 - margin), x1:x2]
    _, inv = cv2.threshold(roi, 185, 255, cv2.THRESH_BINARY_INV)
    col_ratio = inv.mean(axis=0) / 255.0
    min_bar_x = x1 + int(0.05 * (x2 - x1))

    best_bars = None
    for thr in (0.90, 0.84, 0.76, 0.68):
        cols = np.where(col_ratio >= thr)[0]
        bars = []
        for c in cols:
            gx = int(x1 + c)
            if gx <= min_bar_x:
                continue
            if not bars or gx - bars[-1] > 45:
                bars.append(gx)
        if not bars or (x2 - bars[-1]) > int(0.04 * (x2 - x1)):
            bars.append(x2)
        if expected_count is not None and len(bars) == expected_count:
            return bars
        if best_bars is None or (
            expected_count is not None and abs(len(bars) - expected_count) < abs(len(best_bars) - expected_count)
        ):
            best_bars = bars
    return best_bars or [x2]


def extract_tempo_and_chords(ocr: RapidOCR, img: np.ndarray, staffs):
    h, w = img.shape[:2]
    tempo = None

    # Check top header region for tempo like "= 66"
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
    for (x1, y1, x2, y2) in staffs:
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
        if res and res.txts:
            for box, txt, score in zip(res.boxes, res.txts, res.scores):
                raw = txt.strip().replace('♭', 'b').replace('♯', '#')
                if raw.startswith('(') and raw.endswith(')'):
                    continue
                cleaned = re.sub(r'^\d+\s*', '', raw).replace(' ', '')
                m = CHORD_RE.match(cleaned)
                if m and score > 0.45:
                    cx = sum(pt[0] for pt in box) / 4.0 - 20 + pad_x1
                    chords.append((float(cx), m))
        chords.sort(key=lambda c: c[0])
        staff_chords.append(chords)

    return tempo, staff_chords


def build_harmony_element(match: re.Match, offset_divs: int) -> ET.Element:
    step, alter_str, quality_str, bass_step, bass_alter_str = match.groups()
    alter_map = {'#': '1', 'b': '-1'}

    harm = ET.Element('harmony')
    root = ET.SubElement(harm, 'root')
    ET.SubElement(root, 'root-step').text = step
    if alter_str in alter_map:
        ET.SubElement(root, 'root-alter').text = alter_map[alter_str]

    kind = ET.SubElement(harm, 'kind')
    kind.text = KIND_MAP.get(quality_str or '', 'major')

    if bass_step:
        bass = ET.SubElement(harm, 'bass')
        ET.SubElement(bass, 'bass-step').text = bass_step
        if bass_alter_str in alter_map:
            ET.SubElement(bass, 'bass-alter').text = alter_map[bass_alter_str]

    if offset_divs > 0:
        ET.SubElement(harm, 'offset').text = str(offset_divs)
    return harm


def inject_enhancements(xml_path: Path, page_infos, page_measure_counts, out_path: Path):
    tree = ET.parse(xml_path)
    root = tree.getroot()
    part = root.find('.//part')
    if part is None:
        tree.write(out_path, encoding='utf-8', xml_declaration=True)
        return

    measures = part.findall('measure')
    # Determine exact page-start measure indices from per-page MusicXML counts
    page_starts = set()
    if len(page_measure_counts) > 1 and sum(page_measure_counts) == len(measures):
        acc = 0
        for cnt in page_measure_counts[:-1]:
            acc += cnt
            page_starts.add(acc)

    # Group measures into visual systems using <print new-system="yes"/> or page boundaries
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

    # Flatten staffs across pages
    all_staff_data = []
    detected_tempo = None
    for tempo, gray, staffs, chords_list in page_infos:
        if detected_tempo is None and tempo is not None:
            detected_tempo = tempo
        for box, chords in zip(staffs, chords_list):
            all_staff_data.append((gray, box, chords))

    # Inject tempo in M1
    if detected_tempo and measures:
        sound = ET.Element('sound', tempo=str(detected_tempo))
        measures[0].insert(0, sound)

    # Track divisions and beats per measure
    divisions = 4
    beats = 4
    sys_cursor = 0
    for sys_measures in systems:
        if sys_cursor >= len(all_staff_data):
            break
        gray, box, chords = all_staff_data[sys_cursor]
        sys_cursor += 1
        x1, _, x2, _ = box
        n_m = len(sys_measures)
        bars = detect_barlines(gray, box, expected_count=n_m)

        # Build measure X intervals [left_x, right_x] weighted by measure duration if barlines mismatch
        start_x = x1 + int(0.06 * (x2 - x1))
        if len(bars) == n_m:
            edges = [start_x] + bars
        else:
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

        for m_idx, m_el in enumerate(sys_measures):
            div_el = m_el.find('attributes/divisions')
            if div_el is not None and div_el.text:
                divisions = max(1, int(float(div_el.text)))
            beats_el = m_el.find('attributes/time/beats')
            if beats_el is not None and beats_el.text:
                beats = max(1, int(beats_el.text))

            mx1, mx2 = edges[m_idx], edges[m_idx + 1]
            # Pick chords falling in this measure's X span
            left_tol = 45 if m_idx == 0 else 22
            m_chords = [
                (cx, match)
                for (cx, match) in chords
                if (mx1 - left_tol) <= cx < (mx2 - 18)
            ]
            # Remove matched chords so they don't match twice
            chords = [c for c in chords if c not in m_chords]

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

    tree.write(out_path, encoding='utf-8', xml_declaration=True)


def main():
    ap = argparse.ArgumentParser(description='Run denoised homr + chord/tempo OCR pipeline')
    ap.add_argument('input', help='Path to PDF or image')
    ap.add_argument('-o', '--output', required=True, help='Output .musicxml path')
    args = ap.parse_args()

    in_path = Path(args.input).resolve()
    out_path = Path(args.output).resolve()
    homr_bin = Path(__file__).resolve().parent.parent / '.venv' / 'bin' / 'homr'

    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        if in_path.suffix.lower() == '.pdf':
            subprocess.run(
                ['pdftoppm', '-png', '-r', '300', str(in_path), str(tmp_dir / 'raw')],
                check=True,
            )
            raw_pages = sorted(tmp_dir.glob('raw-*.png'))
        else:
            raw_pages = [in_path]

        clean_pages = []
        for idx, p in enumerate(raw_pages, start=1):
            cp = tmp_dir / f'clean-{idx:02d}.png'
            clean_scan(p, cp)
            clean_pages.append(cp)

        ocr = RapidOCR()
        page_infos = []
        page_xmls = []
        for idx, cp in enumerate(clean_pages):
            subprocess.run(
                [str(homr_bin), str(cp), '--write-staff-positions', *(['--no-title'] if idx > 0 else [])],
                check=True,
            )
            page_xml = cp.with_suffix('.musicxml')
            page_xmls.append(page_xml)
            img = cv2.imread(str(cp))
            gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
            h, w = gray.shape
            staffs = load_staffs(cp.with_suffix('.txt'), h, w)
            tempo, chords_list = extract_tempo_and_chords(ocr, img, staffs)
            page_infos.append((tempo, gray, staffs, chords_list))

        # Merge per-page MusicXML cleanly while recording exact page-start measure indices
        base_tree = ET.parse(page_xmls[0])
        base_root = base_tree.getroot()
        base_part = base_root.find('.//part')
        page_measure_counts = [len(base_part.findall('measure')) if base_part is not None else 0]
        next_num = page_measure_counts[0] + 1

        for extra_xml in page_xmls[1:]:
            ex_tree = ET.parse(extra_xml)
            ex_part = ex_tree.find('.//part')
            if ex_part is None or base_part is None:
                continue
            ex_measures = ex_part.findall('measure')
            page_measure_counts.append(len(ex_measures))
            for m_idx, m_el in enumerate(ex_measures):
                m_el.set('number', str(next_num))
                next_num += 1
                if m_idx == 0:
                    if m_el.find('print') is None:
                        m_el.insert(0, ET.Element('print', {'new-page': 'yes', 'new-system': 'yes'}))
                    else:
                        m_el.find('print').set('new-page', 'yes')
                base_part.append(m_el)

        merged_xml = tmp_dir / 'merged.musicxml'
        base_tree.write(merged_xml, encoding='utf-8', xml_declaration=True)
        inject_enhancements(merged_xml, page_infos, page_measure_counts, out_path)
        print(f'Tuned MusicXML saved to: {out_path}')


if __name__ == '__main__':
    main()
