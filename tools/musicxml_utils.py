#!/usr/bin/env python3
"""Shared pure-stdlib MusicXML chord helpers for Singphony CLI tools."""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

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
