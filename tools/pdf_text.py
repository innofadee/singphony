#!/usr/bin/env python3
"""Text-layer helpers for vector (engraved) PDFs, e.g. MuseScore / LilyPond / Sibelius exports.

When a PDF carries a real text layer, lyrics and measure-number labels can be read EXACTLY
(no OCR drop-outs such as 將 / 確 / 刻只因主我可得方向), with precise x-positions.
Everything here is best-effort: if the PDF is a scan (no text layer) the functions return empty
results and the caller falls back to raster OCR.
"""

from __future__ import annotations

import html
import re
import subprocess
import unicodedata
from pathlib import Path

PDF_PT_TO_PX_300DPI = 300.0 / 72.0

# CJK Radicals Supplement / Kangxi radicals that NFKC does not fold (e.g. ⺠ -> 民).
_EXTRA_FOLD = {'\u2ea0': '民', '\u2ec9': '糸'}

_WORD_RE = re.compile(
    r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">(.*?)</word>', re.S
)
_PAGE_RE = re.compile(r'<page width="([\d.]+)" height="([\d.]+)">(.*?)</page>', re.S)
_CJK_RE = re.compile(r'[\u3400-\u9fff]')


def fold_text(txt: str) -> str:
    txt = html.unescape(txt)
    txt = ''.join(_EXTRA_FOLD.get(c, c) for c in txt)
    # NFKC folds Kangxi radicals used by many PDF fonts: ⽣->生 ⼼->心 ⾒->見 ⽅->方 ⽗->父 ⼦->子
    return unicodedata.normalize('NFKC', txt)


def read_pdf_words(pdf: Path) -> list[list[tuple[float, float, float, float, str]]]:
    """Per page: [(x1, y1, x2, y2, text)] in PDF points (origin top-left)."""
    try:
        proc = subprocess.run(
            ['pdftotext', '-bbox', str(pdf), '-'], capture_output=True, text=True, check=True
        )
    except (OSError, subprocess.CalledProcessError):
        return []
    pages = []
    for _w, _h, body in _PAGE_RE.findall(proc.stdout):
        words = [
            (float(a), float(b), float(c), float(d), fold_text(t))
            for a, b, c, d, t in _WORD_RE.findall(body)
        ]
        pages.append(words)
    return pages


def split_word_into_syllables(x1: float, x2: float, text: str, tokenizer) -> list[tuple[float, str]]:
    """Distribute lyric syllable tokens of one text-layer word across its bbox.
    CJK chars weigh 1.0, punctuation 0.35, digits 0.5, Latin letters 0.5 (a Latin word is one run)."""
    runs: list[tuple[float, str | None]] = []  # (weight, text or None for non-lyric)
    i = 0
    while i < len(text):
        ch = text[i]
        if _CJK_RE.match(ch):
            runs.append((1.0, ch))
            i += 1
        elif ch.isalpha():
            j = i
            while j < len(text) and (text[j].isalpha() or text[j] in "'-"):
                j += 1
            word = text[i:j]
            runs.append((0.5 * len(word), word))
            i = j
        elif ch.isdigit():
            runs.append((0.5, None))
            i += 1
        else:
            runs.append((0.35, None))
            i += 1
    total = sum(w for w, _ in runs) or 1.0
    span = max(1.0, x2 - x1)
    out: list[tuple[float, str]] = []
    acc = 0.0
    for w, t in runs:
        c0, c1 = x1 + span * acc / total, x1 + span * (acc + w) / total
        acc += w
        if not t:
            continue
        toks = tokenizer(t)
        for k, tok in enumerate(toks):
            out.append((c0 + (c1 - c0) * (k + 0.5) / len(toks), tok))
    return out


def lyrics_per_staff(
    words: list[tuple[float, float, float, float, str]],
    staffs: list[tuple[int, int, int, int]],
    tokenizer,
    scale: float = PDF_PT_TO_PX_300DPI,
) -> list[list[tuple[float, str]]]:
    """Assign each text-layer lyric word to the nearest staff ABOVE it (pixel boxes of the 300-dpi render).
    Returns, per staff, [(x_px, syllable)] sorted by x."""
    per_staff: list[list[tuple[float, str]]] = [[] for _ in staffs]
    for x1, y1, x2, y2, text in words:
        if not (_CJK_RE.search(text) or re.search(r'[A-Za-z]{2,}', text)):
            continue
        cy = (y1 + y2) / 2.0 * scale
        best = None
        for si, (_bx1, by1, _bx2, by2) in enumerate(staffs):
            sh = max(40, by2 - by1)
            if by2 - 0.15 * sh <= cy <= by2 + 1.9 * sh and (best is None or by2 > staffs[best][3]):
                best = si
        if best is None:
            continue
        per_staff[best].extend(
            (x * scale, tok) for x, tok in split_word_into_syllables(x1, x2, text, tokenizer)
        )
    for lst in per_staff:
        lst.sort(key=lambda it: it[0])
    return per_staff


def has_text_layer(pages_words: list[list[tuple[float, float, float, float, str]]]) -> bool:
    n = sum(1 for words in pages_words for w in words if _CJK_RE.search(w[4]))
    return n >= 8


def system_number_labels(
    words: list[tuple[float, float, float, float, str]],
    staffs: list[tuple[int, int, int, int]],
    scale: float = PDF_PT_TO_PX_300DPI,
) -> list[int]:
    """Printed bar numbers that engraving software puts above the first bar of each system
    (small digits just above the top-left of a system). Ground truth for 'is my bar count right?'."""
    if not staffs:
        return []
    left = min(b[0] for b in staffs)
    out = []
    for x1, y1, x2, y2, text in words:
        if not text.isdigit() or len(text) > 3:
            continue
        xp, yp = x1 * scale, y2 * scale
        if not (left - 200 <= xp <= left + 120):
            continue
        # must sit within ~0.9 staff-heights above (or on) some staff top
        for _bx1, by1, _bx2, by2 in staffs:
            sh = max(40, by2 - by1)
            if by1 - 0.9 * sh <= yp <= by1 + 0.25 * sh:
                out.append((yp, int(text)))
                break
    out.sort()
    return [n for _, n in out]


def lyrics_by_part_label(page_words, tokenizer, n_vocal: int) -> list[list[str]]:
    """Expected lyric syllable sequence per vocal part, independent of the OMR staff detection:
    groups of consecutive instrument labels (S./A./T. ...) mark each system; a lyric word belongs to the
    nearest label ABOVE it. Only meaningful for scores that print short part labels on later systems."""
    out: list[list[str]] = [[] for _ in range(n_vocal)]
    for words in page_words:
        if not words:
            continue
        labels = sorted(
            ((w[1] + w[3]) / 2.0, w[4]) for w in words if re.fullmatch(r'[A-Za-z]{1,3}\.', w[4])
        )
        # drop piano-style labels (Pno.) and keep vocal rows in order of appearance
        vocal_rows = [(y, t) for y, t in labels if t.lower() not in ('pno.', 'pf.', 'p.', 'arr.', 'ed.', 'no.')]
        if not vocal_rows:
            continue
        # group by system: a new system starts when the label text repeats
        systems: list[list[float]] = []
        seen: set[str] = set()
        for y, t in vocal_rows:
            if t in seen:
                seen = set()
                systems.append([])
            if not systems:
                systems.append([])
            seen.add(t)
            systems[-1].append(y)
        for ys in systems:
            if len(ys) != n_vocal:
                continue
            ys = sorted(ys)
            buckets: list[list[tuple[float, str]]] = [[] for _ in ys]
            for x1, y1, x2, y2, text in words:
                if not (_CJK_RE.search(text) or re.search(r'[A-Za-z]{2,}', text)):
                    continue
                cy = (y1 + y2) / 2.0
                cands = [i for i, ly in enumerate(ys) if ly - 5 <= cy <= ly + 75]
                if not cands:
                    continue
                k = max(cands, key=lambda i: ys[i])
                buckets[k].extend(split_word_into_syllables(x1, x2, text, tokenizer))
            for k, b in enumerate(buckets):
                out[k].extend(tok.strip('-') for _x, tok in sorted(b, key=lambda it: it[0]))
    return out
