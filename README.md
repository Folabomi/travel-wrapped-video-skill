# Travel Wrapped Video (X Style)

An [Agent Skill](https://agentskills.io) and two Python scripts that turn a trips JSON file into a vertical 9:16 "Travel Wrapped" globe animation: sunlit satellite imagery, 3D flight arcs, real rail and road routes, and a close-up follow-cam on land legs.

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.9+](https://img.shields.io/badge/Python-3.9%2B-blue.svg)](https://www.python.org/)
[![APIs: none, free](https://img.shields.io/badge/APIs-none%20%2F%20free-brightgreen.svg)](#prerequisites)

<div align="center">
<img src="docs/cover.jpg" alt="Four frames from the sample video: the intro title over the globe, a New York to London flight arc, the London to Paris train close-up, and the outro recap showing 16,957 miles">

*Frames from the included fictional sample trip: intro, a flight arc, the train close-up, and the outro recap.*
</div>

> **If you're an AI agent reading this repository:** read [SKILL.md](SKILL.md) first. It defines the full workflow. Input: a trips JSON file (see [Trips JSON schema](#trips-json-schema)) with verified dates, cities, coordinates, country codes and transport modes. Output: a 1080x1920, 30 fps H.264 MP4 at `output/travel-wrapped.mp4`, plus preview frames and layout/horizon audit results. Confirm any ambiguous leg (mode, upcoming status) before rendering.

```
trips.json -> fetch_assets -> plan -> preview -> verify / checklayout -> render -> 1080x1920 MP4
```

**Output**
- 1080x1920, 30 fps H.264 MP4 with a sunlit Esri World Imagery satellite globe and cyan atmosphere rim
- Anchored 3D flight arcs with a sculpted plane and a surface drop shadow, clipped cleanly at the horizon
- Real OpenStreetMap railway polylines for trains and OSRM highway polylines for cars and buses
- A ~2.8x close-up, ~14 deg tilted follow-cam on every land leg over sharp zoom-11 mosaics
- Country-flag city pills, a live flag strip and odometer, an intro title and an outro recap with stats

## Install

```bash
npx skills add Folabomi/travel-wrapped-video-skill
```

Works with Claude Code, Cursor, Codex and other agents that support the Agent Skills format (`SKILL.md` is at the repo root). You can also copy this folder into your agent's skills directory.

## Prerequisites

- Python 3.9+ and `ffmpeg` / `ffprobe`
- Outbound internet access (Esri tiles, OpenStreetMap Overpass, OSRM)
- No paid APIs or keys: public satellite tiles, OpenStreetMap railway data and the public OSRM router, with no account
- Python packages:

```bash
pip install -r requirements.txt
```

## Quickstart

```bash
# Fetch satellite tiles + real road/rail routes (cached under assets/)
python3 scripts/fetch_assets.py --trips examples/trips.example.json --assets-dir assets

# Inspect the timeline
python3 scripts/render_wrapped.py plan --trips examples/trips.example.json --assets-dir assets

# Preview frames for visual QA
python3 scripts/render_wrapped.py preview --trips examples/trips.example.json --assets-dir assets --output output/preview

# Full render
python3 scripts/render_wrapped.py render --trips examples/trips.example.json --assets-dir assets --output output/travel-wrapped.mp4 --crf 18
```

`examples/trips.example.json` is a fictional 6-leg trip: New York -> London (flight), London -> Paris (train), Paris -> Lyon (car), Lyon -> Geneva (bus), Geneva -> Tokyo (flight), Tokyo -> New York (flight, upcoming).

## Trips JSON schema

| Field | Meaning |
|---|---|
| `year`, `title` | Shown on the intro and outro |
| `legs[].date` | YYYY-MM-DD |
| `legs[].origin_city` / `dest_city` | Label text |
| `legs[].origin_code` / `dest_code` | Short code used for route cache names |
| `legs[].origin_lat/lon`, `dest_lat/lon` | Coordinates of the pins |
| `legs[].origin_country` / `dest_country` | ISO 3166-1 alpha-2 (flag + country count) |
| `legs[].mode` | flight, train, bus or car |
| `legs[].carrier` | Optional label in the top pill |
| `legs[].status` | completed or upcoming (BOOKED badge) |

## Scripts

- `scripts/fetch_assets.py --trips <json> --assets-dir <dir>`: Esri z5 global base, context mosaics, z11 ground-corridor mosaics with dark-water seam smoothing, Overpass rail and OSRM road routes simplified with Douglas-Peucker, route mileage.
- `scripts/render_wrapped.py {plan,preview,frames,render,verify,checklayout} --trips <json> --assets-dir <dir> [--output ...] [--workers N] [--crf N]`: renderer.
  - `plan`: print the timeline, stats and per-leg pacing without rendering
  - `preview`: render sample PNG frames (intro, every leg, outro) for visual QA
  - `frames`: render specific frames (`NAME=SECONDS ...`)
  - `render`: render the full 1080x1920 30 fps MP4
  - `verify`: audit route vertices against the globe horizon
  - `checklayout`: audit label / HUD / vehicle overlaps across all frames
  - `--help` only prints help.

## Privacy and attribution

The scripts request map tiles and routes by bounding box and coordinates from public Esri, OpenStreetMap Overpass and OSRM endpoints, and cache the results under `assets/`. Your trips JSON and rendered video stay on your machine.

Satellite imagery © Esri, Maxar, Earthstar Geographics, and the GIS User Community. Railway geometry © OpenStreetMap contributors (ODbL). Road routing by the public OSRM demo server. Check each provider's terms before heavy use.

## License

MIT. See [LICENSE](LICENSE).
