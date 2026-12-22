#!/usr/bin/env python3
"""Fetch & cache map assets for render_wrapped.py.

  * Esri World Imagery zoom-5 global base -> 8192x4096 equirectangular texture
    (assets/tiles/esri_global_eq_8192.jpg)
  * Mid-zoom context mosaics (zoom 7-10) around every stop cluster and short leg
  * Zoom-11 close-up mosaics for every ground corridor (train / car / bus), with
    blocky dark-water tile seams smoothed (land untouched)
  * Real ground polylines: OpenStreetMap Overpass railway track for train legs,
    OSRM driving geometry for car / bus legs; Douglas-Peucker simplified and
    route mileage stored in assets/routes/routes.json

Usage:
  python3 scripts/fetch_assets.py --trips examples/trips.example.json --assets-dir assets
"""
import argparse, collections, datetime, heapq, json, math, os, sys, time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import requests
from PIL import Image, ImageFilter

ESRI_URL = 'https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}'
OVERPASS_URLS = ['https://overpass-api.de/api/interpreter',
                 'https://overpass.kumi.systems/api/interpreter',
                 'https://maps.mail.ru/osm/tools/overpass/api/interpreter']
OSRM_URL = 'https://router.project-osrm.org/route/v1/driving/{coords}?overview=full&geometries=geojson'
UA = {'User-Agent': 'travel-wrapped-skill/1.0 (personal video render; assets cached locally)'}
GLOBAL_Z = 5
GROUND_Z = 11          # close-up mosaics for land corridors (z12 can show patchwork seams)
EARTH_R_MI = 3958.8
GROUND_MODES = ('train', 'car', 'bus')


# ------------------------------------------------------------------ geometry helpers
def hav_mi(a, b):
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * EARTH_R_MI * math.asin(min(1.0, math.sqrt(h)))


def plen_mi(P):
    return sum(hav_mi(a, b) for a, b in zip(P, P[1:]))


def dp(P, eps):
    """Douglas-Peucker on (lat, lon) points, lon scaled by cos(lat)."""
    if len(P) < 3:
        return list(P)
    keep = [False] * len(P)
    keep[0] = keep[-1] = True
    stack = [(0, len(P) - 1)]
    kx = math.cos(math.radians(P[0][0]))
    while stack:
        i, j = stack.pop()
        ax, ay = P[i][1] * kx, P[i][0]
        bx, by = P[j][1] * kx, P[j][0]
        dx, dy = bx - ax, by - ay
        L2 = dx * dx + dy * dy
        best, bi = -1.0, None
        for k in range(i + 1, j):
            px, py = P[k][1] * kx, P[k][0]
            if L2 == 0:
                dd = math.hypot(px - ax, py - ay)
            else:
                t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
                dd = math.hypot(px - ax - t * dx, py - ay - t * dy)
            if dd > best:
                best, bi = dd, k
        if best > eps:
            keep[bi] = True
            stack += [(i, bi), (bi, j)]
    return [p for p, k in zip(P, keep) if k]


def simplify_to(P, lo=120, hi=250):
    if len(P) <= hi:
        return list(P)
    eps = 1e-6
    S = dp(P, eps)
    while len(S) > hi:
        eps *= 1.25
        S = dp(P, eps)
    while len(S) < lo and eps > 1e-7:
        eps /= 1.15
        S = dp(P, eps)
    return S


def dedupe(P, min_mi=1e-4):
    out = [list(P[0])]
    for p in P[1:]:
        if hav_mi(out[-1], p) > min_mi:
            out.append(list(p))
    return out


def chaikin(P, it=1):
    for _ in range(it):
        Q = [list(P[0])]
        for a, b in zip(P, P[1:]):
            Q.append([0.75 * a[0] + 0.25 * b[0], 0.75 * a[1] + 0.25 * b[1]])
            Q.append([0.25 * a[0] + 0.75 * b[0], 0.25 * a[1] + 0.75 * b[1]])
        Q.append(list(P[-1]))
        P = Q
    return P


def unwrap_lons(lons):
    """Shift longitudes so a set straddling the antimeridian is contiguous."""
    lons = list(lons)
    if max(lons) - min(lons) > 180:
        lons = [l + 360 if l < 0 else l for l in lons]
    return lons


# ------------------------------------------------------------------ trips
def load_trips(path):
    with open(path) as f:
        d = json.load(f)
    legs = d.get('legs')
    if not isinstance(legs, list) or not legs:
        sys.exit(f'{path}: expected a non-empty "legs" list')
    out = []
    for i, l in enumerate(legs):
        mode = str(l.get('mode', 'flight')).lower()
        mode = {'plane': 'flight', 'fly': 'flight', 'rail': 'train', 'drive': 'car', 'road': 'car'}.get(mode, mode)
        if mode not in ('flight',) + GROUND_MODES:
            sys.exit(f'leg {i + 1}: unsupported mode {l.get("mode")!r} (use flight | train | bus | car)')
        try:
            o = (float(l['origin_lat']), float(l['origin_lon']))
            dd = (float(l['dest_lat']), float(l['dest_lon']))
        except KeyError as e:
            sys.exit(f'leg {i + 1}: missing {e.args[0]} (every leg needs origin_/dest_ lat & lon)')
        out.append(dict(i=i, mode=mode, o=o, d=dd,
                        oc=str(l.get('origin_code') or l.get('origin_city') or f'O{i}'),
                        dc=str(l.get('dest_code') or l.get('dest_city') or f'D{i}'),
                        oname=l.get('origin_city', ''), dname=l.get('dest_city', '')))
    return d, out


def leg_key(L):
    return f"{L['i'] + 1:02d}_{L['oc']}_{L['dc']}_{L['mode']}".replace('/', '-').replace(' ', '_')


# ------------------------------------------------------------------ tiles
def lon2x(lon, z):
    return (lon + 180.0) / 360.0 * (2 ** z)


def lat2y(lat, z):
    lat = max(-85.0511, min(85.0511, lat))
    la = math.radians(lat)
    return (1 - math.log(math.tan(la) + 1 / math.cos(la)) / math.pi) / 2 * (2 ** z)


def region_tiles(lat0, lat1, lon0, lon1, z):
    n = 2 ** z
    x0 = int(math.floor(lon2x(lon0, z))) % n
    x1 = int(math.floor(lon2x(lon1, z)))
    y0, y1 = int(math.floor(lat2y(lat1, z))), int(math.floor(lat2y(lat0, z)))
    return x0, x1, max(0, y0), min(n - 1, y1)


class Tiles:
    def __init__(self, tile_dir, workers=8):
        self.dir = tile_dir
        self.workers = workers

    def path(self, z, x, y):
        return os.path.join(self.dir, 'img', str(z), str(x), f'{y}.jpg')

    def fetch(self, zxy):
        z, x, y = zxy
        x %= 2 ** z
        p = self.path(z, x, y)
        if os.path.exists(p) and os.path.getsize(p) > 0:
            return 0
        os.makedirs(os.path.dirname(p), exist_ok=True)
        url = ESRI_URL.format(z=z, y=y, x=x)
        for attempt in range(5):
            try:
                r = requests.get(url, headers=UA, timeout=30)
                if r.status_code == 200 and r.content:
                    tmp = p + '.part'
                    with open(tmp, 'wb') as f:
                        f.write(r.content)
                    os.replace(tmp, p)
                    return 1
            except requests.RequestException:
                pass
            time.sleep(1.0 + attempt)
        raise RuntimeError(f'tile download failed: {url}')

    def download(self, jobs, label):
        jobs = sorted(set(jobs))
        with ThreadPoolExecutor(self.workers) as ex:
            got = sum(ex.map(self.fetch, jobs))
        print(f'{label}: {len(jobs)} tiles needed, {got} downloaded, {len(jobs) - got} from cache', flush=True)

    def mosaic(self, z, x0, x1, y0, y1):
        n = 2 ** z
        out = np.zeros(((y1 - y0 + 1) * 256, (x1 - x0 + 1) * 256, 3), np.uint8)
        for k, x in enumerate(range(x0, x1 + 1)):
            for y in range(y0, y1 + 1):
                im = Image.open(self.path(z, x % n, y)).convert('RGB')
                if im.size != (256, 256):
                    im = im.resize((256, 256), Image.LANCZOS)
                out[(y - y0) * 256:(y - y0 + 1) * 256, k * 256:(k + 1) * 256] = np.asarray(im)
        return out


def build_global_eq(tiles, tile_dir):
    out = os.path.join(tile_dir, 'esri_global_eq_8192.jpg')
    if os.path.exists(out):
        print('global base: cached', flush=True)
        return out
    n = 2 ** GLOBAL_Z
    tiles.download([(GLOBAL_Z, x, y) for x in range(n) for y in range(n)], 'global z5')
    merc = tiles.mosaic(GLOBAL_Z, 0, n - 1, 0, n - 1).astype(np.float32)   # 8192 x 8192
    MH, MW = merc.shape[:2]
    EH = 4096
    lat = 90 - (np.arange(EH) + 0.5) / EH * 180.0
    latc = np.clip(lat, -85.0511, 85.0511)
    la = np.radians(latc)
    my = (1 - np.log(np.tan(la) + 1 / np.cos(la)) / np.pi) / 2 * MH - 0.5
    my = np.clip(my, 0, MH - 1.001)
    y0 = np.floor(my).astype(int)
    fy = (my - y0)[:, None, None]
    eq = merc[y0] * (1 - fy) + merc[y0 + 1] * fy                # x is linear in longitude
    # polar caps beyond the Mercator limit: extend the last valid row toward the pole
    for sign in (1, -1):
        rows = np.nonzero(sign * lat > 85.0511)[0]
        if len(rows) == 0:
            continue
        edge_idx = rows.max() if sign > 0 else rows.min()
        edge_idx += -1 if sign > 0 else 1
        edge = eq[edge_idx].copy()
        ice = edge.mean() > 150
        for r in rows:
            k = min(1.0, (abs(lat[r]) - 85.0511) / 4.949)
            eq[r] = edge * (1 - 0.2 * k) + (235.0 if ice else 0.0) * 0.2 * k
    Image.fromarray(np.clip(eq, 0, 255).astype(np.uint8)).save(out, quality=95)
    print('wrote', out, flush=True)
    return out


# ------------------------------------------------------------------ dark-water seam smoothing
def _gblur(x, sigma):
    f = max(1, int(sigma // 6))
    H, W = x.shape[:2]
    chans = [x] if x.ndim == 2 else [x[..., k] for k in range(x.shape[2])]
    outs = []
    for c in chans:
        sc = float(max(1e-6, np.abs(c).max()))
        im = Image.fromarray(np.clip(c / sc * 255.0, 0, 255).astype(np.uint8), mode='L')
        if f > 1:
            im = im.resize((max(1, W // f), max(1, H // f)), Image.BOX)
        r = max(1, int(round((sigma / f) * 0.9)))
        for _ in range(3):
            im = im.filter(ImageFilter.BoxBlur(r))
        im = im.resize((W, H), Image.BICUBIC)
        outs.append(np.asarray(im, np.float32) / 255.0 * sc)
    return outs[0] if x.ndim == 2 else np.stack(outs, -1)


def _erode(m, k=5):
    im = Image.fromarray((m * 255).astype(np.uint8)).filter(ImageFilter.MinFilter(k))
    return np.asarray(im).astype(np.float32) / 255


def smooth_dark_water(arr, Lmax=75, sigma=28):
    """Smooth blocky brightness steps between neighbouring tiles over dark water
    (bays, sounds, lakes). Land pixels are left untouched. Returns (array, water_fraction)."""
    a = arr.astype(np.float32)
    L = a.mean(2)
    water = ((L < Lmax) & (a[..., 2] > a[..., 0] + 4) & (a[..., 2] >= a[..., 1] - 6)).astype(np.float32)
    we = _erode(water, 5)
    num = _gblur(a * we[..., None], sigma)
    den = _gblur(we, sigma)
    smooth = num / np.maximum(den, 1e-3)[..., None]
    wm = np.clip((_gblur(we, 3) - 0.5) / 0.45, 0, 1)[..., None]
    out = a * (1 - wm) + smooth * wm
    return np.clip(out, 0, 255).astype(np.uint8), float(water.mean())


# ------------------------------------------------------------------ regions
def bbox_of(points, pad_deg, min_span):
    lats = [p[0] for p in points]
    lons = unwrap_lons([p[1] for p in points])
    la0, la1, lo0, lo1 = min(lats), max(lats), min(lons), max(lons)
    cla, clo = (la0 + la1) / 2, (lo0 + lo1) / 2
    span_la = max(la1 - la0 + 2 * pad_deg, min_span)
    span_lo = max(lo1 - lo0 + 2 * pad_deg / max(0.3, math.cos(math.radians(cla))), min_span)
    return [max(-85.0, cla - span_la / 2), min(85.0, cla + span_la / 2), clo - span_lo / 2, clo + span_lo / 2]


def boxes_overlap(a, b):
    return not (a[1] < b[0] or b[1] < a[0] or a[3] < b[2] or b[3] < a[2])


def merge_boxes(boxes, max_span=14.0):
    boxes = [list(b) for b in boxes]
    changed = True
    while changed:
        changed = False
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                a, b = boxes[i], boxes[j]
                if boxes_overlap(a, b):
                    m = [min(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), max(a[3], b[3])]
                    if m[1] - m[0] <= max_span and m[3] - m[2] <= max_span:
                        boxes[i] = m
                        del boxes[j]
                        changed = True
                        break
            if changed:
                break
    return boxes


def context_zoom(box):
    span = max(box[1] - box[0], (box[3] - box[2]) * math.cos(math.radians((box[0] + box[1]) / 2)))
    if span > 12.0:
        return 6
    if span <= 1.6:
        return 10
    if span <= 3.2:
        return 9
    if span <= 6.5:
        return 8
    return 7


MAX_GROUND_PIECE_DEG = 2.6     # split long corridors so each zoom-11 mosaic stays memory-friendly


def corridor_pieces(P, max_deg=MAX_GROUND_PIECE_DEG):
    """Split a polyline into consecutive pieces whose bounding box spans <= max_deg."""
    pieces, cur = [], [P[0]]
    for p in P[1:]:
        trial = cur + [p]
        lats = [q[0] for q in trial]
        lons = unwrap_lons([q[1] for q in trial])
        if len(cur) > 1 and max(max(lats) - min(lats), max(lons) - min(lons)) > max_deg:
            pieces.append(cur)
            cur = [cur[-1], p]
        else:
            cur = trial
    pieces.append(cur)
    return pieces


def plan_regions(legs, routes):
    ground, ctx = [], []
    stops = []
    for L in legs:
        stops += [L['o'], L['d']]
    for s in stops:                                   # context around every stop
        ctx.append(bbox_of([s], 0.45, 0.9))
    for L in legs:
        if L['mode'] in GROUND_MODES:
            P = routes.get(leg_key(L), {}).get('polyline') or [L['o'], L['d']]
            for piece in corridor_pieces([list(p) for p in P]):
                ground.append(bbox_of(piece, 0.35, 0.8))
            ctx.append(bbox_of(P, 1.2, 3.0))
        elif hav_mi(L['o'], L['d']) < 330:            # short flights get a close satellite shot
            ctx.append(bbox_of([L['o'], L['d']], 0.8, 1.5))
    ground = merge_boxes(ground, max_span=3.4)
    ctx = merge_boxes(ctx, max_span=16.0)
    regs = []
    for k, b in enumerate(sorted(ctx)):
        regs.append(dict(name=f'ctx{k + 1}', bbox=[round(v, 5) for v in b], z=context_zoom(b), kind='context'))
    for k, b in enumerate(sorted(ground)):
        regs.append(dict(name=f'ground{k + 1}', bbox=[round(v, 5) for v in b], z=GROUND_Z, kind='ground'))
    return regs


# ------------------------------------------------------------------ ground routes
def osrm_route(a, b):
    url = OSRM_URL.format(coords=f'{a[1]:.6f},{a[0]:.6f};{b[1]:.6f},{b[0]:.6f}')
    last = None
    for attempt in range(4):
        try:
            r = requests.get(url, headers=UA, timeout=60)
            if r.status_code == 200:
                d = r.json()
                if d.get('code') == 'Ok' and d.get('routes'):
                    return [[c[1], c[0]] for c in d['routes'][0]['geometry']['coordinates']]
                last = d.get('code')
            else:
                last = r.status_code
        except (requests.RequestException, ValueError) as e:
            last = repr(e)
        time.sleep(1.5 + attempt)
    raise RuntimeError(f'OSRM failed ({last}) for {a} -> {b}')


def overpass_rail(a, b):
    pad = max(0.25, 0.25 * max(abs(a[0] - b[0]), abs(a[1] - b[1])))
    lons = unwrap_lons([a[1], b[1]])
    s, n = min(a[0], b[0]) - pad, max(a[0], b[0]) + pad
    w, e = min(lons) - pad, max(lons) + pad
    boxes = [(s, w, n, e)] if e <= 180 else [(s, w, n, 180), (s, -180, n, e - 360)]
    q = '[out:json][timeout:180];(' + ''.join(
        f'way["railway"~"^(rail|narrow_gauge|light_rail)$"]({bb[0]:.4f},{bb[1]:.4f},{bb[2]:.4f},{bb[3]:.4f});'
        for bb in boxes) + ');out geom;'
    last = None
    for url in OVERPASS_URLS:
        for attempt in range(2):
            try:
                r = requests.post(url, data={'data': q}, headers=UA, timeout=240)
                if r.status_code == 200:
                    return r.json()
                last = r.status_code
            except (requests.RequestException, ValueError) as ex:
                last = repr(ex)
            time.sleep(3 + 3 * attempt)
    raise RuntimeError(f'Overpass failed ({last})')


def rail_shortest_path(data, a, b):
    g = collections.defaultdict(list)
    key = lambda p: (round(p['lat'], 7), round(p['lon'], 7))
    for e in data.get('elements', []):
        t = e.get('tags', {})
        if t.get('service') in ('yard', 'spur', 'siding', 'crossover'):
            continue
        if t.get('usage') in ('industrial', 'military'):
            continue
        gm = e.get('geometry') or []
        for p, q in zip(gm, gm[1:]):
            ka, kb = key(p), key(q)
            w = hav_mi(ka, kb)
            g[ka].append((kb, w))
            g[kb].append((ka, w))
    if not g:
        raise RuntimeError('no railway geometry in Overpass response')

    def near_nodes(p, k=6):
        cand = heapq.nsmallest(k, g.keys(), key=lambda n: hav_mi(n, p))
        return [(n, hav_mi(n, p)) for n in cand]

    starts = near_nodes(a)
    goals = dict(near_nodes(b))
    dist = {n: d0 for n, d0 in starts}
    prev = {}
    pq = [(d0, n) for n, d0 in starts]
    heapq.heapify(pq)
    best = (1e18, None)
    limit = 2.5 * hav_mi(a, b) + 60
    while pq:
        dd, u = heapq.heappop(pq)
        if dd > dist.get(u, 1e18) or dd > limit:
            continue
        if u in goals and dd + goals[u] < best[0]:
            best = (dd + goals[u], u)
        if best[1] is not None and dd > best[0]:
            break
        for v, w in g[u]:
            nd = dd + w
            if nd < dist.get(v, 1e18):
                dist[v] = nd
                prev[v] = u
                heapq.heappush(pq, (nd, v))
    if best[1] is None:
        raise RuntimeError('no connected railway path between the endpoints')
    path = [best[1]]
    while path[-1] in prev:
        path.append(prev[path[-1]])
    path.reverse()
    return [list(p) for p in path], min(d for _, d in starts), goals.get(best[1], hav_mi(best[1], b))


def build_ground_route(L, cache_dir, refresh=False):
    key = leg_key(L)
    raw_path = os.path.join(cache_dir, f'raw_{key}.json')
    a, b = L['o'], L['d']
    src, P, smooth = None, None, False
    if os.path.exists(raw_path) and not refresh:
        raw = json.load(open(raw_path))
        P, src, smooth = raw['polyline'], raw['source'], raw.get('smooth', False)
    elif L['mode'] == 'train':
        try:
            data = overpass_rail(a, b)
            rail, da, db = rail_shortest_path(data, a, b)
            P = []
            if da > 0.6:                                   # pin sits away from the track: road connector
                try:
                    P += osrm_route(a, rail[0])
                except RuntimeError:
                    P += [list(a)]
            P += rail
            if db > 0.6:
                try:
                    P += osrm_route(rail[-1], b)
                except RuntimeError:
                    P += [list(b)]
            src, smooth = 'OpenStreetMap Overpass railway track (shortest path) + road connectors where needed', True
        except RuntimeError as e:
            print(f'  ! {key}: rail lookup failed ({e}); falling back to the OSRM road route', flush=True)
    if P is None:
        P = osrm_route(a, b)
        src = 'OSRM public router (router.project-osrm.org) driving route'
    P = dedupe(P)
    P[0], P[-1] = list(a), list(b)
    json.dump({'source': src, 'smooth': smooth, 'polyline': P}, open(raw_path, 'w'))
    raw_mi = plen_mi(P)
    S = chaikin(dedupe(P), 1) if smooth else P
    S = simplify_to(S)
    S = [list(p) for p in S]
    S[0], S[-1] = list(a), list(b)
    return dict(leg=key, mode=L['mode'], source=src, raw_points=len(P), points=len(S),
                distance_mi=round(raw_mi, 2), simplified_distance_mi=round(plen_mi(S), 2),
                polyline=[[round(p[0], 6), round(p[1], 6)] for p in S])


# ------------------------------------------------------------------ main
def main(argv=None):
    ap = argparse.ArgumentParser(description='Fetch & cache satellite tiles and real ground routes for the Travel Wrapped renderer.')
    ap.add_argument('--trips', required=True, help='trips JSON (see examples/trips.example.json)')
    ap.add_argument('--assets-dir', default='assets', help='output directory for tiles/ and routes/ (default: assets)')
    ap.add_argument('--workers', type=int, default=8, help='parallel tile downloads (default 8)')
    ap.add_argument('--refresh-routes', action='store_true', help='re-query Overpass / OSRM even if cached')
    ap.add_argument('--skip-tiles', action='store_true', help='only (re)build ground routes')
    ap.add_argument('--no-water-smooth', action='store_true', help='keep raw zoom-11 mosaics without dark-water seam smoothing')
    args = ap.parse_args(argv)

    _, legs = load_trips(args.trips)
    tile_dir = os.path.join(args.assets_dir, 'tiles')
    routes_dir = os.path.join(args.assets_dir, 'routes')
    os.makedirs(tile_dir, exist_ok=True)
    os.makedirs(routes_dir, exist_ok=True)

    # 1) ground routes first (mosaic boxes follow the real polylines)
    routes = {}
    for L in legs:
        if L['mode'] in GROUND_MODES:
            print(f'route {leg_key(L)} ...', flush=True)
            routes[leg_key(L)] = build_ground_route(L, routes_dir, args.refresh_routes)
            r = routes[leg_key(L)]
            print(f"  {r['raw_points']} raw -> {r['points']} pts, {r['distance_mi']} mi ({r['source'].split(' (')[0]})", flush=True)
    json.dump(routes, open(os.path.join(routes_dir, 'routes.json'), 'w'), indent=1)

    if args.skip_tiles:
        return 0

    # 2) tiles
    tiles = Tiles(tile_dir, max(1, args.workers))
    build_global_eq(tiles, tile_dir)
    regs = plan_regions(legs, routes)
    jobs = []
    for r in regs:
        la0, la1, lo0, lo1 = r['bbox']
        x0, x1, y0, y1 = region_tiles(la0, la1, lo0, lo1, r['z'])
        r.update(x0=x0, x1=x1, y0=y0, y1=y1)
        jobs += [(r['z'], x, y) for x in range(x0, x1 + 1) for y in range(y0, y1 + 1)]
    tiles.download(jobs, 'regional mosaics')
    manifest = []
    for r in regs:
        raw = os.path.join(tile_dir, f"mosaic_{r['name']}_z{r['z']}.png")
        arr = tiles.mosaic(r['z'], r['x0'], r['x1'], r['y0'], r['y1'])
        Image.fromarray(arr).save(raw)
        f = raw
        shape = arr.shape
        if r['kind'] == 'ground' and not args.no_water_smooth:
            fixed, wf = smooth_dark_water(arr)
            del arr
            f = os.path.join(tile_dir, f"mosaic_{r['name']}_z{r['z']}_clean.png")
            Image.fromarray(fixed).save(f)
            print(f"  {r['name']}: dark-water fraction {wf:.2f}, seams smoothed -> {os.path.basename(f)}")
        la0, la1, lo0, lo1 = r['bbox']
        manifest.append(dict(name=r['name'], kind=r['kind'], z=r['z'], x0=r['x0'], y0=r['y0'],
                             lat0=la0, lat1=la1, lon0=lo0, lon1=lo1, file=os.path.basename(f)))
        h_, w_ = shape[:2]
        print(f"  {r['name']} z{r['z']} {w_}x{h_} px bbox {r['bbox']}")
    json.dump(dict(version=1, generated=datetime.datetime.now().isoformat(timespec='seconds'),
                   global_eq='esri_global_eq_8192.jpg', regions=manifest),
              open(os.path.join(tile_dir, 'regions.json'), 'w'), indent=1)
    print('assets ready in', os.path.abspath(args.assets_dir))
    return 0


if __name__ == '__main__':
    sys.exit(main())
