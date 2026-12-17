#!/usr/bin/env python3
"""Shared pure-stdlib MusicXML chord helpers for Singphony CLI tools."""

from __future__ import annotations

import json
import re
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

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

REVERSE_KIND_MAP = {
    'major': '',
    'minor': 'm',
    'dominant': '7',
    'major-seventh': 'maj7',
    'minor-seventh': 'm7',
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


def build_harmony_element(match: re.Match, offset_divs: int = 0) -> ET.Element:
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


def format_harmony_element(harm_el: ET.Element) -> str:
    step = (harm_el.findtext('root/root-step') or '').strip()
    if not step:
        return ''
    alter = int(float(harm_el.findtext('root/root-alter') or '0'))
    alt_str = '#' if alter > 0 else 'b' if alter < 0 else ''
    kind_text = (harm_el.findtext('kind') or 'major').strip()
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


def git_publish_library(root_dir: Path, commit_message: str) -> bool:
    subprocess.run(['git', '-C', str(root_dir), 'add', '-A', 'library/'], check=True)
    diff_check = subprocess.run(['git', '-C', str(root_dir), 'diff', '--cached', '--quiet'])
    if diff_check.returncode == 0:
        return False
    subprocess.run(['git', '-C', str(root_dir), 'commit', '-m', commit_message], check=True)
    subprocess.run(['git', '-C', str(root_dir), 'pull', '--rebase', 'origin', 'main'], check=False)
    subprocess.run(['git', '-C', str(root_dir), 'push', 'origin', 'main'], check=True)
    return True
