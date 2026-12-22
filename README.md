# Travel Wrapped Video (X Style) — Agent Skill

An [Agent Skill](https://agentskills.io) plus ready-to-run Python scripts that turn a list of trips into a vertical 9:16 "Travel Wrapped" globe animation in the style of the viral mult.dev / flew.world videos on X.

**What it builds**
- 1080×1920, 30 fps H.264 MP4 with a sunlit Esri World Imagery satellite globe and cyan atmosphere rim
- Anchored 3D flight arcs with a sculpted plane and a surface drop shadow, clipped cleanly at the horizon
- Real OpenStreetMap railway polylines for trains and OSRM highway polylines for cars and buses
- A ~2.8× close-up, ~14° tilted follow-cam on every land leg over sharp zoom-11 mosaics
- Country-flag city pills, a live flag strip and odometer, an intro title and an outro recap with stats

## Install the skill

`~bash
npx skills add Folabomi/travel-wrapped-video-skill
`~

This works with Claude Code, Cursor, Codex and other agents that support the Agent Skills format (the repo has `SKILL.md` at its root). You can also copy this folder into your agent's skills directory.

## Prerequisites

- Python 3.9+ and `ffmpeg` / `ffprobe`
- Outbound internet access (Esri tiles, OpenStreetMap Overpass, OSRM)
- Python packages:

`~bash
pip install -r requirements.txt
`~

## Quickstart

`~bash
# Fetch satellite tiles + real road/rail routes (cached under assets/)
python3 scripts/fetch_assets.py --trips examples/trips.example.json --assets-dir assets

# Inspect the timeline
python3 scripts/render_wrapped.py plan --trips examples/trips.example.json --assets-dir assets

# Preview frames for visual QA
python3 scripts/render_wrapped.py preview --trips examples/trips.example.json --assets-dir assets --output output/preview

# Full render
python3 scripts/render_wrapped.py render --trips examples/trips.example.json --assets-dir assets --output output/travel-wrapped.mp4 --crf 18
`~

`examples/trips.example.json` is a fictional 6-leg trip: New York → London (flight), London → Paris (train), Paris → Lyon (car), Lyon → Geneva (bus), Geneva → Tokyo (flight), Tokyo → New York (flight, upcoming).

### Trips JSON schema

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
- `scripts/render_wrapped.py {plan,preview,frames,render,verify,checklayout} --trips <json> --assets-dir <dir> [--output ...] [--workers N] [--crf N]`: renderer. `--help` only prints help.

## Recommended GitHub topics

`agent-skill`, `claude-skill`, `travel-wrapped`, `video-generation`

## Attribution

Satellite imagery © Esri, Maxar, Earthstar Geographics, and the GIS User Community. Railway geometry © OpenStreetMap contributors (ODbL). Road routing by the public OSRM demo server. Check each provider's terms before heavy use.

## License

MIT — see [LICENSE](LICENSE).
