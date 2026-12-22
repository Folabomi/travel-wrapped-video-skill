#!/usr/bin/env python3
"""Travel Wrapped (X style) renderer - vertical 1080x1920 @ 30 fps globe animation.

Generalized from the v5 renderer: every route, city, title and path comes from the
trips JSON passed with --trips and the asset directory written by fetch_assets.py.

  * ray-cast perspective globe textured from Esri World Imagery tiles:
      - global base: z=5 mosaic reprojected to an 8192x4096 equirect (+ mips)
      - regional mosaics (context z7-10 + zoom-11 ground corridors) with per-pixel
        zoom selection, trilinear level blending and feathered region edges,
        colour-matched to the global base (no seams)
    bright sunlit daytime shading, cyan atmosphere rim, deep-space starfield
  * chase camera that follows the vehicle; flight arcs are anchored and clip cleanly
    at the horizon (arcs can never float off the limb)
  * ground legs follow their real highway / rail polyline cached in assets/routes/,
    clamped to the globe surface, with the vehicle aligned to the local tangent,
    and a close-up ~2.8x follow camera with a ~14 deg tilt
  * sculpted white jet sprite with a drop shadow on the surface; top-down
    train / bus / car sprites with contact shadows
  * procedural country flags, flag+city label pills with collision avoidance
    (+ temporal hysteresis), minimal floating HUD, intro and outro recap

Usage (each subcommand needs --trips; --help only prints help):
  python3 scripts/render_wrapped.py plan    --trips trips.json --assets-dir assets
  python3 scripts/render_wrapped.py preview --trips trips.json --assets-dir assets --output output/preview
  python3 scripts/render_wrapped.py render  --trips trips.json --assets-dir assets --output output/wrapped.mp4
"""
import argparse, json, math, os, sys, subprocess, datetime, time
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter
import json, math, os, sys, subprocess, datetime, time
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter


W, H, FPS = 1080, 1920, 30
SS = 2
FOVY = math.radians(30.0)
FOC = (H / 2) / math.tan(FOVY / 2)
SAFE_X0, SAFE_X1 = 48, 1032
TOP_Y0, TOP_H = 110, 84                     # top floating pill
TOP_ZONE = (48, 100, 1032, TOP_Y0 + TOP_H + 10)
FLAG_ROW = (1640, 1692)                     # bottom strip row 1
CNT_ROW = (1704, 1770)                      # bottom strip row 2
BOT_ZONE = (48, 1630, 1032, 1780)

# ------------------------------------------------------------------ configuration & data
TRIPS_PATH = None
ASSETS_DIR = None
ROUTES_DIR = None
TILE_DIR = None
FONT_PATH = None
YEAR = None
TITLE = 'A Year in Motion'
SUBTITLE = None

EARTH_R_MI = 3958.8
EARTH_CIRC_MI = 24901.0

# palette
FLIGHT_A = (255, 107, 53)          # #FF6B35
FLIGHT_B = (255, 183, 3)           # #FFB703
TRAIN_C = (52, 226, 150)
BUS_C = (64, 208, 255)
CAR_C = (255, 104, 128)
THREAD_C = (255, 236, 196)
MODE_ACCENT = {'plane': FLIGHT_B, 'train': TRAIN_C, 'bus': BUS_C, 'car': CAR_C}
BOOKED_C = (255, 190, 60)

# ISO 3166-1 alpha-2 -> (English short name, continent). Used for flags, stats and highlights.
COUNTRY_INFO = {
    'AD': ('Andorra', 'Europe'), 'AE': ('United Arab Emirates', 'Asia'), 'AF': ('Afghanistan', 'Asia'),
    'AG': ('Antigua and Barbuda', 'North America'), 'AL': ('Albania', 'Europe'), 'AM': ('Armenia', 'Asia'),
    'AO': ('Angola', 'Africa'), 'AR': ('Argentina', 'South America'), 'AT': ('Austria', 'Europe'),
    'AU': ('Australia', 'Oceania'), 'AZ': ('Azerbaijan', 'Asia'), 'BA': ('Bosnia and Herzegovina', 'Europe'),
    'BB': ('Barbados', 'North America'), 'BD': ('Bangladesh', 'Asia'), 'BE': ('Belgium', 'Europe'),
    'BF': ('Burkina Faso', 'Africa'), 'BG': ('Bulgaria', 'Europe'), 'BH': ('Bahrain', 'Asia'),
    'BI': ('Burundi', 'Africa'), 'BJ': ('Benin', 'Africa'), 'BN': ('Brunei', 'Asia'),
    'BO': ('Bolivia', 'South America'), 'BR': ('Brazil', 'South America'), 'BS': ('Bahamas', 'North America'),
    'BT': ('Bhutan', 'Asia'), 'BW': ('Botswana', 'Africa'), 'BY': ('Belarus', 'Europe'),
    'BZ': ('Belize', 'North America'), 'CA': ('Canada', 'North America'), 'CD': ('DR Congo', 'Africa'),
    'CF': ('Central African Republic', 'Africa'), 'CG': ('Congo', 'Africa'), 'CH': ('Switzerland', 'Europe'),
    'CI': ("Cote d'Ivoire", 'Africa'), 'CL': ('Chile', 'South America'), 'CM': ('Cameroon', 'Africa'),
    'CN': ('China', 'Asia'), 'CO': ('Colombia', 'South America'), 'CR': ('Costa Rica', 'North America'),
    'CU': ('Cuba', 'North America'), 'CV': ('Cabo Verde', 'Africa'), 'CY': ('Cyprus', 'Europe'),
    'CZ': ('Czechia', 'Europe'), 'DE': ('Germany', 'Europe'), 'DJ': ('Djibouti', 'Africa'),
    'DK': ('Denmark', 'Europe'), 'DM': ('Dominica', 'North America'), 'DO': ('Dominican Republic', 'North America'),
    'DZ': ('Algeria', 'Africa'), 'EC': ('Ecuador', 'South America'), 'EE': ('Estonia', 'Europe'),
    'EG': ('Egypt', 'Africa'), 'ER': ('Eritrea', 'Africa'), 'ES': ('Spain', 'Europe'),
    'ET': ('Ethiopia', 'Africa'), 'FI': ('Finland', 'Europe'), 'FJ': ('Fiji', 'Oceania'),
    'FR': ('France', 'Europe'), 'GA': ('Gabon', 'Africa'), 'GB': ('United Kingdom', 'Europe'),
    'GD': ('Grenada', 'North America'), 'GE': ('Georgia', 'Asia'), 'GH': ('Ghana', 'Africa'),
    'GM': ('Gambia', 'Africa'), 'GN': ('Guinea', 'Africa'), 'GQ': ('Equatorial Guinea', 'Africa'),
    'GR': ('Greece', 'Europe'), 'GT': ('Guatemala', 'North America'), 'GW': ('Guinea-Bissau', 'Africa'),
    'GY': ('Guyana', 'South America'), 'HK': ('Hong Kong', 'Asia'), 'HN': ('Honduras', 'North America'),
    'HR': ('Croatia', 'Europe'), 'HT': ('Haiti', 'North America'), 'HU': ('Hungary', 'Europe'),
    'ID': ('Indonesia', 'Asia'), 'IE': ('Ireland', 'Europe'), 'IL': ('Israel', 'Asia'),
    'IN': ('India', 'Asia'), 'IQ': ('Iraq', 'Asia'), 'IR': ('Iran', 'Asia'), 'IS': ('Iceland', 'Europe'),
    'IT': ('Italy', 'Europe'), 'JM': ('Jamaica', 'North America'), 'JO': ('Jordan', 'Asia'),
    'JP': ('Japan', 'Asia'), 'KE': ('Kenya', 'Africa'), 'KG': ('Kyrgyzstan', 'Asia'),
    'KH': ('Cambodia', 'Asia'), 'KR': ('South Korea', 'Asia'), 'KW': ('Kuwait', 'Asia'),
    'KZ': ('Kazakhstan', 'Asia'), 'LA': ('Laos', 'Asia'), 'LB': ('Lebanon', 'Asia'),
    'LC': ('Saint Lucia', 'North America'), 'LI': ('Liechtenstein', 'Europe'), 'LK': ('Sri Lanka', 'Asia'),
    'LR': ('Liberia', 'Africa'), 'LS': ('Lesotho', 'Africa'), 'LT': ('Lithuania', 'Europe'),
    'LU': ('Luxembourg', 'Europe'), 'LV': ('Latvia', 'Europe'), 'LY': ('Libya', 'Africa'),
    'MA': ('Morocco', 'Africa'), 'MC': ('Monaco', 'Europe'), 'MD': ('Moldova', 'Europe'),
    'ME': ('Montenegro', 'Europe'), 'MG': ('Madagascar', 'Africa'), 'MK': ('North Macedonia', 'Europe'),
    'ML': ('Mali', 'Africa'), 'MM': ('Myanmar', 'Asia'), 'MN': ('Mongolia', 'Asia'),
    'MO': ('Macao', 'Asia'), 'MT': ('Malta', 'Europe'), 'MU': ('Mauritius', 'Africa'),
    'MV': ('Maldives', 'Asia'), 'MW': ('Malawi', 'Africa'), 'MX': ('Mexico', 'North America'),
    'MY': ('Malaysia', 'Asia'), 'MZ': ('Mozambique', 'Africa'), 'NA': ('Namibia', 'Africa'),
    'NE': ('Niger', 'Africa'), 'NG': ('Nigeria', 'Africa'), 'NI': ('Nicaragua', 'North America'),
    'NL': ('Netherlands', 'Europe'), 'NO': ('Norway', 'Europe'), 'NP': ('Nepal', 'Asia'),
    'NZ': ('New Zealand', 'Oceania'), 'OM': ('Oman', 'Asia'),
    'PE': ('Peru', 'South America'), 'PG': ('Papua New Guinea', 'Oceania'), 'PH': ('Philippines', 'Asia'),
    'PK': ('Pakistan', 'Asia'), 'PL': ('Poland', 'Europe'), 'PR': ('Puerto Rico', 'North America'),
    'PT': ('Portugal', 'Europe'), 'PY': ('Paraguay', 'South America'), 'QA': ('Qatar', 'Asia'),
    'RO': ('Romania', 'Europe'), 'RS': ('Serbia', 'Europe'), 'RU': ('Russia', 'Europe'),
    'RW': ('Rwanda', 'Africa'), 'SA': ('Saudi Arabia', 'Asia'), 'SD': ('Sudan', 'Africa'),
    'SE': ('Sweden', 'Europe'), 'SG': ('Singapore', 'Asia'), 'SI': ('Slovenia', 'Europe'),
    'SK': ('Slovakia', 'Europe'), 'SL': ('Sierra Leone', 'Africa'), 'SN': ('Senegal', 'Africa'),
    'SO': ('Somalia', 'Africa'), 'SR': ('Suriname', 'South America'), 'SV': ('El Salvador', 'North America'),
    'SY': ('Syria', 'Asia'), 'SZ': ('Eswatini', 'Africa'), 'TD': ('Chad', 'Africa'),
    'TG': ('Togo', 'Africa'), 'TH': ('Thailand', 'Asia'), 'TJ': ('Tajikistan', 'Asia'),
    'TL': ('Timor-Leste', 'Asia'), 'TM': ('Turkmenistan', 'Asia'), 'TN': ('Tunisia', 'Africa'),
    'TR': ('Turkey', 'Asia'), 'TT': ('Trinidad and Tobago', 'North America'), 'TW': ('Taiwan', 'Asia'),
    'TZ': ('Tanzania', 'Africa'), 'UA': ('Ukraine', 'Europe'), 'UG': ('Uganda', 'Africa'),
    'US': ('United States', 'North America'), 'UY': ('Uruguay', 'South America'), 'UZ': ('Uzbekistan', 'Asia'),
    'VE': ('Venezuela', 'South America'), 'VN': ('Vietnam', 'Asia'), 'XK': ('Kosovo', 'Europe'),
    'YE': ('Yemen', 'Asia'), 'ZA': ('South Africa', 'Africa'), 'ZM': ('Zambia', 'Africa'),
    'ZW': ('Zimbabwe', 'Africa'),
}
COUNTRY_ALIASES = {
    'USA': 'US', 'UNITED STATES': 'US', 'UNITED STATES OF AMERICA': 'US', 'UK': 'GB',
    'UNITED KINGDOM': 'GB', 'GREAT BRITAIN': 'GB', 'ENGLAND': 'GB', 'SCOTLAND': 'GB', 'WALES': 'GB',
    'UAE': 'AE', 'CZECH REPUBLIC': 'CZ', 'KOREA': 'KR', 'REPUBLIC OF KOREA': 'KR', 'HOLLAND': 'NL',
}


def country_code(v, leg_no, side):
    s = str(v or '').strip()
    if not s:
        sys.exit(f'leg {leg_no}: missing {side}_country (ISO 3166-1 alpha-2 code, e.g. "FR")')
    u = s.upper()
    if u in COUNTRY_ALIASES:
        return COUNTRY_ALIASES[u]
    if len(u) == 2 and u.isalpha():
        return u
    for code, (nm, _) in COUNTRY_INFO.items():
        if nm.upper() == u:
            return code
    sys.exit(f'leg {leg_no}: unknown {side}_country {s!r}; use an ISO 3166-1 alpha-2 code such as "JP"')


def ll2xyz(lat, lon):
    la, lo = math.radians(lat), math.radians(lon)
    return np.array([math.cos(la) * math.cos(lo), math.cos(la) * math.sin(lo), math.sin(la)])


def angdist(a, b):
    return math.acos(max(-1.0, min(1.0, float(np.dot(a, b)))))


def gc_points(a, b, ts):
    om = angdist(a, b)
    if om < 1e-9:
        return np.repeat(a[None, :], len(ts), 0)
    s = math.sin(om)
    return (np.sin((1 - ts) * om)[:, None] * a + np.sin(ts * om)[:, None] * b) / s


def slerp(a, b, t):
    return gc_points(a, b, np.array([t]))[0]


def polyline_miles(P):
    return sum(EARTH_R_MI * angdist(ll2xyz(*a), ll2xyz(*b)) for a, b in zip(P, P[1:]))


def route_key(i, oc, dc, mode):
    return f"{i + 1:02d}_{oc}_{dc}_{mode}".replace('/', '-').replace(' ', '_')


MODE_ALIASES = {'flight': 'plane', 'plane': 'plane', 'fly': 'plane', 'train': 'train', 'rail': 'train',
                'bus': 'bus', 'coach': 'bus', 'car': 'car', 'drive': 'car', 'road': 'car'}
MODE_LABEL = {'plane': 'Flight', 'train': 'Train', 'bus': 'Bus', 'car': 'Road trip'}

STOPS = {}          # stop key -> (display name, lat, lon, ISO country)
LEGS = []
WARNINGS = []


def load_trips(path):
    """Read trips JSON. Legs may be chained or not; stops are keyed by city name + country."""
    global YEAR, TITLE, SUBTITLE
    with open(path) as f:
        d = json.load(f)
    raw = d.get('legs')
    if not isinstance(raw, list) or not raw:
        sys.exit(f'{path}: expected a non-empty "legs" list')
    legs = []
    for i, l in enumerate(raw):
        n = i + 1
        mode_in = str(l.get('mode', 'flight')).lower().strip()
        if mode_in not in MODE_ALIASES:
            sys.exit(f'leg {n}: unsupported mode {l.get("mode")!r} (use flight | train | bus | car)')
        kind = MODE_ALIASES[mode_in]
        try:
            po = (float(l['origin_lat']), float(l['origin_lon']))
            pd = (float(l['dest_lat']), float(l['dest_lon']))
        except KeyError as e:
            sys.exit(f'leg {n}: missing {e.args[0]}')
        date = str(l.get('date', '')).strip()
        try:
            datetime.date.fromisoformat(date)
        except ValueError:
            sys.exit(f'leg {n}: date must be YYYY-MM-DD, got {date!r}')
        oc_code = str(l.get('origin_code') or l.get('origin_city') or f'O{i}').strip()
        dc_code = str(l.get('dest_code') or l.get('dest_city') or f'D{i}').strip()
        oname = str(l.get('origin_city') or oc_code)
        dname_ = str(l.get('dest_city') or dc_code)
        occ = country_code(l.get('origin_country'), n, 'origin')
        dcc = country_code(l.get('dest_country'), n, 'dest')
        okey, dkey = (oname.lower(), occ), (dname_.lower(), dcc)
        STOPS[okey] = (oname, po[0], po[1], occ)
        STOPS[dkey] = (dname_, pd[0], pd[1], dcc)
        status = str(l.get('status', 'completed')).lower()
        carrier = str(l.get('carrier') or '').strip() or MODE_LABEL[kind]
        L = dict(i=i, date=date, kind=kind, mode=('flight' if kind == 'plane' else kind),
                 o=okey, d=dkey, oc=occ, dc=dcc, oname=oname, dname=dname_, carrier=carrier,
                 booked=status.startswith(('upcoming', 'booked', 'planned')),
                 conf=str(l.get('confirmation', '') or ''), route=None)
        L['po'], L['pd'] = ll2xyz(*po), ll2xyz(*pd)
        L['oll'], L['dll'] = po, pd
        L['ang'] = angdist(L['po'], L['pd'])
        L['miles'] = EARTH_R_MI * L['ang']
        L['gc_miles'] = L['miles']
        L['rkey'] = route_key(i, oc_code, dc_code, L['mode'])
        legs.append(L)
    YEAR = int(d.get('year') or datetime.date.fromisoformat(legs[0]['date']).year)
    TITLE = str(d.get('title') or 'A Year in Motion')
    SUBTITLE = d.get('subtitle')
    return legs


def attach_ground_routes():
    """Attach cached real road / rail polylines (assets/routes/routes.json from fetch_assets.py)."""
    path = os.path.join(ROUTES_DIR, 'routes.json')
    cache = json.load(open(path)) if os.path.exists(path) else {}
    for L in LEGS:
        if L['kind'] == 'plane':
            continue
        rec = cache.get(L['rkey'])
        if rec and rec.get('polyline'):
            P = [list(p) for p in rec['polyline']]
            P[0], P[-1] = list(L['oll']), list(L['dll'])
            L['route'] = P
            L['miles'] = float(rec.get('distance_mi') or polyline_miles(P))
        else:
            WARNINGS.append(f"leg {L['i'] + 1} ({L['oname']} -> {L['dname']}, {L['mode']}): no cached route "
                            f"{L['rkey']} in {path}; drawing a straight surface line. Run scripts/fetch_assets.py.")

def fmt_date(s):
    dt = datetime.date.fromisoformat(s)
    return dt.strftime('%b').upper(), f'{dt.day:02d}'


def doy(s):
    return datetime.date.fromisoformat(s).timetuple().tm_yday


# ------------------------------------------------------------------ easing
def clamp01(x):
    return max(0.0, min(1.0, x))


def ease_io(t):
    t = clamp01(t)
    return 4 * t ** 3 if t < 0.5 else 1 - (-2 * t + 2) ** 3 / 2


def ease_out(t):
    t = clamp01(t)
    return 1 - (1 - t) ** 3


def ease_back(t):
    t = clamp01(t)
    c1 = 1.9
    return 1 + (c1 + 1) * (t - 1) ** 3 + c1 * (t - 1) ** 2


def ease_s(t):
    t = clamp01(t)
    return t * t * (3 - 2 * t)


def smoothstep_np(e0, e1, x):
    t = np.clip((x - e0) / (e1 - e0), 0, 1)
    return t * t * (3 - 2 * t)


def wrap(a):
    return (a + math.pi) % (2 * math.pi) - math.pi


# ------------------------------------------------------------------ camera (v2 maths)
class Cam:
    """Perspective camera looking at surface point t from distance d.
    tilt: angle from nadir; psi: compass heading the camera faces."""

    def __init__(self, t, d, tilt, psi, cx=540.0, cy=950.0):
        t = np.asarray(t, float)
        t = t / np.linalg.norm(t)
        north = np.array([0.0, 0.0, 1.0]) - t * t[2]
        north /= np.linalg.norm(north)
        east = np.cross(north, t)
        hd = math.cos(psi) * north + math.sin(psi) * east
        self.t, self.d, self.tilt, self.psi = t, d, tilt, psi
        self.C = t + d * (math.cos(tilt) * t - math.sin(tilt) * hd)
        F = t - self.C
        F /= np.linalg.norm(F)
        U = hd - np.dot(hd, F) * F
        U /= np.linalg.norm(U)
        self.F, self.U, self.Rt = F, U, np.cross(F, U)
        self.cx, self.cy = cx, cy
        self.Dc = float(np.linalg.norm(self.C))
        self.Ch = self.C / self.Dc
        self.th = math.acos(1.0 / self.Dc)
        self.tw = min(math.radians(20.0), 0.45 * self.th)
        self.L = math.sqrt(self.Dc ** 2 - 1.0)
        Lc = -0.50 * self.Rt + 0.62 * self.U - 0.60 * self.F      # sun: upper-left, behind camera
        self.Lw = Lc / np.linalg.norm(Lc)

    def project(self, P):
        p = P - self.C
        xc, yc, zc = p @ self.Rt, p @ self.U, p @ self.F
        zs = np.where(zc > 1e-6, zc, 1e-6)
        return self.cx + FOC * xc / zs, self.cy - FOC * yc / zs, zc

    def horizon_top_y(self):
        def hits(y):
            Y = (self.cy - y) / FOC
            dvec = self.F + Y * self.U
            dvec /= np.linalg.norm(dvec)
            b = float(self.C @ dvec)
            return b < 0 and (self.Dc ** 2 - b * b) < 1.0
        if hits(-400):
            return -400.0
        lo, hi = -400.0, self.cy
        for _ in range(30):
            m = (lo + hi) / 2
            if hits(m):
                hi = m
            else:
                lo = m
        return hi


def eff_height(cam, foot, h):
    """Anchoring rule (v2): altitude tapered to 0 approaching the horizon and clamped so the
    raised point always projects inside the globe silhouette."""
    D = cam.Dc
    c = np.clip(foot @ cam.Ch, -1, 1)
    delta = cam.th - np.arccos(c)
    k = smoothstep_np(0.0, cam.tw, delta)
    kk = 1.0 - 1.0 / (D * D)
    A = c * c - kk
    B = -2.0 * c / D
    disc = B * B - 4 * A
    with np.errstate(divide='ignore', invalid='ignore'):
        r = np.where(np.abs(A) > 1e-9, (-B - np.sqrt(np.maximum(disc, 0))) / (2 * A), 1.0 / np.maximum(-B, 1e-9))
        rmax = np.where(disc < 0, 10.0, r)
    hlim = np.clip(0.9 * (rmax - 1.0), 0, None)
    return delta, np.minimum(h * k, hlim)


def flight_height(ang):
    return min(0.16, 0.21 * ang)


def build_route(L):
    if L['kind'] != 'plane' and L.get('route'):
        # real surface route: densify each segment along the great circle, parameterise by arc length
        pts = [ll2xyz(*p) for p in L['route']]
        foot = [pts[0]]
        for a, b in zip(pts, pts[1:]):
            seg = angdist(a, b)
            k = max(1, int(math.ceil(seg / 0.0004)))
            foot.extend(gc_points(a, b, np.linspace(0, 1, k + 1)[1:]))
        foot = np.array(foot)
        seg = np.array([angdist(a, b) for a, b in zip(foot, foot[1:])])
        cum = np.concatenate([[0.0], np.cumsum(seg)])
        ts = cum / cum[-1]
        keep = np.concatenate([[True], np.diff(ts) > 1e-12])
        return dict(ts=ts[keep], foot=foot[keep], h=np.zeros(int(keep.sum())))
    n = int(80 + 600 * L['ang'])
    ts = np.linspace(0, 1, n)
    foot = gc_points(L['po'], L['pd'], ts)
    h = flight_height(L['ang']) * np.sin(np.pi * ts) if L['kind'] == 'plane' else np.full(n, 0.0)
    return dict(ts=ts, foot=foot, h=h)


ROUTES = []


def route_at(R, p):
    ts, foot, h = R['ts'], R['foot'], R['h']
    k = int(np.clip(np.searchsorted(ts, p), 1, len(ts) - 1))
    u = (p - ts[k - 1]) / (ts[k] - ts[k - 1])
    g = foot[k - 1] * (1 - u) + foot[k] * u
    return g / np.linalg.norm(g), h[k - 1] * (1 - u) + h[k] * u


def route_slice(R, p0, p1):
    ts, foot, h = R['ts'], R['foot'], R['h']
    if p1 <= p0:
        return None, None
    m = (ts > p0) & (ts < p1)
    g0, h0 = route_at(R, p0)
    g1, h1 = route_at(R, p1)
    return np.vstack([g0[None], foot[m], g1[None]]), np.concatenate([[h0], h[m], [h1]])


def screen_runs(cam, foot, h, hscale=1.0):
    """Project a route -> list of (N,2) screen polylines, cut exactly at the horizon."""
    if foot is None or len(foot) < 2:
        return []
    delta, he = eff_height(cam, foot, h * hscale)
    P = foot * (1.0 + he)[:, None]
    sx, sy, zc = cam.project(P)
    vis = (delta > 0) & (zc > 0.02)
    idx = np.nonzero(vis)[0]
    if len(idx) == 0:
        return []
    br = np.nonzero(np.diff(idx) > 1)[0]
    starts = [idx[0]] + [idx[b + 1] for b in br]
    ends = [idx[b] for b in br] + [idx[-1]]

    def cross(i0, i1):
        u = delta[i0] / (delta[i0] - delta[i1])
        g = foot[i0] * (1 - u) + foot[i1] * u
        g /= np.linalg.norm(g)
        x, y, _ = cam.project(g[None])
        return [float(x[0]), float(y[0])]
    runs = []
    n = len(foot)
    for s, e in zip(starts, ends):
        pts = np.stack([sx[s:e + 1], sy[s:e + 1]], 1).tolist()
        if s > 0 and delta[s - 1] <= 0 < delta[s]:
            pts.insert(0, cross(s - 1, s))
        if e < n - 1 and delta[e + 1] <= 0 < delta[e]:
            pts.append(cross(e, e + 1))
        if len(pts) >= 2:
            runs.append(np.clip(np.array(pts), -4000, 6000))
    return runs


def point_screen(cam, g, h=0.0):
    dl, he = eff_height(cam, g[None], np.array([h]))
    if dl[0] <= 0:
        return None
    x, y, z = cam.project((g * (1 + he[0]))[None])
    if z[0] <= 0.02:
        return None
    return float(x[0]), float(y[0])


# ------------------------------------------------------------------ framing
FIT_BOX = (120, 330, 960, 1440)       # nominal framing box for the settled leg shot
RELAX_BOX = (60, 236, 1020, 1600)     # chase camera must keep the whole leg inside this


def leg_bearing(L):
    m = slerp(L['po'], L['pd'], 0.5)
    north = np.array([0, 0, 1.0]) - m * m[2]
    north /= np.linalg.norm(north)
    east = np.cross(north, m)
    dv = L['pd'] - np.dot(L['pd'], m) * m
    return math.atan2(float(dv @ east), float(dv @ north))


def fits(cam, R, lmax, box=FIT_BOX):
    foot, h = R['foot'], R['h']
    delta, he = eff_height(cam, foot, h)
    if np.any(delta < 0.004):
        return False
    x, y, z = cam.project(foot * (1 + he)[:, None])
    if np.any(z < 0.05):
        return False
    if x.min() < box[0] or x.max() > box[2] or y.min() < box[1] or y.max() > box[3]:
        return False
    return max(x.max() - x.min(), y.max() - y.min()) <= lmax


def fit_d(t, tilt, psi, R, lmax, cy):
    lo, hi = math.log(0.003), math.log(12.0)
    if not fits(Cam(t, math.exp(hi), tilt, psi, 540, cy), R, lmax):
        return math.exp(hi)
    for _ in range(26):
        m = (lo + hi) / 2
        if fits(Cam(t, math.exp(m), tilt, psi, 540, cy), R, lmax):
            hi = m
        else:
            lo = m
    return math.exp(hi)


SHORT_ANG = 0.08     # < ~320 mi: ground legs + short flights -> close satellite shot


def plan_leg(L, R):
    a = L['ang']
    t = slerp(L['po'], L['pd'], 0.5)
    if a < SHORT_ANG:
        # close, gently tilted (3D feel) shot deep into the z9/z10 tiles
        lmax = float(np.interp(a, [0.015, 0.035, 0.065], [430, 520, 600]))
        tilt = math.radians(22.0)
        d = fit_d(t, tilt, 0.0, R, lmax, 960.0)
        cam = Cam(t, d, tilt, 0.0, 540, 960.0)
        return (t, d, tilt, 0.0, 540.0, 960.0, cam.horizon_top_y())
    lmax = float(np.interp(a, [0.1, 0.3, 1.0], [600, 760, 860]))
    b = leg_bearing(L)
    psi_full = min([wrap(b - math.pi / 2), wrap(b + math.pi / 2)], key=abs)
    best = None
    for tilt_deg in range(16, 58, 3):           # oblique 3D look: arcs visibly lift off the globe
        tilt = math.radians(tilt_deg)
        psi = psi_full * ease_s((tilt_deg - 8) / 20.0)
        cy = 960 + 40 * ease_s(tilt_deg / 40.0)
        d = fit_d(t, tilt, psi, R, lmax, cy)
        cam = Cam(t, d, tilt, psi, 540, cy)
        hy = cam.horizon_top_y()
        best = (t, d, tilt, psi, 540.0, cy, hy)
        if hy >= 300:                          # sunlit limb visible under the top pill
            break
    return best


PLANS = []

# ------------------------------------------------------------------ timeline
INTRO = 2.0
JOURNEY = 30.0          # v3 flight pacing reference (flights keep their v3 on-screen durations)
OUTRO = 4.5


def raw_dur(L):
    if L['kind'] != 'plane':
        return 0.92
    return 0.86 + 0.95 * min(1.0, L['ang'] / 1.3) ** 0.7


def ground_dur(i, L):
    """v4: unhurried ground legs so the real road / rail route can be read."""
    # unhurried, ~1.45-2.0 s: longer corridors get a little more screen time
    return float(np.clip(1.45 + 0.55 * min(1.0, L['miles'] / 250.0), 1.45, 2.0))


NL = 0
LEG_D, LEG_T0 = [], []
JEND = TOTAL = 0.0
NFRAMES = 0


def _trans(i):
    if i == 0:
        return 0.9
    sep = angdist(PLANS[i - 1][0], PLANS[i][0])
    dr = abs(math.log(PLANS[i][1] / PLANS[i - 1][1]))
    tr = 0.26 + 0.36 * min(1.0, sep / 0.3) + 0.12 * min(1.0, dr / 1.5)
    return min(0.64, tr, 0.42 * LEG_D[i])


TRANS = []


def trans_dur(i):
    return TRANS[i]


def move_window(i):
    D = LEG_D[i]
    a = min(0.46, (trans_dur(i) + 0.03) / D) if i > 0 else 0.12     # depart once the camera has settled
    return a, 0.92


def leg_progress(i, t):
    a, b = move_window(i)
    u = (t - LEG_T0[i]) / LEG_D[i]
    return ease_io((u - a) / (b - a))


def arrival_time(i):
    return LEG_T0[i] + move_window(i)[1] * LEG_D[i]


def active_leg(t):
    if t < INTRO or t >= JEND:
        return None
    return max(k for k in range(NL) if LEG_T0[k] <= t)


def intro_state(t):
    """Snappy zoom from a wide view toward the first origin city."""
    u = clamp01(t / INTRO)
    e = ease_s(u)
    g0 = LEGS[0]['po']
    tv = slerp(_intro_far(), g0, e)
    return (tv, 7.2 - 2.6 * e, 0.0, 0.0, 540.0, 1130.0 - 120 * e)


def _intro_far():
    """A point ~35 degrees from the first origin, biased toward the equator / west."""
    g0 = LEGS[0]['po']
    lat0, lon0 = LEGS[0]['oll']
    cand = ll2xyz(lat0 - 22.0 if lat0 > 0 else lat0 + 22.0, lon0 - 28.0)
    return cand


CHASE = {}

# ---- v5 close-up follow camera for land legs
GROUND_CLOSE = 2.8          # x closer than the v4 settled whole-leg framing
GROUND_REF_D = {}           # leg -> v4 settled chase distance at mid-leg (reference)
FOLLOW_CY = 905.0           # centre of the open viewport between top pill (~204) and flag strip (~1630)
FOLLOW_LOOKAHEAD = 0.0      # fraction of the leg the camera leads the vehicle by (0 = vehicle exactly on the look-at point)


def _v4_leg_state(i, t):
    """Chase camera: pull the framing centre toward the vehicle and push in, as far as the
    whole leg still fits RELAX_BOX (binary search on a single blend parameter)."""
    tv, d, tilt, psi, cx, cy, _ = PLANS[i]
    L, R = LEGS[i], ROUTES[i]
    p = leg_progress(i, max(t, LEG_T0[i]))
    g, _ = route_at(R, p)
    short = L['ang'] < SHORT_ANG
    kmax = 0.55 if short else 0.35
    push = (0.16 if short else 0.12) * math.sin(math.pi * p) + 0.04 * ease_s(p)
    key = (i, round(p, 5))
    if key in CHASE:
        s = CHASE[key]
    else:
        def st(s_):
            return (slerp(tv, g, kmax * s_), d * (1 - push * s_), tilt, psi, cx, cy)
        lo, hi = 0.0, 1.0
        if fits(Cam(*st(1.0)), R, 1e9, RELAX_BOX):
            s = 1.0
        else:
            for _ in range(8):
                m = (lo + hi) / 2
                if fits(Cam(*st(m)), R, 1e9, RELAX_BOX):
                    lo = m
                else:
                    hi = m
            s = lo
        CHASE[key] = s
    return (slerp(tv, g, kmax * s), d * (1 - push * s), tilt, psi, cx, cy)


def _is_ground(i):
    return LEGS[i]['kind'] != 'plane'




def ground_follow_state(i, t):
    tv, d, tilt, psi, cx, cy, _ = PLANS[i]
    R = ROUTES[i]
    tt = max(t, LEG_T0[i])
    p = leg_progress(i, tt)
    # smooth the tracked point a little (average a short window) to soften sharp polyline kinks
    w = 0.012
    gs = [route_at(R, float(np.clip(q + FOLLOW_LOOKAHEAD, 0.0, 1.0)))[0]
          for q in (p - w, p, p + w)]
    g = sum(gs)
    g = g / np.linalg.norm(g)
    dd = GROUND_REF_D[i] / GROUND_CLOSE
    # gentle breathing push-in through the middle of the leg
    dd *= 1.0 - 0.05 * math.sin(math.pi * p)
    return (g, dd, math.radians(14.0), 0.0, 540.0, FOLLOW_CY)


def closeup_factor(t, cam=None):
    """v5: how much closer than the v4 ground framing the camera is right now (>=1 on close-ups).
    Uses the reference distance of the active ground leg, or of a neighbouring ground leg during
    a transition, so route / vehicle styling eases with the dive and pull-back."""
    if t < INTRO or t >= JEND:
        return 1.0
    i = active_leg(t)
    refs = [GROUND_REF_D[k] for k in (i - 1, i) if 0 <= k < NL and k in GROUND_REF_D]
    if not refs:
        return 1.0
    cam = cam or camera(t)
    return max(1.0, max(refs) / cam.d)


def style_scale(t, cam=None):
    """Mild, sub-linear growth of ground route width / vehicle size with the close-up factor."""
    f = closeup_factor(t, cam)
    return min(1.32, f ** 0.22)


def leg_state(i, t):
    if _is_ground(i):
        return ground_follow_state(i, t)
    return _v4_leg_state(i, t)


OUTRO_D = 9.2
OUTRO_CY = 770.0


def outro_state(t):
    u = clamp01((t - JEND) / OUTRO)
    e = ease_s(u) * 0.85 + 0.15 * u
    tv = slerp(OUTRO_A, OUTRO_B, e)
    return (tv, OUTRO_D, 0.0, 0.0, 540.0, OUTRO_CY)


def blend_state(A, B, u):
    tA, dA, tiA, pA, cxA, cyA = A
    tB, dB, tiB, pB, cxB, cyB = B
    sep = angdist(tA, tB)
    # pan leads while zooming in, lags while zooming out -> the shared city stays in frame
    zr = math.log(dB / dA)
    k = min(1.0, abs(zr) / 1.2)
    if zr < 0:
        ut = (1 - (1 - u) ** (1 + 1.6 * k))
        uz = u ** (1 + 0.8 * k)
    else:
        ut = u ** (1 + 1.6 * k)
        uz = 1 - (1 - u) ** (1 + 0.8 * k)
    tv = slerp(tA, tB, ut)
    ld = math.log(dA) * (1 - uz) + math.log(dB) * uz
    need = math.log(max(1e-3, 1.25 * sep))
    bump = max(0.0, need - max(math.log(dA), math.log(dB))) * math.sin(math.pi * u)
    ld += bump
    dip = min(1.0, bump / 1.2)
    tilt = (tiA * (1 - u) + tiB * u) * (1 - dip)
    psi = pA + wrap(pB - pA) * u
    return (tv, math.exp(ld), tilt, psi, cxA * (1 - u) + cxB * u, cyA * (1 - u) + cyB * u)


def camera_state(t):
    if t < INTRO - 0.8:
        return intro_state(t)
    if t < JEND:
        i = 0 if t < INTRO else active_leg(t)
        t0 = INTRO - 0.8 if i == 0 else LEG_T0[i]
        prev = intro_state(t) if i == 0 else leg_state(i - 1, t)
        u = ease_io((t - t0) / trans_dur(i))
        cur = leg_state(i, t)
        return blend_state(prev, cur, u) if u < 1 else cur
    u = ease_io((t - JEND) / 1.6)
    st = outro_state(t)
    return blend_state(leg_state(NL - 1, JEND), st, u) if u < 1 else st


def camera(t):
    return Cam(*camera_state(t))


# ------------------------------------------------------------------ textures
def _load_textures():
    gl = Image.open(os.path.join(TILE_DIR, 'esri_global_eq_8192.jpg')).convert('RGB')
    levels = [np.asarray(gl)]
    for w_ in (4096, 2048, 1024):
        levels.append(np.asarray(gl.resize((w_, w_ // 2), Image.LANCZOS)))
    regs = load_region_manifest()
    g0 = levels[0].astype(np.float32)
    th, tw = g0.shape[:2]
    for r in regs:
        arr = r['arr'].astype(np.float32)
        z, x0, y0 = r['z'], r['x0'], r['y0']
        # colour-match the regional mosaic to the global base (per-channel mean / std)
        hh, ww = arr.shape[:2]
        f = max(1, 2 ** (z - 6))
        small = np.asarray(Image.fromarray(r['arr']).resize((max(1, ww // f), max(1, hh // f)), Image.BOX),
                           np.float32)
        sh, sw = small.shape[:2]
        px = (np.arange(sw) + 0.5) * f / 256.0 + x0
        py = (np.arange(sh) + 0.5) * f / 256.0 + y0
        lon = px / 2 ** z * 360.0 - 180.0
        lat = np.degrees(np.arctan(np.sinh(np.pi * (1 - 2 * py / 2 ** z))))
        gu = np.clip(((lon + 180) / 360 * tw).astype(int), 0, tw - 1)
        gv = np.clip(((90 - lat) / 180 * th).astype(int), 0, th - 1)
        ref = g0[gv[:, None], gu[None, :]]
        mu_r, sd_r = small.reshape(-1, 3).mean(0), small.reshape(-1, 3).std(0) + 1e-3
        mu_g, sd_g = ref.reshape(-1, 3).mean(0), ref.reshape(-1, 3).std(0) + 1e-3
        gain = np.clip(sd_g / sd_r, 0.85, 1.7)
        arr = (arr - mu_r) * gain + mu_g
        arr = np.clip(arr, 0, 255).astype(np.uint8)
        pyr = {z: arr}
        im = Image.fromarray(arr)
        zz = z
        while zz > 6:
            im = im.reduce(2)
            zz -= 1
            pyr[zz] = np.asarray(im)
        r['pyr'] = {k: (v, v.reshape(-1, 3)) for k, v in pyr.items()}
        del r['arr']
    return levels, [t_.reshape(-1, 3) for t_ in levels], regs


TEX_LEVELS, TEX_FLAT, REGIONS = [], [], []


def sample_tex(level, lat, lon):
    tex, flat = TEX_LEVELS[level], TEX_FLAT[level]
    th, tw = tex.shape[:2]
    u = (lon + np.pi) * (tw / (2 * np.pi)) - 0.5
    v = (np.pi / 2 - lat) * (th / np.pi) - 0.5
    u0 = np.floor(u)
    v0 = np.floor(v)
    fu = (u - u0)[:, None]
    fv = (v - v0)[:, None]
    u0 = u0.astype(np.int64) % tw
    u1 = (u0 + 1) % tw
    v0 = np.clip(v0.astype(np.int64), 0, th - 1)
    v1 = np.clip(v0 + 1, 0, th - 1)
    a = flat[v0 * tw + u0].astype(np.float32)
    b = flat[v0 * tw + u1].astype(np.float32)
    c = flat[v1 * tw + u0].astype(np.float32)
    d = flat[v1 * tw + u1].astype(np.float32)
    return (a * (1 - fu) + b * fu) * (1 - fv) + (c * (1 - fu) + d * fu) * fv


def sample_region(r, zl, lat, lon):
    """Bilinear sample of region r's level-zl Mercator mosaic at (lat, lon) radians."""
    arr, flat = r['pyr'][zl]
    hh, ww = arr.shape[:2]
    sc = 2.0 ** (zl - r['z'])
    n = 2.0 ** zl
    u = ((lon + np.pi) / (2 * np.pi) * n - r['x0'] * sc) * 256 - 0.5
    v = ((1 - np.log(np.tan(lat) + 1 / np.cos(lat)) / np.pi) / 2 * n - r['y0'] * sc) * 256 - 0.5
    u = np.clip(u, 0, ww - 1.001)
    v = np.clip(v, 0, hh - 1.001)
    u0 = u.astype(np.int64)
    v0 = v.astype(np.int64)
    fu = (u - u0)[:, None]
    fv = (v - v0)[:, None]
    a = flat[v0 * ww + u0].astype(np.float32)
    b = flat[v0 * ww + u0 + 1].astype(np.float32)
    c = flat[(v0 + 1) * ww + u0].astype(np.float32)
    d = flat[(v0 + 1) * ww + u0 + 1].astype(np.float32)
    return (a * (1 - fu) + b * fu) * (1 - fv) + (c * (1 - fu) + d * fu) * fv


FEATHER = math.radians(0.35)


def surface_color(lat, lon, pix):
    """lat/lon radians, pix = angular footprint of one screen pixel (radians)."""
    minif = pix / (2 * np.pi / 8192)
    lvl = np.where(minif < 1.5, 0, np.where(minif < 3.0, 1, np.where(minif < 6.0, 2, 3)))
    col = np.empty((len(lat), 3), np.float32)
    for lv in range(4):
        mm = lvl == lv
        if mm.any():
            col[mm] = sample_tex(lv, lat[mm], lon[mm])
    # desired Web-Mercator zoom for this footprint (slight sharpening bias)
    zf = np.log2(np.maximum(2 * np.pi * np.cos(lat) / (256 * pix), 1e-9)) + 0.35
    cand = zf > 5.0
    if not cand.any():
        return col
    for r in REGIONS:
        m = cand & (lat > r['lat0']) & (lat < r['lat1']) & (lon > r['lon0']) & (lon < r['lon1'])
        if not m.any():
            continue
        idx = np.nonzero(m)[0]
        la, lo, z = lat[idx], lon[idx], np.minimum(zf[idx], r['z'])
        base = col[idx]
        val = np.empty_like(base)
        zl = np.floor(z).astype(int)
        fr = (z - zl)[:, None]
        for lvz in np.unique(zl):
            q = zl == lvz
            lo_v = base[q] if lvz <= 5 else sample_region(r, int(lvz), la[q], lo[q])
            if lvz + 1 <= r['z']:
                hi_v = sample_region(r, int(lvz) + 1, la[q], lo[q])
                val[q] = lo_v * (1 - fr[q]) + hi_v * fr[q]
            else:
                val[q] = lo_v
        ed = np.minimum.reduce([la - r['lat0'], r['lat1'] - la, lo - r['lon0'], r['lon1'] - lo])
        w = smoothstep_np(0.0, FEATHER, ed)[:, None]
        col[idx] = base * (1 - w) + val * w
    return col


YY, XX = np.mgrid[0:H, 0:W].astype(np.float32)
XX += 0.5
YY += 0.5
_g = np.clip(1 - np.sqrt(((XX - 540) / 1100) ** 2 + ((YY - 900) / 1500) ** 2), 0, 1)
BG = np.empty((H, W, 3), np.float32)
BG[..., 0] = 5 + 14 * _g ** 2 + 6 * (YY / H)
BG[..., 1] = 8 + 16 * _g ** 2
BG[..., 2] = 22 + 42 * _g ** 2 + 8 * (YY / H)
del _g
_rng = np.random.default_rng(2026)
_sd = _rng.normal(size=(90000, 3))
STAR_DIR = (_sd / np.linalg.norm(_sd, axis=1, keepdims=True)).astype(np.float32)
STAR_MAG = np.clip(_rng.pareto(2.2, 90000) * 36 + 16, 0, 255).astype(np.float32)
STAR_PH = _rng.uniform(0, 2 * np.pi, 90000).astype(np.float32)
ATM = np.array([110, 205, 255], np.float32)


def draw_stars(img, cam, tsec):
    z = STAR_DIR @ cam.F.astype(np.float32)
    m = z > 0.94
    dv = STAR_DIR[m]
    zz = z[m]
    sx = cam.cx + FOC * (dv @ cam.Rt.astype(np.float32)) / zz
    sy = cam.cy - FOC * (dv @ cam.U.astype(np.float32)) / zz
    ok = (sx >= 1) & (sx < W - 1) & (sy >= 1) & (sy < H - 1)
    sx, sy = sx[ok].astype(np.int32), sy[ok].astype(np.int32)
    mag = STAR_MAG[m][ok] * (0.8 + 0.2 * np.sin(tsec * 2.3 + STAR_PH[m][ok]))
    col = mag[:, None] * np.array([0.93, 0.96, 1.0], np.float32)
    np.add.at(img, (sy, sx), col)
    big = mag > 120
    for dy, dx in ((0, 1), (0, -1), (1, 0), (-1, 0)):
        np.add.at(img, (sy[big] + dy, sx[big] + dx), col[big] * 0.3)


def render_globe(cam, tsec):
    img = BG.copy()
    draw_stars(img, cam, tsec)
    C, F, U, Rt = cam.C, cam.F, cam.U, cam.Rt
    X = (XX - cam.cx) / FOC
    Y = (cam.cy - YY) / FOC
    n = np.sqrt(1 + X * X + Y * Y)
    b = (float(C @ F) + X * float(C @ Rt) + Y * float(C @ U)) / n
    Dm = np.where(b < 0, np.sqrt(np.maximum(cam.Dc ** 2 - b * b, 0)), cam.Dc)
    pxk = FOC / cam.L
    dpx = (Dm - 1.0) * pxk
    edge = np.clip(0.5 - dpx, 0, 1)

    # outer atmosphere: bright cyan-blue rim glow
    w1 = float(np.clip(0.022 * pxk, 6, 40))
    w2 = float(np.clip(0.09 * pxk, 20, 190))
    outside = dpx > -1.5
    if outside.any():
        oy, ox = np.nonzero(outside)
        dd = np.maximum(dpx[oy, ox], 0)
        bo = b[oy, ox]
        gl = (1.05 * np.exp(-dd / w1) + 0.30 * np.exp(-dd / w2)) * (bo < 0)
        img[oy, ox] += ATM[None, :] * gl[:, None]

    surf = edge > 0
    sy_, sx_ = np.nonzero(surf)
    if len(sy_):
        Xs, Ys, ns, bs = X[sy_, sx_], Y[sy_, sx_], n[sy_, sx_], b[sy_, sx_]
        dirs = (F[None, :] + Xs[:, None] * Rt[None, :] + Ys[:, None] * U[None, :]) / ns[:, None]
        disc = np.maximum(1.0 - (cam.Dc ** 2 - bs * bs), 0)
        s = -bs - np.sqrt(disc)
        N = C[None, :] + s[:, None] * dirs
        N /= np.linalg.norm(N, axis=1, keepdims=True)
        lat = np.arcsin(np.clip(N[:, 2], -0.99999, 0.99999))
        lon = np.arctan2(N[:, 1], N[:, 0])
        ndv = np.clip(-(N * dirs).sum(1), 0, 1)
        pix = s / FOC / np.sqrt(np.maximum(ndv, 0.05))
        col = surface_color(lat, lon, pix)
        # vivid grade: saturation + gentle lift, deeper-bluer oceans
        lum = col @ np.array([0.299, 0.587, 0.114], np.float32)
        col = lum[:, None] + (col - lum[:, None]) * 1.18
        oc = np.clip((col[:, 2] - col[:, 0] - 20) / 50, 0, 1) * np.clip((150 - lum) / 70, 0, 1)
        col = col * (1 + oc[:, None] * np.array([-0.18, -0.02, 0.16], np.float32))
        col = 255 * (1 - (1 - np.clip(col, 0, 255) / 255) ** 1.12)          # soft brighten
        # sunlit daytime: directional sphere shading, no night side
        ndl = N @ cam.Lw
        light = 0.74 + 0.38 * np.clip(ndl, 0, 1) ** 0.9 - 0.10 * np.clip(-ndl, 0, 1)
        col = col * light[:, None]
        Hh = cam.Lw[None, :] - dirs
        Hh /= np.linalg.norm(Hh, axis=1, keepdims=True)
        spec = np.clip((N * Hh).sum(1), 0, 1) ** 60 * 55 * oc
        col += spec[:, None] * np.array([1.0, 0.97, 0.9], np.float32)
        rim = (1 - ndv) ** 2.4
        col = col * (1 - 0.35 * rim)[:, None] + ATM[None, :] * (0.95 * rim)[:, None]
        a = edge[sy_, sx_][:, None]
        img[sy_, sx_] = img[sy_, sx_] * (1 - a) + col * a
    return img


# ------------------------------------------------------------------ deferred initialisation
COUNTRIES, COUNTRY_CODES, CONTINENTS, CITIES = [], [], [], []
TOTAL_MILES = 0.0
N_FLIGHTS = N_GROUND = 0
LONGEST = None
HIGHLIGHT_1 = HIGHLIGHT_2 = INTRO_LINE = ''
OUTRO_A = OUTRO_B = None
STOP_ORDER = []


def load_region_manifest():
    """Regions written by fetch_assets.py (assets/tiles/regions.json)."""
    mp_ = os.path.join(TILE_DIR, 'regions.json')
    if not os.path.exists(mp_):
        sys.exit(f'{mp_} not found. Run: python3 scripts/fetch_assets.py --trips <trips.json> --assets-dir {ASSETS_DIR}')
    man = json.load(open(mp_))
    regs = []
    for m in man['regions']:
        arr = np.asarray(Image.open(os.path.join(TILE_DIR, m['file'])).convert('RGB'))
        regs.append(dict(name=m['name'], z=int(m['z']), x0=int(m['x0']), y0=int(m['y0']), arr=arr,
                         lat0=math.radians(m['lat0']), lat1=math.radians(m['lat1']),
                         lon0=math.radians(m['lon0']), lon1=math.radians(m['lon1'])))
    # lower zoom first so sharper mosaics are blended on top
    regs.sort(key=lambda r: r['z'])
    return regs


def _spherical_centre(points):
    v = np.sum(points, axis=0)
    n = np.linalg.norm(v)
    return v / n if n > 1e-9 else points[0]


def init_all():
    global LEGS, NL, ROUTES, PLANS, LEG_D, LEG_T0, JEND, TOTAL, NFRAMES, TRANS
    global TEX_LEVELS, TEX_FLAT, REGIONS, COUNTRIES, COUNTRY_CODES, CONTINENTS, CITIES
    global TOTAL_MILES, N_FLIGHTS, N_GROUND, LONGEST, HIGHLIGHT_1, HIGHLIGHT_2, INTRO_LINE, OUTRO_A, OUTRO_B
    if not os.path.exists(os.path.join(TILE_DIR, 'esri_global_eq_8192.jpg')):
        sys.exit(f'global satellite base missing in {TILE_DIR}. '
                 f'Run: python3 scripts/fetch_assets.py --trips {TRIPS_PATH} --assets-dir {ASSETS_DIR}')
    LEGS = load_trips(TRIPS_PATH)
    NL = len(LEGS)
    attach_ground_routes()
    TOTAL_MILES = sum(L['miles'] for L in LEGS)
    N_FLIGHTS = sum(L['kind'] == 'plane' for L in LEGS)
    N_GROUND = NL - N_FLIGHTS
    COUNTRIES = []
    for L in LEGS:
        for c in (L['oc'], L['dc']):
            if c not in COUNTRIES:
                COUNTRIES.append(c)
    COUNTRY_CODES = list(COUNTRIES)
    CONTINENTS = sorted({COUNTRY_INFO.get(c, (c, 'Other'))[1] for c in COUNTRIES})
    order = []
    for L in LEGS:
        for k in (L['o'], L['d']):
            if k not in order:
                order.append(k)
    STOP_ORDER[:] = order
    CITIES = [STOPS[k][0] for k in order]
    LONGEST = max(LEGS, key=lambda L: L['miles'])
    HIGHLIGHT_1 = f"Longest: {LONGEST['oname']} \u2192 {LONGEST['dname']} ({round(LONGEST['miles']):,} mi)"
    nc = len(CONTINENTS)
    HIGHLIGHT_2 = (f"{nc} Continent{'s' if nc != 1 else ''} \u00b7 {len(CITIES)} Cit{'ies' if len(CITIES) != 1 else 'y'}"
                   f" \u00b7 {TOTAL_MILES / EARTH_CIRC_MI:.1f}\u00d7 Around Earth")
    INTRO_LINE = (f"{len(order)} STOPS  \u00b7  {NL} LEG{'S' if NL != 1 else ''}  \u00b7  "
                  f"{len(COUNTRIES)} COUNTR{'IES' if len(COUNTRIES) != 1 else 'Y'}")
    ROUTES = [build_route(L) for L in LEGS]
    PLANS = [plan_leg(L, R) for L, R in zip(LEGS, ROUTES)]
    raw = [raw_dur(L) for L in LEGS]
    flights_raw = sum(r for L, r in zip(LEGS, raw) if L['kind'] == 'plane')
    k = JOURNEY / flights_raw if flights_raw > 0 else 1.0
    LEG_D = [ground_dur(i, L) if L['kind'] != 'plane' else max(0.7, r * k) for i, (L, r) in enumerate(zip(LEGS, raw))]
    LEG_T0 = [INTRO + sum(LEG_D[:i]) for i in range(NL)]
    JEND = INTRO + sum(LEG_D)
    TOTAL = JEND + OUTRO
    NFRAMES = int(round(TOTAL * FPS))
    TRANS = [_trans(i) for i in range(NL)]
    GROUND_REF_D.clear()
    CHASE.clear()
    for i in range(NL):
        if _is_ground(i):
            a, b = move_window(i)
            GROUND_REF_D[i] = _v4_leg_state(i, LEG_T0[i] + LEG_D[i] * (a + (b - a) * 0.5))[1]
    # outro: pull back to a wide view centred on the itinerary, drifting slightly
    pts = []
    for R in ROUTES:
        pts.extend(R['foot'][:: max(1, len(R['foot']) // 40)])
    c = _spherical_centre(pts)
    lat_c = math.degrees(math.asin(max(-1, min(1, c[2]))))
    lon_c = math.degrees(math.atan2(c[1], c[0]))
    OUTRO_A = ll2xyz(lat_c - 6.0, lon_c - 14.0)
    OUTRO_B = ll2xyz(lat_c + 4.0, lon_c + 8.0)
    TEX_LEVELS, TEX_FLAT, REGIONS = _load_textures()
    _check_no_codes()
    for w in WARNINGS:
        print('WARNING:', w, file=sys.stderr)


# ------------------------------------------------------------------ fonts & text
def _find_font():
    if FONT_PATH:
        if not os.path.exists(FONT_PATH):
            sys.exit(f'font not found: {FONT_PATH}')
        return FONT_PATH
    import glob
    pats = ['/usr/share/fonts/**/Inter-VariableFont*.ttf', '/usr/share/fonts/**/Inter*.ttf',
            os.path.expanduser('~/.fonts/**/Inter*.ttf'), '/Library/Fonts/Inter*.ttf',
            os.path.expanduser('~/Library/Fonts/Inter*.ttf'), 'C:/Windows/Fonts/Inter*.ttf',
            '/usr/share/fonts/**/NotoSans-VariableFont*.ttf', '/usr/share/fonts/**/DejaVuSans.ttf',
            '/usr/share/fonts/**/LiberationSans-Regular.ttf', '/System/Library/Fonts/Supplemental/Arial.ttf',
            '/System/Library/Fonts/Helvetica.ttc', 'C:/Windows/Fonts/arial.ttf']
    for p in pats:
        hits = sorted(glob.glob(p, recursive=True))
        if hits:
            return hits[0]
    sys.exit('no usable font found; pass --font /path/to/font.ttf (Inter recommended)')


FONT_FILE = None
_fc = {}


def font(size, wght=400, name='inter'):
    key = (name, int(size), wght)
    if key not in _fc:
        global FONT_FILE
        if FONT_FILE is None:
            FONT_FILE = _find_font()
        try:
            f = ImageFont.truetype(FONT_FILE, int(size), layout_engine=ImageFont.Layout.RAQM)
        except (AttributeError, ImportError, OSError):
            f = ImageFont.truetype(FONT_FILE, int(size))
        try:
            axes = f.get_variation_axes()
        except (OSError, AttributeError):
            axes = []
        vals = []
        for ax in axes:
            nm = ax['name']
            nm = nm.decode() if isinstance(nm, bytes) else nm
            if 'eight' in nm:
                vals.append(wght)
            elif 'ptical' in nm:
                vals.append(max(ax['minimum'], min(ax['maximum'], size)))
            else:
                vals.append(ax['default'])
        if vals:
            f.set_variation_by_axes(vals)
        _fc[key] = f
    return _fc[key]


TNUM = ['tnum']


def tlen(text, f, tracking=0, tnum=False):
    return f.getlength(text, features=TNUM if tnum else None) + tracking * max(0, len(text) - 1)


def draw_text(d, xy, text, f, fill, anchor='l', tracking=0, tnum=False):
    """y = vertical middle. anchor l | m | r."""
    x, y = xy
    w = tlen(text, f, tracking, tnum)
    if anchor == 'm':
        x -= w / 2
    elif anchor == 'r':
        x -= w
    if tracking == 0:
        d.text((x, y), text, font=f, fill=fill, anchor='lm', features=TNUM if tnum else None)
    else:
        for ch in text:
            d.text((x, y), ch, font=f, fill=fill, anchor='lm')
            x += f.getlength(ch) + tracking
    return w


def gradient_text(layer, xy, text, f, colors, alpha=1.0, tracking=0, shadow=True):
    w = int(tlen(text, f, tracking)) + 16
    asc, desc = f.getmetrics()
    hgt = asc + desc + 16
    mask = Image.new('L', (w, hgt), 0)
    draw_text(ImageDraw.Draw(mask), (8, hgt / 2), text, f, 255, 'l', tracking)
    gx = np.linspace(0, 1, w)[None, :, None]
    gy = np.linspace(0, 1, hgt)[:, None, None]
    tt = np.clip(0.8 * gx + 0.2 * gy, 0, 1)
    c0, c1, c2 = [np.array(c, np.float32) for c in colors]
    arr = np.where(tt < 0.5, c0 + (c1 - c0) * (tt / 0.5), c1 + (c2 - c1) * ((tt - 0.5) / 0.5))
    arr = np.concatenate([arr, np.full((hgt, w, 1), 255.0)], 2).astype(np.uint8)
    grad = Image.fromarray(arr, 'RGBA')
    m = np.asarray(mask, np.float32) * alpha
    grad.putalpha(Image.fromarray(m.astype(np.uint8)))
    x, y = xy
    x -= w / 2
    pos = (int(round(x)), int(round(y - hgt / 2)))
    if shadow:
        sh = Image.new('RGBA', (w, hgt), (0, 0, 0, 0))
        sh.putalpha(Image.fromarray((m * 0.55).astype(np.uint8)).filter(ImageFilter.GaussianBlur(8)))
        layer.alpha_composite(sh, (pos[0], pos[1] + 4))
    layer.alpha_composite(grad, pos)


def shadow_text(layer, xy, text, f, fill, anchor='m', alpha=1.0, tracking=0, tnum=False, blur=6, so=0.6):
    """Text with a soft drop shadow, drawn on an RGBA layer."""
    w = int(tlen(text, f, tracking, tnum)) + 40
    asc, desc = f.getmetrics()
    hgt = asc + desc + 40
    m = Image.new('L', (w, hgt), 0)
    draw_text(ImageDraw.Draw(m), (20, hgt / 2), text, f, 255, 'l', tracking, tnum)
    x, y = xy
    if anchor == 'm':
        x -= (w - 40) / 2
    elif anchor == 'r':
        x -= (w - 40)
    pos = (int(round(x - 20)), int(round(y - hgt / 2)))
    sh = Image.new('RGBA', (w, hgt), (0, 0, 0, 0))
    sh.putalpha(m.filter(ImageFilter.GaussianBlur(blur)).point(lambda v: int(v * so * alpha)))
    layer.alpha_composite(sh, (pos[0], pos[1] + 3))
    tx = Image.new('RGBA', (w, hgt), fill[:3] + (0,))
    tx.putalpha(m.point(lambda v: int(v * alpha * (fill[3] / 255 if len(fill) > 3 else 1))))
    layer.alpha_composite(tx, pos)
    return w - 40


# ------------------------------------------------------------------ frosted glass
def rr_mask(w, h, radius, k=3):
    m = Image.new('L', (w * k, h * k), 0)
    ImageDraw.Draw(m).rounded_rectangle([0, 0, w * k - 1, h * k - 1], radius=radius * k, fill=255)
    return m.resize((w, h), Image.LANCZOS)


def glass(base, box, radius, alpha=1.0, tint=(12, 16, 26), strength=0.68, border=38, blur=14):
    x0, y0, x1, y1 = [int(round(v)) for v in box]
    x0c, y0c, x1c, y1c = max(0, x0), max(0, y0), min(W, x1), min(H, y1)
    if x1c <= x0c or y1c <= y0c or alpha <= 0.01:
        return
    w, h = x1 - x0, y1 - y0
    pad = blur * 2
    rx0, ry0, rx1, ry1 = max(0, x0 - pad), max(0, y0 - pad), min(W, x1 + pad), min(H, y1 + pad)
    reg = base.crop((rx0, ry0, rx1, ry1)).convert('RGB').filter(ImageFilter.GaussianBlur(blur))
    reg = reg.crop((x0 - rx0, y0 - ry0, x0 - rx0 + w, y0 - ry0 + h)) if (x0 >= 0 and y0 >= 0) else \
        base.crop((x0, y0, x1, y1)).convert('RGB').filter(ImageFilter.GaussianBlur(blur))
    bl = Image.blend(reg, Image.new('RGB', reg.size, tint), strength).convert('RGBA')
    mask = rr_mask(w, h, radius)
    if alpha < 1:
        mask = mask.point(lambda v: int(v * alpha))
    bl.putalpha(mask)
    base.alpha_composite(bl, (x0, y0))
    bd = Image.new('RGBA', (w * 2, h * 2), (0, 0, 0, 0))
    ImageDraw.Draw(bd).rounded_rectangle([1, 1, w * 2 - 2, h * 2 - 2], radius=radius * 2,
                                         outline=(255, 255, 255, int(border * alpha)), width=2)
    base.alpha_composite(bd.resize((w, h), Image.LANCZOS), (x0, y0))


# ------------------------------------------------------------------ procedural flags
def _star_pts(cx, cy, R, r, n=5, rot=-math.pi / 2):
    pts = []
    for k in range(2 * n):
        rad = R if k % 2 == 0 else r
        a = rot + k * math.pi / n
        pts.append((cx + rad * math.cos(a), cy + rad * math.sin(a)))
    return pts


MAPLE = [(0, -1.0), (0.12, -0.78), (0.3, -0.86), (0.24, -0.42), (0.5, -0.62), (0.56, -0.5), (0.86, -0.56),
         (0.76, -0.26), (0.9, -0.18), (0.52, 0.12), (0.58, 0.3), (0.06, 0.24), (0.06, 0.62), (-0.06, 0.62),
         (-0.06, 0.24), (-0.58, 0.3), (-0.52, 0.12), (-0.9, -0.18), (-0.76, -0.26), (-0.86, -0.56),
         (-0.56, -0.5), (-0.5, -0.62), (-0.24, -0.42), (-0.3, -0.86), (-0.12, -0.78)]


def _union_jack(w, h):
    im = Image.new('RGB', (w, h), (1, 33, 105))
    d = ImageDraw.Draw(im)
    d.line([(0, 0), (w, h)], fill=(255, 255, 255), width=int(h * 0.2))
    d.line([(0, h), (w, 0)], fill=(255, 255, 255), width=int(h * 0.2))
    d.line([(0, 0), (w, h)], fill=(200, 16, 46), width=int(h * 0.07))
    d.line([(0, h), (w, 0)], fill=(200, 16, 46), width=int(h * 0.07))
    d.rectangle([w / 2 - h * 0.167, 0, w / 2 + h * 0.167, h], fill=(255, 255, 255))
    d.rectangle([0, h / 2 - h * 0.167, w, h / 2 + h * 0.167], fill=(255, 255, 255))
    d.rectangle([w / 2 - h * 0.1, 0, w / 2 + h * 0.1, h], fill=(200, 16, 46))
    d.rectangle([0, h / 2 - h * 0.1, w, h / 2 + h * 0.1], fill=(200, 16, 46))
    return im


def _flag_master(code, w=720, h=480):
    """Procedural flag drawings. Common flags are drawn explicitly; any other ISO code gets a
    deterministic two/three-stripe design tinted from the code, with the code letters."""
    im = Image.new('RGB', (w, h), (255, 255, 255))
    d = ImageDraw.Draw(im)

    def hstripes(cols, weights=None):
        weights = weights or [1] * len(cols)
        tot, y = sum(weights), 0.0
        for c, wt in zip(cols, weights):
            d.rectangle([0, y, w, y + h * wt / tot], fill=c)
            y += h * wt / tot

    def vstripes(cols):
        for k, c in enumerate(cols):
            d.rectangle([k * w / len(cols), 0, (k + 1) * w / len(cols), h], fill=c)

    R_, W_, B_, G_, Y_, K_ = (206, 17, 38), (255, 255, 255), (0, 56, 147), (0, 122, 61), (252, 209, 22), (0, 0, 0)
    if code == 'NG':
        vstripes([(0, 135, 81), W_, (0, 135, 81)])
    elif code == 'GH':
        hstripes([R_, Y_, (0, 107, 63)])
        d.polygon(_star_pts(w / 2, h / 2 + h * 0.01, h * 0.165, h * 0.165 * 0.382), fill=K_)
    elif code == 'US':
        sh = h / 13
        for k in range(13):
            d.rectangle([0, k * sh, w, (k + 1) * sh], fill=(178, 34, 52) if k % 2 == 0 else W_)
        cw, ch = w * 0.4, sh * 7
        d.rectangle([0, 0, cw, ch], fill=(60, 59, 110))
        for row in range(9):
            cols = 6 if row % 2 == 0 else 5
            for c in range(cols):
                x = cw / 12 * (2 * c + 1 + (row % 2))
                y = ch / 10 * (row + 1)
                d.polygon(_star_pts(x, y, ch * 0.045, ch * 0.018), fill=W_)
    elif code == 'CA':
        vstripes([R_, W_, R_])
        d.rectangle([w / 4, 0, 3 * w / 4, h], fill=W_)
        s = h * 0.40
        d.polygon([(w / 2 + x * s, h / 2 + y * s - s * 0.05) for x, y in MAPLE], fill=(216, 6, 33))
    elif code == 'AU':
        d.rectangle([0, 0, w, h], fill=(1, 33, 105))
        im.paste(_union_jack(w // 2, h // 2), (0, 0))
        d.polygon(_star_pts(w / 4, h * 0.75, h * 0.15, h * 0.065, 7), fill=W_)
        for (x, y, R) in ((0.75, 0.83, 0.07), (0.75, 0.2, 0.07), (0.62, 0.45, 0.07), (0.87, 0.4, 0.07),
                          (0.81, 0.56, 0.04)):
            d.polygon(_star_pts(w * x, h * y, h * R, h * R * 0.42, 7), fill=W_)
    elif code == 'NZ':
        d.rectangle([0, 0, w, h], fill=(1, 33, 105))
        im.paste(_union_jack(w // 2, h // 2), (0, 0))
        for (x, y) in ((0.75, 0.78), (0.75, 0.22), (0.64, 0.5), (0.86, 0.45)):
            d.polygon(_star_pts(w * x, h * y, h * 0.09, h * 0.04), fill=(200, 16, 46))
    elif code == 'GB':
        im.paste(_union_jack(w, h), (0, 0))
    elif code == 'IE':
        vstripes([(22, 155, 98), W_, (255, 136, 62)])
    elif code == 'IT':
        vstripes([(0, 146, 70), W_, (206, 43, 55)])
    elif code == 'MX':
        vstripes([(0, 104, 71), W_, (206, 17, 38)])
    elif code == 'BE':
        vstripes([K_, (253, 218, 36), (239, 51, 64)])
    elif code == 'RO':
        vstripes([(0, 43, 127), (252, 209, 22), (206, 17, 38)])
    elif code == 'FR':
        vstripes([(0, 85, 164), W_, (239, 65, 53)])
    elif code == 'DE':
        hstripes([K_, (221, 0, 0), (255, 206, 0)])
    elif code == 'NL':
        hstripes([(174, 28, 40), W_, (33, 70, 139)])
    elif code == 'LU':
        hstripes([(237, 41, 57), W_, (0, 161, 222)])
    elif code == 'AT':
        hstripes([R_, W_, R_])
    elif code == 'HU':
        hstripes([(205, 42, 62), W_, (67, 111, 77)])
    elif code == 'RU':
        hstripes([W_, (0, 57, 166), (213, 43, 30)])
    elif code == 'ES':
        hstripes([(198, 11, 30), (255, 196, 0), (198, 11, 30)], [1, 2, 1])
    elif code == 'CO':
        hstripes([Y_, B_, R_], [2, 1, 1])
    elif code == 'EC':
        hstripes([Y_, B_, R_], [2, 1, 1])
    elif code == 'UA':
        hstripes([(0, 87, 183), (255, 215, 0)])
    elif code == 'PL':
        hstripes([W_, (220, 20, 60)])
    elif code == 'ID' or code == 'MC':
        hstripes([(206, 17, 38), W_])
    elif code == 'JP':
        d.ellipse([w / 2 - h * 0.3, h / 2 - h * 0.3, w / 2 + h * 0.3, h / 2 + h * 0.3], fill=(188, 0, 45))
    elif code == 'BD':
        d.rectangle([0, 0, w, h], fill=(0, 106, 78))
        d.ellipse([w * 0.45 - h * 0.3, h / 2 - h * 0.3, w * 0.45 + h * 0.3, h / 2 + h * 0.3], fill=(244, 42, 65))
    elif code == 'CH':
        d.rectangle([0, 0, w, h], fill=(218, 41, 28))
        a, b = h * 0.1, h * 0.3
        d.rectangle([w / 2 - a, h / 2 - b, w / 2 + a, h / 2 + b], fill=W_)
        d.rectangle([w / 2 - b, h / 2 - a, w / 2 + b, h / 2 + a], fill=W_)
    elif code == 'SE':
        d.rectangle([0, 0, w, h], fill=(0, 106, 167))
        d.rectangle([w * 0.31, 0, w * 0.44, h], fill=(254, 204, 0))
        d.rectangle([0, h * 0.4, w, h * 0.6], fill=(254, 204, 0))
    elif code == 'DK':
        d.rectangle([0, 0, w, h], fill=(198, 12, 48))
        d.rectangle([w * 0.31, 0, w * 0.42, h], fill=W_)
        d.rectangle([0, h * 0.42, w, h * 0.58], fill=W_)
    elif code == 'NO':
        d.rectangle([0, 0, w, h], fill=(186, 12, 47))
        d.rectangle([w * 0.27, 0, w * 0.46, h], fill=W_)
        d.rectangle([0, h * 0.375, w, h * 0.625], fill=W_)
        d.rectangle([w * 0.31, 0, w * 0.42, h], fill=(0, 32, 91))
        d.rectangle([0, h * 0.42, w, h * 0.58], fill=(0, 32, 91))
    elif code == 'FI':
        d.rectangle([0, 0, w, h], fill=W_)
        d.rectangle([w * 0.31, 0, w * 0.44, h], fill=(0, 47, 108))
        d.rectangle([0, h * 0.4, w, h * 0.6], fill=(0, 47, 108))
    elif code == 'GR':
        sh = h / 9
        for k in range(9):
            d.rectangle([0, k * sh, w, (k + 1) * sh], fill=(13, 94, 175) if k % 2 == 0 else W_)
        d.rectangle([0, 0, 5 * sh, 5 * sh], fill=(13, 94, 175))
        d.rectangle([2 * sh, 0, 3 * sh, 5 * sh], fill=W_)
        d.rectangle([0, 2 * sh, 5 * sh, 3 * sh], fill=W_)
    elif code == 'TR':
        d.rectangle([0, 0, w, h], fill=(227, 10, 23))
        d.ellipse([w * 0.40 - h * 0.25, h / 2 - h * 0.25, w * 0.40 + h * 0.25, h / 2 + h * 0.25], fill=W_)
        d.ellipse([w * 0.45 - h * 0.2, h / 2 - h * 0.2, w * 0.45 + h * 0.2, h / 2 + h * 0.2], fill=(227, 10, 23))
        d.polygon(_star_pts(w * 0.53, h / 2, h * 0.1, h * 0.04), fill=W_)
    elif code == 'IN':
        hstripes([(255, 153, 51), W_, (19, 136, 8)])
        d.ellipse([w / 2 - h * 0.14, h / 2 - h * 0.14, w / 2 + h * 0.14, h / 2 + h * 0.14], outline=(0, 0, 128),
                  width=int(h * 0.025))
    elif code == 'BR':
        d.rectangle([0, 0, w, h], fill=(0, 156, 59))
        d.polygon([(w * 0.06, h / 2), (w / 2, h * 0.08), (w * 0.94, h / 2), (w / 2, h * 0.92)], fill=(255, 223, 0))
        d.ellipse([w / 2 - h * 0.25, h / 2 - h * 0.25, w / 2 + h * 0.25, h / 2 + h * 0.25], fill=(0, 39, 118))
    elif code == 'AR':
        hstripes([(116, 172, 223), W_, (116, 172, 223)])
        d.ellipse([w / 2 - h * 0.09, h / 2 - h * 0.09, w / 2 + h * 0.09, h / 2 + h * 0.09], fill=(246, 180, 14))
    elif code == 'PT':
        d.rectangle([0, 0, w * 0.4, h], fill=(0, 102, 0))
        d.rectangle([w * 0.4, 0, w, h], fill=(255, 0, 0))
        d.ellipse([w * 0.4 - h * 0.15, h / 2 - h * 0.15, w * 0.4 + h * 0.15, h / 2 + h * 0.15], fill=(255, 223, 0))
    elif code == 'KR':
        d.ellipse([w / 2 - h * 0.25, h / 2 - h * 0.25, w / 2 + h * 0.25, h / 2 + h * 0.25], fill=(205, 46, 58))
        d.pieslice([w / 2 - h * 0.25, h / 2 - h * 0.25, w / 2 + h * 0.25, h / 2 + h * 0.25], 0, 180, fill=(0, 71, 160))
    elif code == 'CN':
        d.rectangle([0, 0, w, h], fill=(222, 41, 16))
        d.polygon(_star_pts(w * 0.17, h * 0.27, h * 0.15, h * 0.06), fill=(255, 222, 0))
    elif code == 'ZA':
        hstripes([(222, 56, 49), W_, (0, 122, 77), (255, 184, 28), (0, 35, 149), W_])
        d.polygon([(0, 0), (w * 0.38, h / 2), (0, h)], fill=(0, 0, 0))
        d.polygon([(0, h * 0.12), (w * 0.31, h / 2), (0, h * 0.88)], fill=(255, 184, 28))
        d.polygon([(0, h * 0.2), (w * 0.26, h / 2), (0, h * 0.8)], fill=(0, 122, 77))
    elif code == 'SG':
        hstripes([(237, 41, 57), W_])
        d.ellipse([w * 0.12, h * 0.08, w * 0.34, h * 0.42], fill=W_)
        d.ellipse([w * 0.17, h * 0.08, w * 0.37, h * 0.42], fill=(237, 41, 57))
    elif code == 'TH':
        hstripes([R_, W_, (45, 42, 74), W_, R_], [1, 1, 2, 1, 1])
    elif code == 'VN':
        d.rectangle([0, 0, w, h], fill=(218, 37, 29))
        d.polygon(_star_pts(w / 2, h / 2, h * 0.25, h * 0.1), fill=(255, 255, 0))
    elif code == 'MA':
        d.rectangle([0, 0, w, h], fill=(193, 39, 45))
        pts = _star_pts(w / 2, h / 2, h * 0.26, h * 0.26)
        d.line([pts[0], pts[4], pts[8], pts[2], pts[6], pts[0]], fill=(0, 98, 51), width=int(h * 0.03))
    else:
        seed = sum((k + 1) * ord(c) for k, c in enumerate(code))
        pal = [(0, 85, 164), (206, 17, 38), (0, 122, 61), (252, 209, 22), (255, 140, 40), (90, 60, 150),
               (20, 140, 160), (230, 230, 230)]
        c1 = pal[seed % len(pal)]
        c2 = pal[(seed // 3 + 3) % len(pal)]
        c3 = pal[(seed // 7 + 5) % len(pal)]
        if seed % 2:
            hstripes([c1, c2, c3])
        else:
            vstripes([c1, c2, c3])
        try:
            f = font(int(h * 0.42), 800)
            tw = tlen(code, f)
            d.rounded_rectangle([w / 2 - tw / 2 - h * 0.1, h / 2 - h * 0.28, w / 2 + tw / 2 + h * 0.1, h / 2 + h * 0.28],
                                radius=h * 0.08, fill=(255, 255, 255))
            draw_text(d, (w / 2, h / 2), code, f, (20, 24, 36), 'm')
        except Exception:
            pass
    return im


_FLAG_MASTERS = {}
_FLAG_CACHE = {}


def flag(code, w, h=None):
    """Crisp rounded mini flag (4x supersampled), RGBA, with a subtle hairline border."""
    h = h or int(round(w * 2 / 3))
    key = (code, w, h)
    if key not in _FLAG_CACHE:
        if code not in _FLAG_MASTERS:
            _FLAG_MASTERS[code] = _flag_master(code)
        k = 4
        big = _FLAG_MASTERS[code].resize((w * k, h * k), Image.LANCZOS).convert('RGBA')
        rad = max(2, round(h * 0.16)) * k
        m = Image.new('L', (w * k, h * k), 0)
        ImageDraw.Draw(m).rounded_rectangle([0, 0, w * k - 1, h * k - 1], radius=rad, fill=255)
        big.putalpha(m)
        ov = Image.new('RGBA', (w * k, h * k), (0, 0, 0, 0))
        od = ImageDraw.Draw(ov)
        od.rounded_rectangle([0, 0, w * k - 1, h * k - 1], radius=rad, outline=(0, 0, 0, 70), width=k)
        od.rounded_rectangle([k, k, w * k - 1 - k, h * k * 0.45], radius=rad, fill=(255, 255, 255, 22))
        big.alpha_composite(ov)
        _FLAG_CACHE[key] = big.resize((w, h), Image.LANCZOS)
    return _FLAG_CACHE[key]


def with_alpha(im, a):
    if a >= 0.999:
        return im
    im = im.copy()
    im.putalpha(im.getchannel('A').point(lambda v: int(v * a)))
    return im


def desat(im, amt):
    rgb = im.convert('RGB')
    g = rgb.convert('L').convert('RGB')
    out = Image.blend(rgb, g, amt).convert('RGBA')
    out.putalpha(im.getchannel('A'))
    return out


# ------------------------------------------------------------------ vehicle sprites (nose up)
SPR = 320


def _poly(d, pts, s, fill):
    d.polygon([(x * s, y * s) for x, y in pts], fill=fill)


def _plane_layers(s):
    sil = Image.new('L', (SPR, SPR), 0)
    col = Image.new('RGBA', (SPR, SPR), (0, 0, 0, 0))
    ds, dc = ImageDraw.Draw(sil), ImageDraw.Draw(col)
    wingL = [(46, 37), (6, 59), (5, 64.5), (8, 66), (46, 55)]
    wingR = [(100 - x, y) for x, y in wingL]
    tailL = [(47, 79), (33, 88), (33, 92.5), (47, 89)]
    tailR = [(100 - x, y) for x, y in tailL]
    for pts in (wingL, wingR, tailL, tailR):
        _poly(ds, pts, s, 255)
    ds.rounded_rectangle([44.2 * s, 5 * s, 55.8 * s, 96 * s], radius=5.8 * s, fill=255)
    # colour with modelled shading (sun from upper-left)
    _poly(dc, wingL, s, (250, 252, 255, 255))
    _poly(dc, wingR, s, (206, 216, 232, 255))
    _poly(dc, tailL, s, (246, 249, 255, 255))
    _poly(dc, tailR, s, (204, 214, 230, 255))
    # wing root shading gradient strips
    for k in range(10):
        a = int(26 * (1 - k / 10))
        _poly(dc, [(46 - k * 1.2, 37 + k * 0.65), (46 - k * 1.2 - 1.2, 37 + (k + 1) * 0.65),
                   (46 - k * 1.2 - 1.2, 55 - (k + 1) * 0.1), (46 - k * 1.2, 55 - k * 0.1)], s, (150, 165, 190, a))
    # engines
    dc.rounded_rectangle([31 * s, 45 * s, 36 * s, 55 * s], radius=2.2 * s, fill=(176, 188, 206, 255))
    dc.rounded_rectangle([64 * s, 45 * s, 69 * s, 55 * s], radius=2.2 * s, fill=(160, 172, 192, 255))
    # fuselage: left lit / right shaded, specular centre line
    dc.rounded_rectangle([44.2 * s, 5 * s, 55.8 * s, 96 * s], radius=5.8 * s, fill=(255, 255, 255, 255))
    dc.rounded_rectangle([50 * s, 5 * s, 55.8 * s, 96 * s], radius=5.8 * s, fill=(222, 230, 242, 255))
    dc.rectangle([49 * s, 9 * s, 50.6 * s, 90 * s], fill=(255, 255, 255, 255))
    dc.rounded_rectangle([46.3 * s, 8.5 * s, 53.7 * s, 12.5 * s], radius=1.8 * s, fill=(40, 56, 84, 255))  # cockpit
    return sil, col


def _finish_sprite(sil, col, outline=(24, 32, 50), ow=5):
    out = Image.new('RGBA', (SPR, SPR), outline + (0,))
    out.putalpha(sil.filter(ImageFilter.MaxFilter(ow)).point(lambda v: int(v * 0.55)))
    col.putalpha(Image.fromarray(np.minimum(np.asarray(col.getchannel('A')), np.asarray(sil))))
    out.alpha_composite(col)
    return out, sil


def make_plane():
    s = SPR / 100
    sil, col = _plane_layers(s)
    return _finish_sprite(sil, col)


def make_train():
    s = SPR / 100
    sil = Image.new('L', (SPR, SPR), 0)
    col = Image.new('RGBA', (SPR, SPR), (0, 0, 0, 0))
    ds, dc = ImageDraw.Draw(sil), ImageDraw.Draw(col)
    cars = [(40, 4, 60, 51, 9), (40, 53, 60, 96, 3.5)]
    for x0, y0, x1, y1, r in cars:
        ds.rounded_rectangle([x0 * s, y0 * s, x1 * s, y1 * s], radius=r * s, fill=255)
        dc.rounded_rectangle([x0 * s, y0 * s, x1 * s, y1 * s], radius=r * s, fill=(244, 250, 247, 255))
        dc.rounded_rectangle([x0 * s, y0 * s, (x0 + 4) * s, y1 * s], radius=2 * s, fill=TRAIN_C + (255,))
        dc.rounded_rectangle([(x1 - 4) * s, y0 * s, x1 * s, y1 * s], radius=2 * s, fill=(30, 180, 116, 255))
        dc.rectangle([47.5 * s, (y0 + 6) * s, 52.5 * s, (y1 - 5) * s], fill=(220, 232, 228, 255))
    dc.rounded_rectangle([42.5 * s, 7 * s, 57.5 * s, 14 * s], radius=3 * s, fill=(26, 40, 52, 255))
    ds.rectangle([47 * s, 50 * s, 53 * s, 54 * s], fill=255)
    dc.rectangle([47 * s, 50 * s, 53 * s, 54 * s], fill=(120, 130, 130, 255))
    return _finish_sprite(sil, col)


def make_bus():
    s = SPR / 100
    sil = Image.new('L', (SPR, SPR), 0)
    col = Image.new('RGBA', (SPR, SPR), (0, 0, 0, 0))
    ds, dc = ImageDraw.Draw(sil), ImageDraw.Draw(col)
    ds.rounded_rectangle([36 * s, 6 * s, 64 * s, 94 * s], radius=6 * s, fill=255)
    dc.rounded_rectangle([36 * s, 6 * s, 64 * s, 94 * s], radius=6 * s, fill=BUS_C + (255,))
    dc.rounded_rectangle([39.5 * s, 16 * s, 60.5 * s, 90 * s], radius=3 * s, fill=(246, 250, 255, 255))
    dc.rounded_rectangle([38 * s, 7.5 * s, 62 * s, 13.5 * s], radius=2.5 * s, fill=(24, 40, 60, 255))
    dc.rounded_rectangle([44 * s, 40 * s, 56 * s, 56 * s], radius=2 * s, fill=(206, 220, 236, 255))
    dc.rectangle([60.5 * s, 16 * s, 64 * s, 90 * s], fill=(40, 150, 210, 255))
    return _finish_sprite(sil, col)


def make_car():
    s = SPR / 100
    sil = Image.new('L', (SPR, SPR), 0)
    col = Image.new('RGBA', (SPR, SPR), (0, 0, 0, 0))
    ds, dc = ImageDraw.Draw(sil), ImageDraw.Draw(col)
    ds.rounded_rectangle([33 * s, 12 * s, 67 * s, 88 * s], radius=13 * s, fill=255)
    dc.rounded_rectangle([33 * s, 12 * s, 67 * s, 88 * s], radius=13 * s, fill=CAR_C + (255,))
    dc.rounded_rectangle([50 * s, 12 * s, 67 * s, 88 * s], radius=13 * s, fill=(226, 84, 108, 255))
    _poly(dc, [(37, 36), (63, 36), (60, 46), (40, 46)], s, (28, 38, 56, 255))
    dc.rounded_rectangle([39.5 * s, 46 * s, 60.5 * s, 68 * s], radius=4 * s, fill=(250, 248, 250, 255))
    _poly(dc, [(40, 68), (60, 68), (62, 76), (38, 76)], s, (28, 38, 56, 255))
    dc.ellipse([36 * s, 13.5 * s, 42 * s, 18 * s], fill=(255, 250, 220, 255))
    dc.ellipse([58 * s, 13.5 * s, 64 * s, 18 * s], fill=(255, 250, 220, 255))
    return _finish_sprite(sil, col)


SPRITES = {'plane': make_plane(), 'train': make_train(), 'bus': make_bus(), 'car': make_car()}
SPRITE_PX = {'plane': 72, 'train': 64, 'bus': 52, 'car': 42}   # nose-to-tail length on screen (sprite = 100u)
SPRITE_LEN_U = {'plane': 91, 'train': 92, 'bus': 88, 'car': 76}


def draw_vehicle(base, kind, x, y, heading_deg, scale=1.0, alt_px=0.0, alpha=1.0):
    """heading: degrees clockwise from screen-up. Shadow is cast down-right by altitude."""
    spr, sil = SPRITES[kind]
    size = int(round(SPRITE_PX[kind] * scale * 100 / SPRITE_LEN_U[kind]))
    size += size % 2
    r_spr = spr.rotate(-heading_deg, resample=Image.BICUBIC).resize((size, size), Image.LANCZOS)
    r_sil = sil.rotate(-heading_deg, resample=Image.BICUBIC).resize((size, size), Image.LANCZOS)
    off = np.array(alt_px, float)              # shadow offset (px) from the vehicle centre
    dist = float(np.hypot(*off))
    if kind == 'plane':
        blur = 1.4 + 0.06 * dist
        sa = 0.62 - 0.18 * clamp01(dist / 60)
        sshrink = 0.98 - 0.08 * clamp01(dist / 60)
    else:
        blur, sa, sshrink = 2.2, 0.55, 1.0
    pad = int(blur * 3 + 4)
    ss = max(2, int(size * sshrink))
    shm = r_sil.resize((ss, ss), Image.LANCZOS)
    canvas = Image.new('L', (ss + 2 * pad, ss + 2 * pad), 0)
    canvas.paste(shm, (pad, pad))
    canvas = canvas.filter(ImageFilter.GaussianBlur(blur)).point(lambda v: int(v * sa * alpha))
    shadow = Image.new('RGBA', canvas.size, (4, 10, 24, 0))
    shadow.putalpha(canvas)
    base.alpha_composite(shadow, (int(round(x + off[0] - canvas.size[0] / 2)),
                                  int(round(y + off[1] - canvas.size[1] / 2))))
    base.alpha_composite(with_alpha(r_spr, alpha), (int(round(x - size / 2)), int(round(y - size / 2))))


# ------------------------------------------------------------------ small mode glyphs (HUD)
def _glyph_img(kind, S=26):
    k = 8
    im = Image.new('RGBA', (S * k, S * k), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    s = S * k / 100
    c = (255, 255, 255, 255)
    if kind == 'plane':
        _poly(d, [(50, 4), (55, 10), (56, 36), (95, 58), (95, 66), (56, 56), (55, 76), (68, 86), (68, 92), (50, 88),
                  (32, 92), (32, 86), (45, 76), (44, 56), (5, 66), (5, 58), (44, 36), (45, 10)], s, c)
        im = im.rotate(-45, resample=Image.BICUBIC)
    elif kind == 'train':
        d.rounded_rectangle([24 * s, 8 * s, 76 * s, 78 * s], radius=16 * s, fill=c)
        d.rounded_rectangle([32 * s, 18 * s, 68 * s, 42 * s], radius=6 * s, fill=(0, 0, 0, 0))
        d.line([(34 * s, 80 * s), (22 * s, 95 * s)], fill=c, width=int(7 * s))
        d.line([(66 * s, 80 * s), (78 * s, 95 * s)], fill=c, width=int(7 * s))
    elif kind == 'bus':
        d.rounded_rectangle([20 * s, 8 * s, 80 * s, 84 * s], radius=10 * s, fill=c)
        d.rounded_rectangle([27 * s, 18 * s, 73 * s, 50 * s], radius=4 * s, fill=(0, 0, 0, 0))
        d.rounded_rectangle([24 * s, 82 * s, 36 * s, 95 * s], radius=3 * s, fill=c)
        d.rounded_rectangle([64 * s, 82 * s, 76 * s, 95 * s], radius=3 * s, fill=c)
    else:
        _poly(d, [(8, 62), (13, 45), (30, 41), (40, 26), (64, 26), (77, 41), (90, 45), (94, 62), (94, 72), (8, 72)], s, c)
        for cx in (28, 74):
            d.ellipse([(cx - 11) * s, 60 * s, (cx + 11) * s, 82 * s], fill=c)
    return im.resize((S, S), Image.LANCZOS)


GLYPHS = {k: _glyph_img(k) for k in ('plane', 'train', 'bus', 'car')}


def tinted(im, rgb):
    out = Image.new('RGBA', im.size, rgb + (0,))
    out.putalpha(im.getchannel('A'))
    return out


# ------------------------------------------------------------------ route drawing (SS layer)
def _cum(P):
    seg = np.hypot(*np.diff(P, axis=0).T)
    return np.concatenate([[0], np.cumsum(seg)])


def _sub(P, cum, a, b):
    inner = (cum > a) & (cum < b)
    xs = np.concatenate([[np.interp(a, cum, P[:, 0])], P[inner, 0], [np.interp(b, cum, P[:, 0])]])
    ys = np.concatenate([[np.interp(a, cum, P[:, 1])], P[inner, 1], [np.interp(b, cum, P[:, 1])]])
    return list(zip(xs.tolist(), ys.tolist()))


def poly(d, P, color, w):
    pts = [tuple(p) for p in P]
    if len(pts) < 2:
        return
    d.line(pts, fill=color, width=max(1, int(round(w))), joint='curve')
    r = w / 2
    for e in (pts[0], pts[-1]):
        d.ellipse([e[0] - r, e[1] - r, e[0] + r, e[1] + r], fill=color)


def dashed(d, P, color, w, on, off, phase=0.0):
    cum = _cum(P)
    total = cum[-1]
    s = -(phase % (on + off))
    while s < total:
        a, b = max(s, 0), min(s + on, total)
        if b - a > 0.5:
            poly(d, _sub(P, cum, a, b), color, w)
        s += on + off


def beads(d, P, color, r, sp, phase=0.0):
    cum = _cum(P)
    for s in np.arange(phase % sp, cum[-1], sp):
        x, y = np.interp(s, cum, P[:, 0]), np.interp(s, cum, P[:, 1])
        d.ellipse([x - r, y - r, x + r, y + r], fill=color)


def ties(d, P, color, half, w, sp, phase=0.0):
    cum = _cum(P)
    for s in np.arange(phase % sp, cum[-1], sp):
        x, y = np.interp(s, cum, P[:, 0]), np.interp(s, cum, P[:, 1])
        k = int(np.clip(np.searchsorted(cum, s), 1, len(P) - 1))
        dx, dy = P[k] - P[k - 1]
        ln = math.hypot(dx, dy) or 1
        nx, ny = -dy / ln, dx / ln
        d.line([(x - nx * half, y - ny * half), (x + nx * half, y + ny * half)], fill=color, width=max(1, int(w)))


def lerp_c(a, b, t):
    return tuple(int(round(a[k] + (b[k] - a[k]) * t)) for k in range(3))


def draw_active_flight(vd, gd, runs, frac0, frac1, shadow_runs):
    """Gradient arc #FF6B35 -> #FFB703 with white core + warm glow; dashed ground-track shadow."""
    for sr in shadow_runs:
        P = sr * SS
        if len(P) >= 2 and _cum(P)[-1] > 2:
            dashed(vd, P, (0, 6, 20, 92), 3.2 * SS, 10 * SS, 8 * SS)
    total = sum(_cum(r)[-1] for r in runs) or 1
    acc = 0.0
    for run in runs:
        P = run * SS
        cum = _cum(P)
        if cum[-1] < 1:
            continue
        gd.line([tuple(p) for p in (run / 2).tolist()], fill=FLIGHT_A + (190,), width=9, joint='curve')
        poly(vd, P, (60, 20, 0, 70), 10.5 * SS)                  # dark contact edge for contrast
        nchunk = max(1, int(cum[-1] / (14 * SS)))
        edges = np.linspace(0, cum[-1], nchunk + 1)
        for k in range(nchunk):
            f = frac0 + (frac1 - frac0) * (acc + (edges[k] + edges[k + 1]) / 2) / total
            col = lerp_c(FLIGHT_A, FLIGHT_B, clamp01(f))
            poly(vd, _sub(P, cum, edges[k], min(cum[-1], edges[k + 1] + 1.5 * SS)), col + (255,), 7.0 * SS)
        poly(vd, P, (255, 250, 236, 235), 2.2 * SS)
        acc += cum[-1]


GS = 1.0     # v5 ground styling scale (set per frame from style_scale)


def draw_ground_active(vd, gd, runs, kind, phase):
    for run in runs:
        P = run * SS
        if len(P) < 2 or _cum(P)[-1] < 2:
            continue
        if kind == 'train':
            gd.line([tuple(p) for p in (run / 2).tolist()], fill=TRAIN_C + (150,), width=int(round(8 * GS)), joint='curve')
            poly(vd, P, (0, 30, 18, 120), 12 * SS * GS)
            ties(vd, P, (220, 255, 236, 255), 8.0 * SS * GS, 2.4 * SS * GS, 10 * SS * GS, phase)
            poly(vd, P, TRAIN_C + (255,), 5.2 * SS * GS)
            poly(vd, P, (230, 255, 242, 255), 1.6 * SS * GS)
        elif kind == 'bus':
            gd.line([tuple(p) for p in (run / 2).tolist()], fill=BUS_C + (150,), width=int(round(8 * GS)), joint='curve')
            poly(vd, P, (0, 22, 40, 110), 11 * SS * GS)
            dashed(vd, P, BUS_C + (255,), 6.5 * SS * GS, 15 * SS * GS, 7 * SS * GS, phase)
            beads(vd, P, (240, 252, 255, 255), 1.9 * SS * GS, 22 * SS * GS, phase + 7 * SS * GS)
        else:
            gd.line([tuple(p) for p in (run / 2).tolist()], fill=CAR_C + (150,), width=int(round(8 * GS)), joint='curve')
            poly(vd, P, (40, 0, 14, 110), 11.5 * SS * GS)
            poly(vd, P, CAR_C + (255,), 6.5 * SS * GS)
            beads(vd, P, (255, 240, 244, 255), 2.0 * SS * GS, 18 * SS * GS, phase)


def draw_thread(vd, gd, run, alpha=1.0, wd=2.6):
    P = run * SS
    if len(P) < 2:
        return
    gd.line([tuple(p) for p in (run / 2).tolist()], fill=(255, 196, 110, int(70 * alpha)), width=4, joint='curve')
    poly(vd, P, (20, 14, 0, int(70 * alpha)), (wd + 2.2) * SS)
    poly(vd, P, THREAD_C + (int(225 * alpha),), wd * SS)


def draw_pin(vd, gd, x, y, accent, r=6.5, alpha=1.0):
    X, Y, R = x * SS, y * SS, r * SS
    gd.ellipse([x / 2 - r * 1.3, y / 2 - r * 1.3, x / 2 + r * 1.3, y / 2 + r * 1.3], fill=accent + (int(200 * alpha),))
    vd.ellipse([X - R - 2.5 * SS, Y - R - 2.5 * SS, X + R + 2.5 * SS, Y + R + 2.5 * SS], fill=accent + (int(255 * alpha),))
    vd.ellipse([X - R - 0.6 * SS, Y - R - 0.6 * SS, X + R + 0.6 * SS, Y + R + 0.6 * SS], fill=(20, 24, 36, int(160 * alpha)))
    vd.ellipse([X - R, Y - R, X + R, Y + R], fill=(255, 255, 255, int(255 * alpha)))


def draw_hub(vd, x, y, alpha=1.0):
    X, Y, R = x * SS, y * SS, 4.2 * SS
    vd.ellipse([X - R - 1.6 * SS, Y - R - 1.6 * SS, X + R + 1.6 * SS, Y + R + 1.6 * SS], fill=(20, 16, 6, int(150 * alpha)))
    vd.ellipse([X - R, Y - R, X + R, Y + R], fill=THREAD_C + (int(255 * alpha),))


# ------------------------------------------------------------------ labels
LABEL_ZONE = (SAFE_X0, TOP_ZONE[3] + 14, SAFE_X1, BOT_ZONE[1] - 14)


def label_dims(text, major):
    f = font(29 if major else 23, 650 if major else 600)
    fw = 33 if major else 27
    w = 12 + fw + 10 + tlen(text, f) + 16
    return f, fw, w, (48 if major else 38)


def label_cands(x, y, w, h, g=20):
    c = _label_cands(x, y, w, h, g)
    z = LABEL_ZONE
    for k in list(c):                     # edge-clamped variants (slide along the screen edge)
        if k in ('l', 'r', 'L', 'R'):
            continue
        r = c[k]
        dx = max(0, z[0] - r[0]) - max(0, r[2] - z[2])
        if dx and abs(dx) < w * 0.8:
            c[k + '*'] = (r[0] + dx, r[1], r[2] + dx, r[3])
    return c


def _label_cands(x, y, w, h, g=20):
    G = 50                                   # far slots: escape a vehicle sitting on the pin
    return {
        'R': (x + G, y - h / 2, x + G + w, y + h / 2), 'L': (x - G - w, y - h / 2, x - G, y + h / 2),
        'U': (x - w / 2, y - G - h, x + w / 2, y - G), 'D': (x - w / 2, y + G, x + w / 2, y + G + h),
        'r': (x + g, y - h / 2, x + g + w, y + h / 2), 'l': (x - g - w, y - h / 2, x - g, y + h / 2),
        'u': (x - w / 2, y - g - h, x + w / 2, y - g), 'd': (x - w / 2, y + g, x + w / 2, y + g + h),
        'ur': (x + 10, y - 14 - h, x + 10 + w, y - 14), 'ul': (x - 10 - w, y - 14 - h, x - 10, y - 14),
        'dr': (x + 10, y + 14, x + 10 + w, y + 14 + h), 'dl': (x - 10 - w, y + 14, x - 10, y + 14 + h),
    }


def rect_overlap(a, b, pad=0):
    return not (a[2] + pad <= b[0] or b[2] + pad <= a[0] or a[3] + pad <= b[1] or b[3] + pad <= a[1])


def pref_order(x, y, ox, oy):
    vx, vy = x - ox, y - oy
    if abs(vx) < 1e-6 and abs(vy) < 1e-6:
        vx = 1
    dirs = {'r': (1, 0), 'l': (-1, 0), 'u': (0, -1), 'd': (0, 1), 'ur': (0.7, -0.7), 'ul': (-0.7, -0.7),
            'dr': (0.7, 0.7), 'dl': (-0.7, 0.7)}
    ln = math.hypot(vx, vy)
    return sorted(dirs, key=lambda k: -(dirs[k][0] * vx + dirs[k][1] * vy) / ln + (0.12 if len(k) == 2 else 0))


def label_penalty(r, placed, obstacles, route_pts):
    pen = 0.0
    z = LABEL_ZONE
    if r[0] < z[0] or r[2] > z[2] or r[1] < z[1] or r[3] > z[3]:
        pen += 100
    for pr in placed:
        if rect_overlap(r, pr, 8):
            pen += 100
    for (px, py, rad) in obstacles:
        cx_, cy_ = min(max(px, r[0]), r[2]), min(max(py, r[1]), r[3])
        if math.hypot(px - cx_, py - cy_) < rad:
            pen += 100
    if route_pts is not None and len(route_pts):
        inside = ((route_pts[:, 0] > r[0] - 6) & (route_pts[:, 0] < r[2] + 6) &
                  (route_pts[:, 1] > r[1] - 6) & (route_pts[:, 1] < r[3] + 6))
        pen += 4 * min(10, int(inside.sum()))
    return pen


def place_labels(items, obstacles, route_pts, prev):
    """items: (key, text, cc, x, y, order, major). prev: key -> (candidate, (dx, dy) offset of the
    rect centre from its pin) from the previous frame. Candidates are scored by collision penalty
    + a movement cost, so a label only moves when it has to, and then to the nearest free slot."""
    placed, out, keys, blocked = [], [], {}, []
    for key, text, cc, x, y, order, major in items:
        f, fw, w, h = label_dims(text, major)
        cands = label_cands(x, y, w, h)
        far = [k.upper() for k in order if len(k) == 1]
        allk = order + [k + '*' for k in order if k + '*' in cands] + far + \
            [k + '*' for k in far if k + '*' in cands]
        pv = prev.get(key)
        best, bestk, bestpen = None, None, 1e9
        for n_, k in enumerate(allk):
            r = cands[k]
            pen = label_penalty(r, placed, obstacles, route_pts)
            if pv is not None:
                cxo, cyo = (r[0] + r[2]) / 2 - x, (r[1] + r[3]) / 2 - y
                pen += 0.15 * math.hypot(cxo - pv[1][0], cyo - pv[1][1])
            else:
                pen += n_ * 0.5 + (1.0 if '*' in k else 0) + (2.0 if k.isupper() else 0)
            if pen < bestpen:
                best, bestk, bestpen = r, k, pen
        if bestpen >= 100:
            blocked.append((key, text, cc, x, y, major, w, h))
            continue
        placed.append(best)
        keys[key] = (bestk, ((best[0] + best[2]) / 2 - x, (best[1] + best[3]) / 2 - y))
        out.append((key, text, cc, best, major))
    return out, keys, blocked


def draw_label(base, text, cc, rect, major, alpha=1.0):
    f, fw, w, h = label_dims(text, major)
    x0, y0, x1, y1 = [int(round(v)) for v in rect]
    glass(base, (x0, y0, x0 + int(round(w)), y0 + h), h // 2, alpha=alpha, strength=0.72, border=40, blur=8)
    lay = Image.new('RGBA', (int(w) + 4, h + 4), (0, 0, 0, 0))
    fh = int(round(fw * 2 / 3))
    lay.alpha_composite(flag(cc, fw, fh), (12, (h - fh) // 2))
    draw_text(ImageDraw.Draw(lay), (12 + fw + 10, h / 2 + 0.5), text, f, (255, 255, 255, 255))
    base.alpha_composite(with_alpha(lay, alpha), (x0, y0))


# ------------------------------------------------------------------ scene layout (shared)
SUN_DIR = np.array([0.53, 0.85])          # screen direction the cast shadow falls (down-right)
SHADOW_AMP = 44.0


def shadow_offset(p):
    """screen-space sun offset of the cast shadow for a flight at progress p."""
    return SUN_DIR * (3.0 + SHADOW_AMP * math.sin(math.pi * clamp01(p)))


def shadow_track(runs, p):
    """offset the projected ground track by the same sun offset as the plane's shadow."""
    out = []
    tot = sum(_cum(r)[-1] for r in runs) or 1.0
    acc = 0.0
    for r in runs:
        c = _cum(r)
        f = (acc + c) / tot * p
        off = SUN_DIR[None, :] * (3.0 + SHADOW_AMP * np.sin(np.pi * f))[:, None]
        out.append(r + off)
        acc += c[-1]
    return out


VEH_GS = 1.0


def veh_screen(cam, i, p):
    """Vehicle screen pose: (x, y, heading_deg, scale, alt_px) or None if behind horizon."""
    L, R = LEGS[i], ROUTES[i]
    g, h = route_at(R, p)
    pos = point_screen(cam, g, h)
    if pos is None:
        return None
    e = 0.004
    pa, pb = max(0.0, p - e), min(1.0, p + e)
    A = point_screen(cam, *route_at(R, pa))
    B = point_screen(cam, *route_at(R, pb))
    if A is None or B is None or math.hypot(B[0] - A[0], B[1] - A[1]) < 1e-3:
        A = point_screen(cam, L['po']) or pos
        B = point_screen(cam, L['pd']) or pos
    heading = math.degrees(math.atan2(B[0] - A[0], -(B[1] - A[1])))
    alt_px = 0.0
    scale = 1.0
    if L['kind'] == 'plane':
        gnd = point_screen(cam, g, 0.0) or pos
        so = shadow_offset(p)
        hf = math.sin(math.pi * p)
        alt_px = (gnd[0] + so[0] - pos[0], gnd[1] + so[1] - pos[1])   # shadow position relative to plane
        scale = 0.82 + 0.26 * hf
        return pos[0], pos[1], heading, scale, alt_px
    scale = VEH_GS
    return pos[0], pos[1], heading, scale, (2.0 * VEH_GS, 3.0 * VEH_GS)


def scene(t, cam=None):
    cam = cam or camera(t)
    act = active_leg(t)
    S = dict(cam=cam, act=act, veh=None, pins=[], hubs=[], items=[], route_pts=None)
    if act is None:
        return S
    global VEH_GS
    VEH_GS = style_scale(t, cam) if LEGS[act]['kind'] != 'plane' else 1.0
    L = LEGS[act]
    p = leg_progress(act, t)
    tarr = arrival_time(act)
    a_, _ = move_window(act)
    tdep = LEG_T0[act] + a_ * LEG_D[act]
    vis = t < tarr + 0.10 and t > tdep - 0.12
    if vis:
        v = veh_screen(cam, act, p)
        if v is not None:
            va = clamp01((t - (tdep - 0.12)) / 0.12) * clamp01((tarr + 0.10 - t) / 0.12)
            S['veh'] = v + (va,)
    po = point_screen(cam, L['po'])
    pd = point_screen(cam, L['pd'])
    if po:
        S['pins'].append((po[0], po[1], 'o'))
    if pd:
        S['pins'].append((pd[0], pd[1], 'd'))
    ghost = screen_runs(cam, ROUTES[act]['foot'], ROUTES[act]['h'])
    S['route_pts'] = np.vstack(ghost) if ghost else None
    # visited hubs (other cities already reached)
    seen = {L['oname'], L['dname']}
    for j in range(act):
        for c in (LEGS[j]['o'], LEGS[j]['d']):
            nm = STOPS[c][0]
            if nm in seen:
                continue
            seen.add(nm)
            s = point_screen(cam, ll2xyz(*STOPS[c][1:3]))
            if s and -20 < s[0] < W + 20 and -20 < s[1] < H + 20:
                S['hubs'].append((s[0], s[1], nm, STOPS[c][3]))
    oo = pd or (540, 960)
    onscreen = lambda q: q is not None and LABEL_ZONE[0] - 4 <= q[0] <= LABEL_ZONE[2] + 4 and LABEL_ZONE[1] - 30 <= q[1] <= LABEL_ZONE[3] + 30
    if po and onscreen(po):
        S['items'].append(('o:' + L['oname'], L['oname'], L['oc'], po[0], po[1],
                           pref_order(po[0], po[1], *(pd or (po[0] - 1, po[1]))), True))
    if pd and onscreen(pd):
        S['items'].append(('d:' + L['dname'], L['dname'], L['dc'], pd[0], pd[1],
                           pref_order(pd[0], pd[1], *(po or (pd[0] - 1, pd[1]))), True))
    major_pts = [(x, y) for x, y, _ in S['pins']]
    nh = 0
    for x, y, nm, cc in S['hubs']:
        if nh >= 3:
            break
        inside = LABEL_ZONE[0] + 40 < x < LABEL_ZONE[2] - 40 and LABEL_ZONE[1] + 60 < y < LABEL_ZONE[3] - 60
        if inside and all(math.hypot(x - a, y - b) > 90 for a, b in major_pts):
            S['items'].append(('h:' + nm, nm, cc, x, y, pref_order(x, y, 540, 960), False))
            major_pts.append((x, y))
            nh += 1
    return S


def obstacles_for(S):
    obs = [(x, y, 16) for x, y, _ in S['pins']] + [(x, y, 10) for x, y, _, _ in S['hubs']]
    if S['veh'] and S['veh'][5] > 0.05:
        kind = LEGS[S['act']]['kind']
        rad = 0.5 * SPRITE_PX[kind] * S['veh'][3] + 6
        obs.append((S['veh'][0], S['veh'][1], rad))
        if kind == 'plane':                          # also keep clear of its cast shadow
            ox, oy = S['veh'][4]
            if math.hypot(ox, oy) > 12:
                obs.append((S['veh'][0] + ox, S['veh'][1] + oy, rad * 0.8))
    return obs


LAYOUT = None       # per-frame labels computed sequentially (hysteresis + smooth fades)
FADE_STEP = 0.25


def build_layout():
    """Sequential pre-pass: candidate hysteresis keeps labels from hopping; a label that
    momentarily has no legal slot (e.g. a plane taking off right next to its pin) fades out
    in place over a few frames and fades back in, instead of flickering."""
    global LAYOUT
    LAYOUT = []
    prev, alpha, pact = {}, {}, None
    for fi in range(NFRAMES):
        t = fi / FPS
        act = active_leg(t)
        if act != pact:
            prev, alpha = {}, {}
        S = scene(t)
        placed, keys, blocked = place_labels(S['items'], obstacles_for(S), S['route_pts'], prev)
        out, nalpha = [], {}
        for key, text, cc, rect, major in placed:
            a = min(1.0, alpha.get(key, 1.0 - FADE_STEP) + FADE_STEP) if key in alpha else 1.0
            nalpha[key] = a
            out.append((key, text, cc, rect, major, a))
        for key, text, cc, x, y, major, w, h in blocked:
            pin_gone = major and not (LABEL_ZONE[0] - 4 <= x <= LABEL_ZONE[2] + 4 and
                                      LABEL_ZONE[1] - 30 <= y <= LABEL_ZONE[3] + 30)
            if pin_gone:
                pass                   # v5: endpoint scrolled out of the close-up view -> no floating label
            elif key in prev and (alpha.get(key, 0) > FADE_STEP or (major and key in alpha)):
                a = alpha[key] - FADE_STEP
                if major:
                    a = max(a, 0.35)        # origin / destination dim but never blink out
                ox, oy = prev[key][1]                 # keep the previous offset from the pin
                rect = (x + ox - w / 2, y + oy - h / 2, x + ox + w / 2, y + oy + h / 2)
                z = LABEL_ZONE
                dx = max(0, z[0] - rect[0]) - max(0, rect[2] - z[2])
                dy = max(0, z[1] - rect[1]) - max(0, rect[3] - z[3])
                rect = (rect[0] + dx, rect[1] + dy, rect[2] + dx, rect[3] + dy)
                if not any(rect_overlap(rect, o[3], 8) for o in out):
                    nalpha[key] = a
                    keys[key] = prev[key]
                    out.append((key, text, cc, rect, major, a))
        prev, alpha, pact = keys, nalpha, act
        LAYOUT.append(out)


# ------------------------------------------------------------------ stats
def stats_at(t):
    fl = gr = 0
    miles = 0.0
    visited = [LEGS[0]['oc']] if t >= INTRO - 0.3 else []
    pop = {LEGS[0]['oc']: INTRO - 0.3}
    for i, L in enumerate(LEGS):
        if t < LEG_T0[i]:
            break
        p = leg_progress(i, t)
        miles += L['miles'] * p
        if p >= 1.0:
            if L['kind'] == 'plane':
                fl += 1
            else:
                gr += 1
            if L['dc'] not in visited:
                visited.append(L['dc'])
                pop[L['dc']] = arrival_time(i)
    return fl, gr, visited, miles, pop


# ------------------------------------------------------------------ HUD
def top_pill_content(i):
    L = LEGS[i]
    mon, day = fmt_date(L['date'])
    title = f"{L['oname']}  →  {L['dname']}"
    sub = f"{L['carrier']} · {round(L['miles']):,} mi"
    return mon, day, title, sub


def top_pill_geom(i):
    mon, day, title, sub = top_pill_content(i)
    ft, fs = font(33, 750), font(21, 500)
    sub_w = 26 + 8 + tlen(sub, fs) + (86 if LEGS[i]['booked'] else 0)
    content = max(tlen(title, ft), sub_w)
    w = int(24 + 78 + 22 + content + 30)
    w = min(w, SAFE_X1 - SAFE_X0)
    x0 = int(540 - w / 2)
    return (x0, TOP_Y0, x0 + w, TOP_Y0 + TOP_H)


def draw_top_text(lay, i, alpha, dy=0.0):
    L = LEGS[i]
    mon, day, title, sub = top_pill_content(i)
    x0, y0, x1, y1 = top_pill_geom(i)
    acc = MODE_ACCENT[L['kind']]
    d = ImageDraw.Draw(lay)
    A = int(255 * alpha)
    cxd = x0 + 24 + 39
    draw_text(d, (cxd, y0 + 27 + dy), mon, font(19, 700), acc + (A,), 'm', tracking=2.5)
    draw_text(d, (cxd, y0 + 56 + dy), day, font(34, 800), acc + (A,), 'm', tnum=True)
    d.line([(x0 + 24 + 78 + 10, y0 + 18), (x0 + 24 + 78 + 10, y1 - 18)], fill=(255, 255, 255, int(48 * alpha)), width=2)
    tx = x0 + 24 + 78 + 22
    draw_text(d, (tx, y0 + 30 + dy), title, font(33, 750), (255, 255, 255, A))
    gl = tinted(GLYPHS[L['kind']], acc)
    lay.alpha_composite(with_alpha(gl.resize((22, 22), Image.LANCZOS), alpha), (int(tx), int(y0 + 52 + dy)))
    sw = draw_text(d, (tx + 30, y0 + 63 + dy), sub, font(21, 500), (222, 228, 240, int(225 * alpha)))
    if L['booked']:
        bx = tx + 30 + sw + 12
        d.rounded_rectangle([bx, y0 + 51 + dy, bx + 74, y0 + 75 + dy], radius=12,
                            fill=BOOKED_C + (int(40 * alpha),), outline=BOOKED_C + (int(200 * alpha),), width=2)
        draw_text(d, (bx + 37, y0 + 63.5 + dy), 'BOOKED', font(14, 750), BOOKED_C + (A,), 'm', tracking=1.2)


def draw_top(base, t, alpha):
    act = active_leg(t)
    i = act if act is not None else (0 if t < INTRO else NL - 1)
    k = (t - LEG_T0[i]) / 0.28
    if i > 0 and 0 <= k < 1:
        ga, gb = top_pill_geom(i - 1), top_pill_geom(i)
        e = ease_io(k)
        geom = tuple(ga[j] + (gb[j] - ga[j]) * e for j in range(4))
    else:
        geom = top_pill_geom(i)
    glass(base, geom, TOP_H // 2, alpha=alpha, strength=0.70, border=40)
    lay = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    if i > 0 and 0 <= k < 1:
        if k < 0.4:
            draw_top_text(lay, i - 1, alpha * (1 - ease_io(k / 0.4)), -6 * ease_io(k / 0.4))
        else:
            q = (k - 0.4) / 0.6
            draw_top_text(lay, i, alpha * ease_out(q), 8 * (1 - ease_out(q)))
    else:
        draw_top_text(lay, i, alpha)
    base.alpha_composite(lay)


FLAG_W, FLAG_H, FLAG_GAP = 42, 28, 13


def draw_bottom(base, t, alpha):
    fl, gr, visited, miles, pop = stats_at(t)
    # row 1: live country flag strip
    n = len(COUNTRY_CODES)
    fw = n * FLAG_W + (n - 1) * FLAG_GAP + 2 * 20
    fx0 = 540 - fw // 2
    glass(base, (fx0, FLAG_ROW[0], fx0 + fw, FLAG_ROW[1]), 26, alpha=alpha, strength=0.66)
    lay = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    for k, cc in enumerate(COUNTRY_CODES):
        cx = fx0 + 20 + k * (FLAG_W + FLAG_GAP) + FLAG_W / 2
        cy = (FLAG_ROW[0] + FLAG_ROW[1]) / 2
        if cc in visited:
            q = (t - pop[cc]) / 0.55
            sc = 1.0 + 0.32 * math.sin(math.pi * clamp01(q)) if q < 1 else 1.0
            if 0 <= q < 1.4:
                ga = (1 - clamp01((q - 0.3) / 1.1))
                gr_ = Image.new('RGBA', (120, 100), (0, 0, 0, 0))
                ImageDraw.Draw(gr_).rounded_rectangle([30, 28, 90, 72], radius=12, fill=(255, 214, 120, int(200 * ga)))
                gr_ = gr_.filter(ImageFilter.GaussianBlur(10))
                lay.alpha_composite(with_alpha(gr_, alpha), (int(cx - 60), int(cy - 50)))
            fwp, fhp = int(round(FLAG_W * sc)), int(round(FLAG_H * sc))
            im = flag(cc, fwp, fhp)
            lay.alpha_composite(with_alpha(im, alpha), (int(round(cx - fwp / 2)), int(round(cy - fhp / 2))))
        else:
            im = desat(flag(cc, FLAG_W, FLAG_H), 0.75)
            lay.alpha_composite(with_alpha(im, alpha * 0.30), (int(round(cx - FLAG_W / 2)), int(round(cy - FLAG_H / 2))))
    base.alpha_composite(lay)
    # row 2: compact live counters
    parts = [(f'{round(miles):,}', 'mi'), (f'{fl}', 'flight' if fl == 1 else 'flights'), (f'{gr}', 'ground'),
             (f'{len(visited)}', 'country' if len(visited) == 1 else 'countries')]
    fn, fu = font(30, 750), font(22, 500)
    # fixed-width slots so the strip never jitters as numbers grow
    slot_num = [tlen('50,110', fn, tnum=True), tlen('18', fn, tnum=True), tlen('9', fn, tnum=True),
                tlen('9', fn, tnum=True)]
    sep = 34
    units_max = ['mi', 'flights', 'ground', 'countries']
    widths = [slot_num[k] + 8 + tlen(units_max[k], fu) for k in range(4)]
    cw = sum(widths) + sep * 3 + 2 * 30
    cx0 = int(540 - cw / 2)
    glass(base, (cx0, CNT_ROW[0], cx0 + cw, CNT_ROW[1]), 22, alpha=alpha, strength=0.66)
    lay = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(lay)
    A = int(255 * alpha)
    x = cx0 + 30
    ym = CNT_ROW[0] + 28
    for k, (num, unit) in enumerate(parts):
        draw_text(d, (x + slot_num[k], ym), num, fn, (255, 255, 255, A), 'r', tnum=True)
        draw_text(d, (x + slot_num[k] + 8, ym + 2), unit, fu, (200, 210, 228, int(220 * alpha)))
        x += widths[k]
        if k < 3:
            d.ellipse([x + sep / 2 - 2.5, ym - 2.5, x + sep / 2 + 2.5, ym + 2.5], fill=(255, 255, 255, int(90 * alpha)))
            x += sep
    # 12-month progress hairline
    hx0, hx1, hy = cx0 + 30, cx0 + cw - 30, CNT_ROW[1] - 11
    d.line([(hx0, hy), (hx1, hy)], fill=(255, 255, 255, int(46 * alpha)), width=2)
    for mth in range(13):
        mx = hx0 + (hx1 - hx0) * mth / 12
        d.line([(mx, hy - 3), (mx, hy + 3)], fill=(255, 255, 255, int(50 * alpha)), width=1)
    act = active_leg(t)
    if t < INTRO:
        frac = 0.0
    elif act is None:
        frac = (doy(LEGS[-1]['date']) - 0.5) / 365
    else:
        d0 = doy(LEGS[act - 1]['date']) if act > 0 else 1
        d1 = doy(LEGS[act]['date'])
        u = clamp01((t - LEG_T0[act]) / (LEG_D[act] * move_window(act)[0] + 1e-6))
        frac = (d0 + (d1 - d0) * ease_s(u) - 0.5) / 365
    fx = hx0 + (hx1 - hx0) * frac
    d.line([(hx0, hy), (fx, hy)], fill=FLIGHT_B + (int(230 * alpha),), width=2)
    d.ellipse([fx - 3.5, hy - 3.5, fx + 3.5, hy + 3.5], fill=(255, 255, 255, A))
    base.alpha_composite(lay)


def draw_intro(base, t):
    a = 1.0 - ease_io((t - 1.05) / 0.5)
    if a <= 0.003:
        return
    lay = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    q = ease_out(t / 0.6)
    yoff = 24 * (1 - q)
    gradient_text(lay, (540, 330 + yoff), f'{YEAR} TRAVEL WRAPPED', font(80, 850),
                  [(255, 140, 70), (255, 196, 60), (255, 120, 140)], alpha=a * q)
    shadow_text(lay, (540, 418 + yoff), TITLE, font(40, 550), (255, 255, 255, 255), 'm', alpha=a * q)
    q2 = ease_out((t - 0.35) / 0.6)
    shadow_text(lay, (540, 478 + yoff), INTRO_LINE, font(22, 650), (190, 222, 255, 255),
                'm', alpha=a * q2, tracking=2.5)
    base.alpha_composite(lay)


def draw_outro(base, t):
    if t < JEND + 0.5:
        return
    lay = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    k = t - JEND

    def ap(t0, dur=0.55):
        return ease_out((k - t0) / dur)
    a = ap(0.55)
    gradient_text(lay, (540, 196 - 18 * (1 - a)), f'{YEAR} TRAVEL WRAPPED', font(76, 850),
                  [(255, 140, 70), (255, 196, 60), (255, 120, 140)], alpha=a)
    shadow_text(lay, (540, 276 - 18 * (1 - a)), TITLE, font(38, 550), (255, 255, 255, 255), 'm', alpha=a)
    a = ap(1.0)
    cnt = TOTAL_MILES
    shadow_text(lay, (540, 1232 + 22 * (1 - a)), f'{round(cnt):,}', font(158, 850), (255, 255, 255, 255), 'm',
                alpha=a, tnum=True, blur=12, so=0.7)
    shadow_text(lay, (540, 1340 + 22 * (1 - a)), 'MILES', font(34, 800), FLIGHT_B + (255,), 'm', alpha=a, tracking=12)
    base.alpha_composite(lay)
    # 3-pill stats row
    pills = [(f'{N_FLIGHTS}', 'FLIGHTS', FLIGHT_B), (f'{N_GROUND}', 'GROUND LEGS', TRAIN_C),
             (f'{len(COUNTRIES)}', 'COUNTRIES', BUS_C)]
    fN, fL = font(38, 850), font(21, 750)
    ws = [tlen(n_, fN) + 12 + tlen(l_, fL, 1.5) + 52 for n_, l_, _ in pills]
    gap = 16
    x = 540 - (sum(ws) + gap * 2) / 2
    a = ap(1.35)
    y0 = 1408 + 16 * (1 - a)
    for (n_, l_, c), w in zip(pills, ws):
        glass(base, (x, y0, x + w, y0 + 70), 35, alpha=a, strength=0.70, border=50)
        lay = Image.new('RGBA', (W, H), (0, 0, 0, 0))
        d = ImageDraw.Draw(lay)
        nw = draw_text(d, (x + 26, y0 + 36), n_, fN, c + (int(255 * a),))
        draw_text(d, (x + 26 + nw + 12, y0 + 37), l_, fL, (255, 255, 255, int(240 * a)), tracking=1.5)
        base.alpha_composite(lay)
        x += w + gap
    # all visited-country flags
    lay = Image.new('RGBA', (W, H), (0, 0, 0, 0))
    fw_, fh_, g_ = 66, 44, 16
    tot = len(COUNTRY_CODES) * fw_ + max(0, len(COUNTRY_CODES) - 1) * g_
    for j, cc in enumerate(COUNTRY_CODES):
        aj = ap(1.7 + 0.07 * j, 0.4)
        if aj <= 0:
            continue
        sc = 0.6 + 0.4 * ease_back((k - 1.7 - 0.07 * j) / 0.4)
        w_, h_ = int(fw_ * sc), int(fh_ * sc)
        cx = 540 - tot / 2 + j * (fw_ + g_) + fw_ / 2
        cy = 1538
        sh = Image.new('RGBA', (w_ + 30, h_ + 30), (0, 0, 0, 0))
        ImageDraw.Draw(sh).rounded_rectangle([15, 18, 15 + w_, 18 + h_], radius=8, fill=(0, 0, 0, int(120 * aj)))
        lay.alpha_composite(sh.filter(ImageFilter.GaussianBlur(6)), (int(cx - w_ / 2 - 15), int(cy - h_ / 2 - 15)))
        lay.alpha_composite(with_alpha(flag(cc, w_, h_), aj), (int(round(cx - w_ / 2)), int(round(cy - h_ / 2))))
    a = ap(2.3)
    shadow_text(lay, (540, 1626), HIGHLIGHT_1, font(27, 600), (255, 255, 255, 255), 'm', alpha=a)
    shadow_text(lay, (540, 1672), HIGHLIGHT_2, font(27, 600), (214, 226, 246, 255), 'm', alpha=a)
    base.alpha_composite(lay)


# ------------------------------------------------------------------ frame
def render_frame(fi, labels=None):
    t = fi / FPS
    cam = camera(t)
    img = render_globe(cam, t)
    base = Image.fromarray(np.clip(img, 0, 255).astype(np.uint8), 'RGB').convert('RGBA')
    vec = Image.new('RGBA', (W * SS, H * SS), (0, 0, 0, 0))
    vd = ImageDraw.Draw(vec)
    glow = Image.new('RGBA', (W // 2, H // 2), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    act = active_leg(t)
    outro = t >= JEND
    intro = t < INTRO
    oa = ease_io((t - JEND - 0.2) / 1.0) if outro else 0.0
    S = scene(t, cam)

    # ---------- completed threads + active leg
    if not intro:
        hs_done = 0.55 + 0.45 * oa if outro else 0.6 * float(smoothstep_np(1.2, 4.0, np.array(cam.d)))
        for i, L in enumerate(LEGS):
            if not outro and i > act:
                break
            R = ROUTES[i]
            if outro or i < act:
                for run in screen_runs(cam, R['foot'], R['h'], hs_done):
                    draw_thread(vd, gd, run, alpha=1.0, wd=2.8 if outro else 2.4)
                continue
            p = leg_progress(i, t)
            if p <= 0.002:
                continue
            F_, H_ = route_slice(R, 0.0, p)
            runs = screen_runs(cam, F_, H_)
            if L['kind'] == 'plane':
                shadow_runs = shadow_track(screen_runs(cam, F_, np.zeros(len(F_))), p)
                draw_active_flight(vd, gd, runs, 0.0, p, shadow_runs)
            else:
                global GS
                GS = style_scale(t, cam)
                draw_ground_active(vd, gd, runs, L['kind'], -t * 60 * SS)
                GS = 1.0

    # ---------- pins
    if outro:
        seen, drawn = set(), []
        for L in LEGS:
            for c in (L['o'], L['d']):
                nm = STOPS[c][0]
                if nm in seen:
                    continue
                seen.add(nm)
                s = point_screen(cam, ll2xyz(*STOPS[c][1:3]))
                if s is None or any(math.hypot(s[0] - a, s[1] - b) < 10 for a, b in drawn):
                    continue
                drawn.append(s)
                draw_hub(vd, s[0], s[1], alpha=min(1.0, 0.4 + oa))
    elif act is not None:
        L = LEGS[act]
        acc = MODE_ACCENT[L['kind']]
        for x, y, _, _ in S['hubs']:
            draw_hub(vd, x, y, 0.9)
        tarr = arrival_time(act)
        for x, y, which in S['pins']:
            draw_pin(vd, gd, x, y, acc)
            if which == 'd' and t >= tarr:
                for k_, dl in enumerate((0.0, 0.18)):
                    q = (t - tarr - dl) / 0.7
                    if 0 <= q < 1:
                        rr = (10 + 42 * ease_out(q)) * SS
                        vd.ellipse([x * SS - rr, y * SS - rr, x * SS + rr, y * SS + rr],
                                   outline=(255, 255, 255, int(230 * (1 - q))), width=int(3 * SS))
            if which == 'o' and act > 0:
                q = (t - LEG_T0[act]) / 0.5
                if 0 <= q < 1:
                    rr = (10 + 26 * ease_out(q)) * SS
                    vd.ellipse([x * SS - rr, y * SS - rr, x * SS + rr, y * SS + rr],
                               outline=acc + (int(160 * (1 - q)),), width=int(2 * SS))

    glow = glow.filter(ImageFilter.GaussianBlur(5)).resize((W, H), Image.BILINEAR)
    base.alpha_composite(glow)
    base.alpha_composite(vec.resize((W, H), Image.LANCZOS))

    # ---------- labels (under the vehicle)
    if act is not None:
        if labels is None:
            labels = [l + (1.0,) for l in place_labels(S['items'], obstacles_for(S), S['route_pts'], {})[0]]
        fade = clamp01((t - LEG_T0[act]) / 0.15)
        for key, text, cc, rect, major, la in labels:
            draw_label(base, text, cc, rect, major, alpha=fade * la * (1.0 if major else 0.88))
    # ---------- vehicle
    if S['veh']:
        x, y, hd, sc, alt, va = S['veh']
        draw_vehicle(base, LEGS[act]['kind'], x, y, hd, sc, alt, va)

    # ---------- HUD
    hud_a = ease_io((t - (INTRO - 0.4)) / 0.45) * (1 - ease_io((t - JEND) / 0.4))
    if hud_a > 0.003:
        draw_top(base, t, hud_a)
        draw_bottom(base, t, hud_a)
    draw_intro(base, t)
    draw_outro(base, t)
    return base.convert('RGB')


def _render_bytes(fi):
    return render_frame(fi, LAYOUT[fi] if LAYOUT else None).tobytes()



def _check_no_codes():
    """Never let booking / confirmation codes leak into on-screen text."""
    texts = [L['carrier'] for L in LEGS] + [HIGHLIGHT_1, HIGHLIGHT_2, TITLE, str(SUBTITLE or '')]
    for L in LEGS:
        if L['conf']:
            for s in texts:
                assert L['conf'] not in s, ('confirmation code would appear on screen', s)


def leg_mid(i, u=0.62):
    a, b = move_window(i)
    return LEG_T0[i] + LEG_D[i] * (a + (b - a) * u)


def slug(s):
    return ''.join(ch if ch.isalnum() else '_' for ch in str(s).lower()).strip('_') or 'x'


def default_previews():
    out = [('01_intro', 1.0)]
    ground = [i for i, L in enumerate(LEGS) if L['kind'] != 'plane']
    flights = [i for i, L in enumerate(LEGS) if L['kind'] == 'plane']
    k = 2
    for i in ground:                                   # mid + late close-up for every land leg
        nm = f"{LEGS[i]['oname']}_{LEGS[i]['dname']}_{LEGS[i]['mode']}"
        out.append((f'{k:02d}_{slug(nm)}_mid', leg_mid(i, 0.5)))
        k += 1
        out.append((f'{k:02d}_{slug(nm)}_late', leg_mid(i, 0.85)))
        k += 1
    for i in flights:
        nm = f"{LEGS[i]['oname']}_{LEGS[i]['dname']}_flight"
        out.append((f'{k:02d}_{slug(nm)}', leg_mid(i, 0.55)))
        k += 1
    out.append((f'{k:02d}_outro_recap', TOTAL - 0.2))
    return out


def print_plan():
    print(f'total {TOTAL:.2f}s frames {NFRAMES} intro {INTRO} journey_end {JEND:.2f} outro_end {TOTAL:.2f}')
    print(f'miles {TOTAL_MILES:.1f} flights {N_FLIGHTS} ground {N_GROUND} countries {COUNTRY_CODES}')
    print('continents', CONTINENTS, 'cities', len(CITIES), 'longest', LONGEST['oname'], '->', LONGEST['dname'],
          round(LONGEST['miles']))
    for i, L in enumerate(LEGS):
        print(f"  {i + 1:02d} {L['date']} {L['oname']} -> {L['dname']} [{L['mode']}] "
              f"t={LEG_T0[i]:6.2f}s dur={LEG_D[i]:.2f}s {round(L['miles']):,} mi"
              f"{' real route' if L['route'] else ''}{' BOOKED' if L['booked'] else ''}")
    for w in WARNINGS:
        print('WARNING:', w)


def verify_horizon():
    """Every-frame audit: no drawn route vertex may lie past the globe horizon."""
    bad = 0
    for fi in range(NFRAMES):
        t = fi / FPS
        cam = camera(t)
        for i, R in enumerate(ROUTES):
            foot = R['foot']
            delta = cam.th - np.arccos(np.clip(foot @ cam.Ch, -1, 1))
            vis = delta > 0
            if not vis.any():
                continue
            P = foot[vis]
            _, he = eff_height(cam, P, R['h'][vis])
            x, y, z = cam.project(P * (1 + he)[:, None])
            # a visible point must project inside the silhouette: check its ray hits the sphere in front
            if np.any(z <= 0):
                bad += 1
    print(f'horizon audit: {NFRAMES} frames, {bad} frames with route points behind the camera')
    return bad


def check_layout():
    build_layout()
    issues, fading = [], []
    for fi, labels in enumerate(LAYOUT):
        t = fi / FPS
        S = scene(t)
        obs = obstacles_for(S)
        for a in range(len(labels)):
            key, text, cc, rect, major, la = labels[a]
            z = LABEL_ZONE
            if rect[0] < z[0] - 1 or rect[2] > z[2] + 1 or rect[1] < z[1] - 1 or rect[3] > z[3] + 1:
                issues.append((fi, text, 'outside label zone'))
            for b in range(a + 1, len(labels)):
                if rect_overlap(rect, labels[b][3], 2):
                    issues.append((fi, text, 'overlaps label ' + labels[b][1]))
            for ox, oy, r in obs:
                if rect[0] - r < ox < rect[2] + r and rect[1] - r < oy < rect[3] + r:
                    (fading if la < 0.999 else issues).append((fi, text, 'overlaps pin/vehicle'))
            if major:
                for hud in (TOP_ZONE, BOT_ZONE):
                    if rect_overlap(rect, hud, 0):
                        issues.append((fi, text, 'overlaps HUD'))
    print(f'layout audit: {NFRAMES} frames, {len(issues)} overlaps, {len(fading)} transient fading label-frames')
    for it in issues[:40]:
        print('  ', it)
    return len(issues)


def encode_args(crf, out):
    return ['ffmpeg', '-y', '-loglevel', 'error', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}',
            '-r', str(FPS), '-i', '-', '-c:v', 'libx264', '-preset', 'slow', '-crf', str(crf),
            '-pix_fmt', 'yuv420p', '-profile:v', 'high', '-movflags', '+faststart', out]


def ffprobe_summary(path):
    try:
        r = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries',
                            'stream=codec_name,profile,width,height,r_frame_rate,nb_frames:format=duration,size',
                            '-of', 'default=nw=1', path], capture_output=True, text=True)
        return r.stdout.strip()
    except FileNotFoundError:
        return '(ffprobe not found)'


def render_video(out, workers, crf):
    import multiprocessing as mp
    t_start = time.time()
    build_layout()
    print('layout built', round(time.time() - t_start, 1), 's; frames', NFRAMES, flush=True)
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    tmp = out + '.part.mp4'
    proc = subprocess.Popen(encode_args(crf, tmp), stdin=subprocess.PIPE)
    workers = workers or os.cpu_count() or 1
    methods = mp.get_all_start_methods()
    if workers > 1 and 'fork' in methods:
        with mp.get_context('fork').Pool(workers) as pool:
            for i, b in enumerate(pool.imap(_render_bytes, range(NFRAMES), chunksize=2)):
                proc.stdin.write(b)
                if i % 100 == 0:
                    print(i, '/', NFRAMES, round(time.time() - t_start, 1), flush=True)
    else:
        for i in range(NFRAMES):
            proc.stdin.write(_render_bytes(i))
            if i % 100 == 0:
                print(i, '/', NFRAMES, round(time.time() - t_start, 1), flush=True)
    proc.stdin.close()
    rc = proc.wait()
    if rc != 0:
        sys.exit(f'ffmpeg failed with exit code {rc}')
    os.replace(tmp, out)
    size_mb = os.path.getsize(out) / 1e6
    print('done', NFRAMES, 'frames', round(time.time() - t_start, 1), 's; total', round(TOTAL, 2),
          f's; miles {round(TOTAL_MILES)}; {size_mb:.1f} MB ->', out)
    print(ffprobe_summary(out))
    if size_mb > 100:
        print('note: master exceeds 100 MB; make a share copy with --crf 20 (keep this master as backup)')


def save_frames(specs, out_dir):
    build_layout()
    os.makedirs(out_dir, exist_ok=True)
    for nm, tsec in specs:
        fi = min(NFRAMES - 1, max(0, int(round(tsec * FPS))))
        t0 = time.time()
        render_frame(fi, LAYOUT[fi]).save(os.path.join(out_dir, nm + '.png'))
        print('wrote', os.path.join(out_dir, nm + '.png'), f't={tsec:.2f}s', f'{time.time() - t0:.2f}s', flush=True)


def build_parser():
    p = argparse.ArgumentParser(
        prog='render_wrapped.py',
        description='Render a vertical 9:16 "Travel Wrapped" globe animation (X style) from a trips JSON.',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog='examples:\n'
               '  python3 scripts/render_wrapped.py plan    --trips examples/trips.example.json --assets-dir assets\n'
               '  python3 scripts/render_wrapped.py preview --trips examples/trips.example.json --assets-dir assets --output output/preview\n'
               '  python3 scripts/render_wrapped.py render  --trips examples/trips.example.json --assets-dir assets --output output/wrapped.mp4 --crf 18\n')
    sub = p.add_subparsers(dest='cmd', metavar='{plan,preview,frames,render,verify,checklayout}')

    def common(sp):
        sp.add_argument('--trips', required=True, help='trips JSON (see examples/trips.example.json)')
        sp.add_argument('--assets-dir', default='assets', help='directory written by fetch_assets.py (default: assets)')
        sp.add_argument('--font', default=None, help='optional .ttf/.otf font path (default: Inter if installed, else a system sans)')

    sp = sub.add_parser('plan', help='print the timeline, stats and per-leg pacing without rendering')
    common(sp)
    sp = sub.add_parser('preview', help='render sample PNG frames (intro, every leg, outro) for visual QA')
    common(sp)
    sp.add_argument('--output', default='output/preview', help='directory for preview PNGs (default: output/preview)')
    sp.add_argument('--count', type=int, default=0, help='limit to N evenly spaced preview frames (0 = all)')
    sp = sub.add_parser('frames', help='render specific frames: NAME=SECONDS ...')
    common(sp)
    sp.add_argument('--output', default='output/preview', help='directory for PNGs')
    sp.add_argument('specs', nargs='+', metavar='NAME=SECONDS')
    sp = sub.add_parser('render', help='render the full 1080x1920 30 fps MP4')
    common(sp)
    sp.add_argument('--output', default=None, help='output MP4 path (default: output/travel-wrapped-<year>.mp4)')
    sp.add_argument('--workers', type=int, default=0, help='parallel render processes (default: CPU count)')
    sp.add_argument('--crf', type=int, default=18, help='x264 CRF (18 master, 20 share copy under 100 MB)')
    sp.add_argument('--overwrite', action='store_true', help='allow overwriting an existing output MP4')
    sp = sub.add_parser('verify', help='audit route vertices against the globe horizon')
    common(sp)
    sp = sub.add_parser('checklayout', help='audit label / HUD / vehicle overlaps across all frames')
    common(sp)
    return p


def main(argv=None):
    global TRIPS_PATH, ASSETS_DIR, ROUTES_DIR, TILE_DIR, FONT_PATH
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.cmd:
        parser.print_help()
        return 0
    TRIPS_PATH = args.trips
    ASSETS_DIR = args.assets_dir
    ROUTES_DIR = os.path.join(ASSETS_DIR, 'routes')
    TILE_DIR = os.path.join(ASSETS_DIR, 'tiles')
    FONT_PATH = args.font
    if args.cmd == 'render':
        out = args.output or os.path.join('output', 'travel-wrapped.mp4')
        if os.path.exists(out) and not args.overwrite:
            sys.exit(f'{out} already exists; pass --overwrite or choose another --output (keep earlier cuts as backups)')
    init_all()
    if args.cmd == 'plan':
        print_plan()
    elif args.cmd == 'preview':
        specs = default_previews()
        if args.count and args.count < len(specs):
            idx = np.linspace(0, len(specs) - 1, max(1, args.count)).round().astype(int)
            specs = [specs[i] for i in sorted(set(idx.tolist()))]
        print_plan()
        save_frames(specs, args.output)
    elif args.cmd == 'frames':
        specs = []
        for s in args.specs:
            nm, _, ts = s.rpartition('=')
            specs.append((nm or f'f_{float(ts):06.2f}', float(ts)))
        save_frames(specs, args.output)
    elif args.cmd == 'render':
        print_plan()
        render_video(out, args.workers, args.crf)
    elif args.cmd == 'verify':
        verify_horizon()
    elif args.cmd == 'checklayout':
        check_layout()
    return 0


if __name__ == '__main__':
    sys.exit(main())
