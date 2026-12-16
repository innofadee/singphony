# Singphony

A static PWA (Progressive Web App) for learning to sing from choir/lead sheets using interactive part-selectable Web Audio playback, chord backing, and A-B measure looping.

## Features

- Play published scores from `library/` (hosted via GitHub Pages)
- Multi-part (e.g., SATB choir / vocal + piano) selection, solo/mute, and volume mixing
- Auto-generated chord accompaniment
- Adjustable BPM & transpose
- Measure-based A-B loop practice with vocal-entry / section quick-jump cues

## Adding Songs (Local OMR Pipeline)

Process PDFs, images, or `.musicxml` files locally and push them to `library/`:

```bash
python3 tools/add_song.py <score.pdf|image.png|score.musicxml> [--title "Song Title"] [--push]
```

## Local Preview

```bash
python3 -m http.server 8080
```
