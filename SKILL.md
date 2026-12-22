---
name: travel-wrapped-video-x-style
description: Build a vertical 9:16 "Travel Wrapped" globe animation video in the viral X (mult.dev / flew.world) style from a verified list of trips, with sunlit Esri satellite imagery, anchored 3D flight arcs, real OSM rail and OSRM road polylines, and a ~3x close-up follow-cam zoom on land journeys. Use when someone wants a year-in-travel or trip recap video.
license: MIT
---

# Travel Wrapped Video (X Style)

Build a vertical 9:16 (1080×1920, 30 fps, H.264 MP4) "Travel Wrapped" globe animation modeled on the viral mult.dev and flew.world videos shared on X—using high-resolution sunlit satellite imagery, 3D-style vehicles with surface shadows, real-world road and rail polylines with close-up follow-cam zoom for land journeys, country-flag city pills, a live flag strip, and a minimalist floating HUD.

This repository bundles a working, generalized implementation:

- `scripts/fetch_assets.py` downloads and caches the satellite tiles and real ground routes.
- `scripts/render_wrapped.py` renders preview frames, runs layout audits, and encodes the MP4.
- `examples/trips.example.json` is a fictional 6-leg itinerary you can render as a smoke test.

All paths below are relative to this skill's directory (the folder that contains this SKILL.md).

## Requirements to Reproduce
- **Agent & environment:** A coding agent (or a person) with a Linux/macOS shell, **Python 3.9+**, `ffmpeg`/`ffprobe`, and outbound internet access to fetch Esri World Imagery tiles, OpenStreetMap Overpass railway geometries, and OSRM driving routes.
- **Python packages:** `pip install -r requirements.txt` (`numpy`, `Pillow`, `requests`).
- **Fonts:** Inter is used when installed; otherwise the renderer falls back to Noto Sans, DejaVu Sans, Liberation Sans or Arial, or any font passed with `--font`.
- **Compute:** A full render of a ~40 s video takes roughly 5–15 minutes on 6–8 CPU cores. Peak memory grows with the size of the zoom-11 ground mosaics (long corridors are split into pieces automatically).
- Because the renderer and asset fetcher are bundled, the agent does not need to write the globe projection, tile blending, camera or HUD code from scratch: it prepares the trips JSON, runs the two scripts, and does QA.

## Quickstart (bundled scripts)
```bash
pip install -r requirements.txt

# 1. Download + cache satellite tiles and real road/rail routes
python3 scripts/fetch_assets.py --trips examples/trips.example.json --assets-dir assets

# 2. Check the timeline and stats (no rendering)
python3 scripts/render_wrapped.py plan --trips examples/trips.example.json --assets-dir assets

# 3. Render preview PNG frames for visual QA
python3 scripts/render_wrapped.py preview --trips examples/trips.example.json --assets-dir assets --output output/preview

# 4. Render the full 1080x1920 30 fps MP4 (CRF 18 master)
python3 scripts/render_wrapped.py render --trips examples/trips.example.json --assets-dir assets --output output/travel-wrapped.mp4 --workers 8 --crf 18

# Optional audits
python3 scripts/render_wrapped.py verify --trips examples/trips.example.json --assets-dir assets
python3 scripts/render_wrapped.py checklayout --trips examples/trips.example.json --assets-dir assets
```
Every script uses argparse: `--help` (and calling `render_wrapped.py` with no subcommand) only prints help and exits 0. `render` refuses to overwrite an existing MP4 unless `--overwrite` is passed, so keep earlier cuts as backups.

## Inputs to Gather First
1. **Verified chronological legs** for the target year (from email confirmations, calendar/flight-tracker sync, or a user-provided list). Write them as a trips JSON with this schema:

```json
{
  "year": 2026,
  "title": "A Year in Motion",
  "legs": [
    {
      "date": "2026-03-14",
      "origin_city": "New York", "origin_code": "JFK",
      "origin_lat": 40.6413, "origin_lon": -73.7781, "origin_country": "US",
      "dest_city": "London", "dest_code": "LHR",
      "dest_lat": 51.4700, "dest_lon": -0.4543, "dest_country": "GB",
      "mode": "flight",
      "carrier": "Transatlantic Air TA100",
      "status": "completed"
    }
  ]
}
```
   - `mode`: `flight` | `train` | `bus` | `car`. `status`: `completed` | `upcoming` (upcoming legs get a subtle BOOKED badge).
   - `*_country`: ISO 3166-1 alpha-2 code (drives the flag and the country count). `carrier` is optional.
   - Latitude/longitude can be the airport, station or city centre; ground routes are snapped onto the pins.
   - Confirm exclusions and exact land-transport modes with the user before rendering: cancelled bookings, companion-only flights, next-year return legs, missed trains replaced by bus/car, and whether regional trips were driven by car vs rail/bus. Never leave any ground leg as unknown.
   - Never print confirmation codes, ticket numbers, passport numbers, or personal IDs on screen. Do not put them in `carrier` or `title`.
2. **Summary stats** are derived directly from the legs by the renderer:
   - Total miles (haversine great-circle distance for flights + actual road/rail polyline distance for ground legs), flights count, ground legs count, unique countries visited (ISO-2 codes), unique cities, continents, longest leg, and Earth-circumference multiple (total_miles / 24901).

## Visual Design Standards (Viral X Look)
- **Sunlit multi-resolution satellite globe:**
  - Do NOT zoom deeply into a single low-res global texture. Combine a sunlit global satellite base (Esri World Imagery zoom 5, reprojected to an 8192×4096 equirectangular texture) with cached high-resolution regional satellite mosaics blended per-pixel without seams, plus a bright daytime cyan-blue atmospheric horizon rim.
  - **Land-corridor tile lesson:** Use **zoom-11** Esri regional mosaics for close-up ground corridors so coastlines and highways stay razor-sharp at 3× zoom. Check tiles before rendering: skip zoom-12 if the provider shows patchwork seams, and smooth dark-water tile seams (e.g. bays/sounds) when stitching regional mosaics. `fetch_assets.py` does both: z11 ground mosaics, split into pieces for long corridors, with dark-water seam smoothing.
- **Anchored 3D flight arcs (zero floating routes):** Project flight paths on elevated 3D parabolic arcs that smoothly taper into the globe surface and clip cleanly at the horizon—never allow route lines to float into space past the limb.
- **Real-world ground polylines (never straight lines for land trips):**
  - Fetch and cache actual geographic polylines (`assets/routes/`) for every ground corridor:
    - **Rail legs:** Query OpenStreetMap Overpass for the real railway corridor (e.g. coastal/intercity rail tracks between stations) so the track hugs the actual shoreline or rail bed and visibly separates from nearby highways.
    - **Road & bus legs:** Query OSRM (`router.project-osrm.org/route/v1/driving/...?overview=full&geometries=geojson`) for the actual highway route (interstates, border crossings, turnpikes).
  - Lightly simplify polylines (Douglas-Peucker to ~120–250 points) so curves stay smooth and rendering stays fast, clamp ground paths to the globe surface (alt = 0), and rotate each ground vehicle smoothly along the local polyline tangent.
  - If a rail lookup fails, the fetcher falls back to the OSRM road route and prints a warning; the renderer warns if a ground leg has no cached route and draws a straight surface line—treat that warning as a bug to fix before delivery.
- **Distinct vehicles & proportional close-up styling:**
  - **Flight:** Sculpted white airplane icon directly on the route (no bulky circle badge) with an altitude-scaled dark drop shadow projected onto the Earth surface, glowing orange-gold arc, and dashed ground track.
  - **Train:** Top-down train icon with contact shadow on an emerald rail track with crossties following the real railway polyline.
  - **Bus:** Top-down bus icon on a cyan dashed highway trail following the real road polyline.
  - **Car:** Top-down car icon on a coral road trail following the real highway polyline.
  - Scale ground route width, rail crossties, and vehicle icon size gently as the camera zooms in (capped around ~1.3×) so they stay crisp and balanced up close without looking chunky.
- **Camera choreography & land-travel zoom:**
  - **Flights:** Dynamic chase camera with smooth ease-in/out; zoom out over oceans/long-haul legs.
  - **Land legs (key lesson):** Smoothly dive **2.8–3.2× closer** than whole-corridor framing with a slight ~14° tilt follow-cam tracking the moving train, bus, or car along the curves, then smoothly pull back out to globe altitude for the next flight leg.
  - Give ground legs unhurried screen time (~1.45–2.0s per leg, never <1s) so viewers clearly see the train hugging the tracks and cars/buses curving down highways.
- **Minimalist floating HUD (>80% open globe):**
  - Compact frosted top route pill (MMM DD · Origin → Destination · Carrier · Miles, plus a subtle BOOKED badge only on upcoming legs), kept clear of Reels/Stories safe margins.
  - Compact bottom strip with procedural mini country flags that light up as each country is visited, plus a slim live odometer (miles · flights · ground · countries).
  - Collision-checked [flag] City pills that never overlap HUD cards, pins, or moving vehicles.
- **Intro & Outro:**
  - Snappy ~2s intro zoom toward the first origin city (<YEAR> TRAVEL WRAPPED, with the title from the trips JSON as the subtitle).
  - Dramatic ~4.5s outro zoom-out to the sunlit globe showing the full route web, bold total miles (matching the live odometer), 3-pill stats row (flights, ground legs, countries), all visited country flags in a clean row, and a compact highlights line (longest leg, continents/cities, Earth multiple).

## Execution Steps & Operational Guardrails
1. **Verify itinerary & save structured JSON** (`trips-<year>.json`) containing only confirmed legs and verified modes for the target year.
2. **Fetch & cache regional satellite tiles and real ground routes** with `scripts/fetch_assets.py --trips <trips.json> --assets-dir assets`.
   - Inspect the zoom-11 mosaics (`assets/tiles/mosaic_ground*_z11_clean.png`, plus the raw versions) for dark-water seams and patchwork artifacts before rendering.
   - Check `assets/routes/routes.json`: every ground leg should list an Overpass rail or OSRM road source and a plausible mileage.
3. **Preview, then render safely with parallel multiprocessing + ffmpeg** (1080×1920, 30 fps, libx264, -pix_fmt yuv420p, -profile:v high, -movflags +faststart, CRF 18 for master).
   - Keep previous cuts untouched as backups (the renderer will not overwrite without `--overwrite`).
4. **Automated & visual QA before delivery:**
   - Run `ffprobe` and a full decode check (`ffmpeg -v error -i out.mp4 -f null -`) to verify valid moov atom, resolution, frame rate, codec, and duration (~35–48s for a typical year).
   - Run `verify` (route vertices vs horizon) and `checklayout` (label/HUD/vehicle overlaps). Investigate anything reported; note that a label sitting near its own pin can be flagged, so confirm visually.
   - Extract 12–18 key preview frames (including mid- and late-leg close-ups for every train/bus/car corridor, water-crop checks, long-haul flights, upcoming legs, and outro) directly from the finished MP4 via `ffmpeg` and visually inspect them at full resolution. Report any minor residual artifact honestly.
5. **Deliver & mind upload limits:**
   - If the CRF 18 master exceeds a 100 MB upload cap (for chat attachments or cloud drive upload), keep the master on disk and encode a visually identical CRF 20 share copy (`--crf 20`, check SSIM/PSNR) under 100 MB.
   - Send the MP4 as a video attachment first, followed by a concise summary. Never publish or post publicly without the user's explicit approval.

## Data attribution
Satellite imagery © Esri, Maxar, Earthstar Geographics, and the GIS User Community. Road routes from the public OSRM demo server; railway geometry © OpenStreetMap contributors (ODbL). Respect each provider's terms and usage limits.
