#!/usr/bin/env python3
"""Shared pure-stdlib MusicXML chord helpers for Singphony CLI tools."""

from __future__ import annotations

import getpass
import json
import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

CHORD_RE = re.compile(
    r'^([A-G])([#b]?)'
    r'(maj9|maj7|maj|m\(maj7\)|mmaj7|min|m7b5|m9|m7|m6|madd9|m|'
    r'dim7|dim|aug|7sus4|9sus4|7sus2|sus4|sus2|sus|add9|add2|7|6|9|5)?'
    r'(?:/([A-G])([#b]?))?$'
)

KIND_MAP = {
    '': 'major',
    'maj': 'major',
    'm': 'minor',
    'min': 'minor',
    '7': 'dominant',
    'maj7': 'major-seventh',
    'maj9': 'major-ninth',
    'm7': 'minor-seventh',
    'm6': 'minor-sixth',
    'm9': 'minor-ninth',
    'm(maj7)': 'major-minor',
    'mmaj7': 'major-minor',
    'dim': 'diminished',
    'dim7': 'diminished-seventh',
    'm7b5': 'half-diminished',
    'aug': 'augmented',
    'sus4': 'suspended-fourth',
    'sus': 'suspended-fourth',
    'sus2': 'suspended-second',
    '7sus4': 'dominant',
    '9sus4': 'dominant-ninth',
    '7sus2': 'dominant',
    '5': 'power',
    '6': 'major-sixth',
    '9': 'dominant-ninth',
    'add9': 'major',
    'add2': 'major',
    'madd9': 'minor',
}

# Qualities whose exact spelling requires <kind text="..."> to round-trip cleanly
EXACT_TEXT_QUALITIES = {
    '7sus4', '9sus4', '7sus2', 'add9', 'add2', 'madd9', 'm(maj7)', 'maj9', 'm9', 'm6',
}

REVERSE_KIND_MAP = {
    'major': '',
    'minor': 'm',
    'dominant': '7',
    'major-seventh': 'maj7',
    'major-ninth': 'maj9',
    'minor-seventh': 'm7',
    'minor-sixth': 'm6',
    'minor-ninth': 'm9',
    'major-minor': 'm(maj7)',
    'diminished': 'dim',
    'diminished-seventh': 'dim7',
    'half-diminished': 'm7b5',
    'augmented': 'aug',
    'suspended-fourth': 'sus4',
    'suspended-second': 'sus2',
    'power': '5',
    'major-sixth': '6',
    'dominant-ninth': '9',
}

_QUALITY_ALIASES = {
    'maj': '',
    'min': 'm',
    'mmaj7': 'm(maj7)',
    'sus': 'sus4',
}


def normalize_chord_text(raw: str) -> str:
    """Normalize common notation/case variants (e.g. DSUS4 -> Dsus4, G/d -> G/D, Dsus -> Dsus4)."""
    txt = (raw or '').strip()
    if not txt:
        return ''
    txt = (
        txt.replace('♭', 'b')
        .replace('♯', '#')
        .replace('△7', 'maj7')
        .replace('Δ7', 'maj7')
        .replace('△', 'maj7')
        .replace('Δ', 'maj7')
        .replace('ø7', 'm7b5')
        .replace('ø', 'm7b5')
        .replace('°7', 'dim7')
        .replace('°', 'dim')
        .replace('+', 'aug')
    )
    txt = re.sub(r'\s+', '', txt)
    # Remove decorative parentheses around common suffixes like G(add9) or D(sus4), keep m(maj7)
    txt = re.sub(r'\((sus[24]?|add[29]|maj[79]?|m7b5|[79]sus[24]?)\)', r'\1', txt, flags=re.IGNORECASE)
    # Handle uppercase 'M7' / 'M9' before lowercasing quality
    txt = re.sub(r'^([A-Ga-g][#b]?)M(7|9)(?=/|$)', r'\1maj\2', txt)

    m = re.match(r'^([A-Ga-g][#b]?)([^/]*?)(?:/([A-Ga-g][#b]?))?$', txt)
    if not m:
        return txt
    root, qual, bass = m.groups()
    root_norm = root[0].upper() + root[1:]
    qual_low = (qual or '').lower()
    qual_norm = _QUALITY_ALIASES.get(qual_low, qual_low)
    bass_norm = f'/{bass[0].upper()}{bass[1:]}' if bass else ''
    return f'{root_norm}{qual_norm}{bass_norm}'


def parse_chord_match(raw: str) -> re.Match | None:
    norm = normalize_chord_text(raw)
    return CHORD_RE.match(norm) if norm else None


def split_chord_input(raw: str) -> list[str]:
    """Split user-entered chord input that may contain 1 or more chords (e.g. 'Bb Eb', 'Bbsus4, Bb')."""
    txt = (raw or '').strip().replace('♭', 'b').replace('♯', '#')
    if not txt:
        return []
    return [tok for tok in re.split(r'[\s,;|]+', txt) if tok]


def clean_song_title_from_filename(raw_title: str) -> str:
    """Strip leading catalog/hymnal codes (e.g. 'B161 保守我心', 'F053 天國在人間') while keeping actual title."""
    txt = (raw_title or '').strip()
    if not txt:
        return ''
    cleaned = re.sub(
        r'^(?:\[?[A-Za-z]{1,4}\s*[-]?\s*\d{1,4}[A-Za-z]?\]?|\d{1,4})\s*[-_.:：\s]+\s*(?=\S)',
        '',
        txt,
    ).strip()
    return cleaned or txt


def build_harmony_element(match: re.Match, offset_divs: int = 0) -> ET.Element:
    step, alter_str, quality_str, bass_step, bass_alter_str = match.groups()
    alter_map = {'#': '1', 'b': '-1'}
    qual_clean = _QUALITY_ALIASES.get(quality_str or '', quality_str or '')

    harm = ET.Element('harmony')
    root = ET.SubElement(harm, 'root')
    ET.SubElement(root, 'root-step').text = step
    if alter_str in alter_map:
        ET.SubElement(root, 'root-alter').text = alter_map[alter_str]

    kind = ET.SubElement(harm, 'kind')
    kind.text = KIND_MAP.get(qual_clean, 'major')
    if qual_clean in EXACT_TEXT_QUALITIES:
        kind.set('text', qual_clean)

    if qual_clean in ('add9', 'add2', 'madd9'):
        deg = ET.SubElement(harm, 'degree')
        ET.SubElement(deg, 'degree-value').text = '9' if '9' in qual_clean else '2'
        ET.SubElement(deg, 'degree-alter').text = '0'
        ET.SubElement(deg, 'degree-type').text = 'add'
    elif qual_clean in ('7sus4', '9sus4', '7sus2'):
        deg4 = ET.SubElement(harm, 'degree')
        ET.SubElement(deg4, 'degree-value').text = '4' if '4' in qual_clean else '2'
        ET.SubElement(deg4, 'degree-alter').text = '0'
        ET.SubElement(deg4, 'degree-type').text = 'add'
        deg3 = ET.SubElement(harm, 'degree')
        ET.SubElement(deg3, 'degree-value').text = '3'
        ET.SubElement(deg3, 'degree-alter').text = '0'
        ET.SubElement(deg3, 'degree-type').text = 'subtract'

    if bass_step:
        bass = ET.SubElement(harm, 'bass')
        ET.SubElement(bass, 'bass-step').text = bass_step
        if bass_alter_str in alter_map:
            ET.SubElement(bass, 'bass-alter').text = alter_map[bass_alter_str]

    if offset_divs > 0:
        ET.SubElement(harm, 'offset').text = str(offset_divs)
    return harm


def format_harmony_element(harm_el: ET.Element) -> str:
    step = (harm_el.findtext('root/root-step') or '').strip()
    if not step:
        return ''
    alter = int(float(harm_el.findtext('root/root-alter') or '0'))
    alt_str = '#' if alter > 0 else 'b' if alter < 0 else ''
    kind_el = harm_el.find('kind')
    kind_text = (kind_el.text or 'major').strip() if kind_el is not None and kind_el.text else 'major'
    text_attr = (kind_el.get('text') or '').strip() if kind_el is not None else ''
    if text_attr and CHORD_RE.match(f'{step}{alt_str}{text_attr}'):
        qual = text_attr
    else:
        qual = REVERSE_KIND_MAP.get(kind_text, '')
    bass_step = (harm_el.findtext('bass/bass-step') or '').strip()
    bass_str = ''
    if bass_step:
        b_alt = int(float(harm_el.findtext('bass/bass-alter') or '0'))
        b_alt_str = '#' if b_alt > 0 else 'b' if b_alt < 0 else ''
        bass_str = f'/{bass_step}{b_alt_str}'
    return f'{step}{alt_str}{qual}{bass_str}'


def load_library_songs(index_path: Path) -> list[dict]:
    index_path.parent.mkdir(parents=True, exist_ok=True)
    if not index_path.exists():
        index_path.write_text('{\n  "songs": []\n}\n', encoding='utf-8')
        return []
    data = json.loads(index_path.read_text(encoding='utf-8'))
    return data.get('songs', []) if isinstance(data, dict) else []


def save_library_songs(index_path: Path, songs: list[dict]) -> None:
    index_path.parent.mkdir(parents=True, exist_ok=True)
    index_path.write_text(
        json.dumps({'songs': songs}, ensure_ascii=False, indent=2) + '\n',
        encoding='utf-8',
    )


def delete_song_entry(root_dir: Path, index_path: Path, file_ref: str) -> tuple[list[dict], str]:
    songs = load_library_songs(index_path)
    removed_title = ''
    kept: list[dict] = []
    lib_resolved = (root_dir / 'library').resolve()
    for s in songs:
        if isinstance(s, dict) and s.get('file') == file_ref and not removed_title:
            removed_title = s.get('title') or file_ref
            target = (root_dir / file_ref).resolve()
            if target.parent == lib_resolved and target.exists():
                target.unlink()
            continue
        kept.append(s)
    if not removed_title:
        raise ValueError(f'在曲庫索引找不到歌曲：{file_ref}')
    save_library_songs(index_path, kept)
    return kept, removed_title


def move_song_entry(index_path: Path, file_ref: str, direction: str) -> list[dict]:
    songs = load_library_songs(index_path)
    idx = next((i for i, s in enumerate(songs) if isinstance(s, dict) and s.get('file') == file_ref), -1)
    if idx < 0:
        raise ValueError(f'找不到歌曲：{file_ref}')
    if direction == 'up' and idx > 0:
        songs[idx - 1], songs[idx] = songs[idx], songs[idx - 1]
    elif direction == 'down' and idx + 1 < len(songs):
        songs[idx + 1], songs[idx] = songs[idx], songs[idx + 1]
    save_library_songs(index_path, songs)
    return songs


def _read_dotenv_password(env_path: Path) -> str:
    if not env_path.exists():
        return ''
    for raw in env_path.read_text(encoding='utf-8').splitlines():
        line = raw.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, val = line.split('=', 1)
        if key.strip() != 'SINGPHONY_PASSWORD':
            continue
        val = val.strip()
        if len(val) >= 2 and val[0] == '"' and val[-1] == '"':
            val = val[1:-1].replace('\\\\', '\\').replace('\\"', '"')
        elif len(val) >= 2 and val[0] == "'" and val[-1] == "'":
            val = val[1:-1]
        return val
    return ''


def _format_dotenv_value(val: str) -> str:
    if re.fullmatch(r'[A-Za-z0-9_@./+-]+', val):
        return val
    escaped = val.replace('\\', '\\\\').replace('"', '\\"')
    return f'"{escaped}"'


def _save_dotenv_password(env_path: Path, password: str) -> None:
    entry = f'SINGPHONY_PASSWORD={_format_dotenv_value(password)}'
    lines: list[str] = []
    if env_path.exists():
        lines = env_path.read_text(encoding='utf-8').splitlines()
        while lines and lines[-1] == '':
            lines.pop()
        replaced = False
        for i, raw in enumerate(lines):
            trimmed = raw.strip()
            if trimmed and not trimmed.startswith('#') and '=' in trimmed:
                if trimmed.split('=', 1)[0].strip() == 'SINGPHONY_PASSWORD':
                    lines[i] = entry
                    replaced = True
                    break
        if not replaced:
            lines.append(entry)
    else:
        lines.append(entry)
    env_path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
    try:
        os.chmod(env_path, 0o600)
    except OSError:
        pass


def ensure_vault_password(root_dir: Path) -> None:
    """Ensure SINGPHONY_PASSWORD is available via env or .env, prompting once on TTY."""
    if os.environ.get('SINGPHONY_PASSWORD'):
        return
    env_path = root_dir / '.env'
    if _read_dotenv_password(env_path):
        return
    if not sys.stdin.isatty():
        raise RuntimeError(
            '未設定曲庫加密密碼：請於專案根目錄建立 .env 並加入 SINGPHONY_PASSWORD=你的密碼，'
            '或設定 SINGPHONY_PASSWORD 環境變數後重試。'
        )
    pwd = getpass.getpass('首次加密曲庫，請設定加密密碼：')
    if not pwd:
        raise RuntimeError('密碼不能為空。')
    confirm = getpass.getpass('請再輸入一次密碼確認：')
    if confirm != pwd:
        raise RuntimeError('兩次輸入的密碼不一致。')
    _save_dotenv_password(env_path, pwd)
    print('已將 SINGPHONY_PASSWORD 儲存至 .env（日後將自動讀取）。')


def git_publish_library(root_dir: Path, commit_message: str) -> bool:
    encrypt_script = root_dir / 'tools' / 'encrypt_library.mjs'
    if not encrypt_script.exists():
        raise FileNotFoundError(f'找不到加密腳本：{encrypt_script}')
    ensure_vault_password(root_dir)
    enc_res = subprocess.run(
        ['node', str(encrypt_script)],
        cwd=str(root_dir),
        capture_output=True,
        text=True,
    )
    if enc_res.returncode != 0:
        detail = (enc_res.stderr or enc_res.stdout or '').strip()
        raise RuntimeError(detail or f'加密失敗（exit code {enc_res.returncode}）')
    if enc_res.stdout.strip():
        print(enc_res.stdout.strip())
    subprocess.run(['git', '-C', str(root_dir), 'add', '-A', 'library-enc/'], check=True)
    diff_check = subprocess.run(['git', '-C', str(root_dir), 'diff', '--cached', '--quiet'])
    if diff_check.returncode == 0:
        return False
    subprocess.run(['git', '-C', str(root_dir), 'commit', '-m', commit_message], check=True)
    subprocess.run(['git', '-C', str(root_dir), 'pull', '--rebase', 'origin', 'main'], check=False)
    subprocess.run(['git', '-C', str(root_dir), 'push', 'origin', 'main'], check=True)
    return True


# Characters OCR commonly returns instead of the flat sign ('b') right after a chord root letter.
_FLAT_CONFUSIONS = '6β♭ЬhH8Bl1|5'
# Suffix typos -> canonical suffix (matched case-insensitively on the whole quality string).
_SUFFIX_FIXES = [
    (r's[uüv][s5$]+[4aAqQ]?', 'sus4'),       # su54 / sus4 / susA / sU54 / sus
    (r'[s5$]u[s5$][4aAqQ]', 'sus4'),
    (r's[uv]s[24]', None),                    # keep sus2/sus4 as typed
    (r'add[9qQg]', 'add9'),
    (r'ad[dc]2', 'add2'),
    (r'ma[jy]7', 'maj7'),
    (r'm7[b6]5', 'm7b5'),
]


def _is_unsafe_ocr_rule_key(sim_key: str) -> bool:
    """Reject global OCR rule keys that are themselves valid/bare chord tokens (e.g. 'B', 'AM')."""
    if not sim_key:
        return True
    if len(sim_key) <= 1:
        return True
    # Uppercase 'AM' is ambiguous with real 'Am' chord; bare roots/chords should never be globally rewritten
    if parse_chord_match(sim_key) is not None:
        return True
    if re.fullmatch(r'[A-Ga-g][#b]?[Mm]?', sim_key):
        return True
    return False


def repair_chord_ocr(raw: str) -> list[str]:
    """Return valid canonical chord strings recovered from a garbled OCR token (best first).

    Handles: flat sign read as 6/8/B/h/..., uppercase 'SUS4', 'su54'/'susA', 'addq'/'addg',
    truncated parenthetical suffixes like 'Ab(sus' / 'D(SuS', slash '1'/'l'/'|',
    fullwidth chars, stray punctuation. Never returns strings that fail CHORD_RE.
    """
    txt = (raw or '').strip()
    if not txt:
        return []
    txt = txt.replace('♭', 'b').replace('♯', '#').replace('／', '/').replace('（', '(').replace('）', ')')
    txt = re.sub(r'[\s_.,;:`\'’]+', '', txt)
    # Strip balanced or truncated trailing parentheses around chord suffixes: Ab(Sus -> Absus, Db(addg) -> Dbaddg
    txt = re.sub(r'\(([A-Za-z0-9#b]+)\)?$', r'\1', txt)
    out: list[str] = []

    def push(c: str) -> None:
        n = normalize_chord_text(c)
        if n and CHORD_RE.match(n) and n not in out:
            out.append(n)

    push(txt)
    if out:
        return out
    # Slash confusion: split on 1/l/I/| between a chord and a root note (G1D -> G/D)
    slash_variants = {txt}
    m = re.match(r'^(.*?[A-Ga-g][#b]?.*?)[1lI|]([A-Ga-g][#b]?)$', txt)
    if m:
        slash_variants.add(f'{m.group(1)}/{m.group(2)}')
    for v in list(slash_variants):
        if '/' in v:
            head, _, tail = v.partition('/')
        else:
            head, tail = v, ''
        if not head or head[0].upper() not in 'ABCDEFG':
            continue
        root_letter = head[0].upper()
        rest = head[1:]
        accidental_opts = ['']
        if rest and rest[0] in _FLAT_CONFUSIONS + 'b#':
            accidental_opts = ['b' if rest[0] in _FLAT_CONFUSIONS + 'b' else '#', '']
        for acc in accidental_opts:
            qual = rest[1:] if (acc and rest and rest[0] in _FLAT_CONFUSIONS + 'b#') else rest
            q = qual
            for pat, repl in _SUFFIX_FIXES:
                q2 = re.sub(rf'(?i)^{pat}$', repl, q) if repl else q
                if q2 != q:
                    q = q2
                    break
            for tail_fix in ([tail] if not tail else [tail, tail.replace('6', 'b').replace('8', 'B')]):
                push(f'{root_letter}{acc}{q}' + (f'/{tail_fix}' if tail_fix else ''))
    return out


DEFAULT_OCR_RULES_PATH = Path(__file__).resolve().parent / 'ocr_rules.json'


def ocr_similarity_key(ocr_text: str) -> str:
    """Normalize an OCR snippet into a stable key for grouping similar ambiguities."""
    raw = (ocr_text or '').strip()
    if not raw:
        return ''
    cleaned = raw.replace('♭', 'b').replace('♯', '#').replace('／', '/')
    return re.sub(r'[\s_.,;:`\'’]+', '', cleaned)


def load_ocr_rules(rules_path: Path = DEFAULT_OCR_RULES_PATH) -> dict[str, str]:
    if not rules_path.exists():
        return {}
    try:
        data = json.loads(rules_path.read_text(encoding='utf-8'))
        if isinstance(data, dict):
            return {
                str(k): str(v)
                for k, v in data.items()
                if isinstance(k, str)
                and k
                and isinstance(v, str)
                and v
                and not _is_unsafe_ocr_rule_key(k)
            }
    except Exception:
        pass
    return {}


def save_ocr_rules(rules: dict[str, str], rules_path: Path = DEFAULT_OCR_RULES_PATH) -> None:
    if not rules:
        return
    rules_path.parent.mkdir(parents=True, exist_ok=True)
    rules_path.write_text(json.dumps(rules, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def remember_ocr_decisions(
    clarifications: list[dict],
    decisions: dict[str, str],
    rules_path: Path = DEFAULT_OCR_RULES_PATH,
) -> int:
    """Persist non-empty OCR -> chord corrections for future score imports."""
    if not clarifications or not decisions:
        return 0
    rules = load_ocr_rules(rules_path)
    added = 0
    for item in clarifications:
        chord_raw = (decisions.get(item.get('id', '')) or '').strip()
        tokens = split_chord_input(chord_raw)
        if len(tokens) != 1:
            continue
        chord = tokens[0]
        if not CHORD_RE.match(normalize_chord_text(chord)):
            continue
        sim_key = item.get('similarityKey') or ocr_similarity_key(item.get('ocrText', ''))
        if not sim_key or _is_unsafe_ocr_rule_key(sim_key):
            continue
        norm_chord = normalize_chord_text(chord)
        if rules.get(sim_key) != norm_chord:
            rules[sim_key] = norm_chord
            added += 1
    if added > 0:
        save_ocr_rules(rules, rules_path)
    return added
