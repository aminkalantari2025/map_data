"""Service, walkability, transit and corridor analyses for District 15.

Input : out/clean/tehran15_pois.csv, tehran15_streets.geojson,
        tehran15_neighborhoods.geojson, tehran15_heat_grid.geojson,
        tehran15_buildings.csv, data/boundary_15.geojson
Output: out/clean/tehran15_hood_indicators.csv/.geojson
        out/clean/tehran15_service_gap.csv
        out/clean/tehran15_walkability.csv
        out/clean/tehran15_transit_access.csv
        out/clean/tehran15_data_completion.csv
        out/clean/tehran15_missing_contact.csv
        out/clean/tehran15_isochrone_grid.geojson
        out/clean/tehran15_isochrone_changes.csv
        out/clean/tehran15_commercial_corridors.csv/.geojson
        out/clean/tehran15_service_hours.csv
        out/clean/tehran15_neighborhood_population.csv (template)
        out/clean/tehran15_analysis_report.html

Service gap and isochrone times come from a barrier-aware street-network graph,
not from a circle. Other distances are straight-line (haversine).
"""
import csv
import heapq
import json
import math
import os
import re
from collections import Counter, defaultdict

OUT = "out/clean"
LAT0, LON0 = 35.63, 51.47
M_PER_DEG_LAT = 110540.0
M_PER_DEG_LON = 111320.0 * math.cos(math.radians(LAT0))
WALK_SPEED = 80.0  # metres per minute, about 4.8 km/h
SERVICE_GROUPS = {"مرز و تقسیمات", "ساختمان و عارضه"}
SHOP_GROUPS = {"خرید و تجارت", "خوراک و نوشیدنی", "خدمات شهری و مالی"}
BUS_CATS = {"ایستگاه اتوبوس", "اتوبوس", "پایانه اتوبوس"}
METRO_CATS = {"مترو", "ورودی مترو"}
MAIN_ROADS = {"trunk", "primary", "secondary", "tertiary", "pedestrian", "living_street"}
WALK_TYPES = {"footway", "pedestrian", "path", "steps", "living_street"}


def hav(lat1, lon1, lat2, lon2):
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(a))


def in_ring(x, y, ring):
    ins = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            ins = not ins
        j = i
    return ins


def in_poly(x, y, rings):
    return in_ring(x, y, rings[0]) and not any(in_ring(x, y, h) for h in rings[1:])


def load_json(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def to_xy(lat, lon):
    return (lon - LON0) * M_PER_DEG_LON, (lat - LAT0) * M_PER_DEG_LAT


def seg_dist(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    if dx == dy == 0:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def line_len(coords):
    return sum(hav(coords[i][1], coords[i][0], coords[i + 1][1], coords[i + 1][0])
               for i in range(len(coords) - 1))


def parts(geom):
    if geom["type"] == "LineString":
        return [geom["coordinates"]]
    return geom["coordinates"]


def norm_name(s):
    """Key for matching neighborhood names across files and spacing variants."""
    s = (s or "").replace("ي", "ی").replace("ك", "ک")
    s = s.replace("\u200c", "").replace("\u200f", "")
    return "".join(ch for ch in s if not ch.isspace() and ch not in "-_–—").strip()


# census names that differ from the OSM neighbourhood names
POP_ALIASES = {norm_name("ابوذر"): norm_name("بلوار ابوذر - آهنگ"),
               norm_name("بروجردی"): norm_name("بروجردی - دهقان"),
               norm_name("مینابی"): norm_name("مینایی"),
               norm_name("رضویه"): norm_name("شهرک رضویه")}


DAY_ORDER = ["sa", "su", "mo", "tu", "we", "th", "fr"]  # Iranian week, Saturday first
DAY_INDEX = {d: i for i, d in enumerate(DAY_ORDER)}
TIME_RE = re.compile(r"(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})")


def _day_mask(text):
    mask = set()
    for part in text.split(","):
        part = part.strip().lower()
        if not part:
            continue
        if "-" in part:
            a, b = [p.strip() for p in part.split("-", 1)]
            if a in DAY_INDEX and b in DAY_INDEX:
                i, j = DAY_INDEX[a], DAY_INDEX[b]
                k = i
                while True:
                    mask.add(k)
                    if k == j:
                        break
                    k = (k + 1) % 7
        elif part in DAY_INDEX:
            mask.add(DAY_INDEX[part])
    return mask


def parse_hours(text):
    """OSM opening_hours -> {weekday: [(start_min, end_min)]}, or None if unknown."""
    if not (text or "").strip():
        return None
    raw = text.strip().lower()
    if raw.replace(" ", "").startswith("24/7"):
        return {i: [(0, 1440)] for i in range(7)}
    # "09:00-13:30 / 17:00-21:00": the slash also separates time ranges
    s = re.sub(r"\s*/\s*(?=\d{1,2}:\d{2})", ",", raw)
    table = {i: [] for i in range(7)}
    seen = False
    for rule in [x.strip() for x in s.split(";") if x.strip()]:
        if "off" in rule or "closed" in rule:
            seen = True
            continue
        times = TIME_RE.findall(rule)
        if not times:
            continue  # day-only or free text inside a valid list: ignore
        day_text = TIME_RE.sub("", rule).strip().strip(",").strip()
        mask = _day_mask(day_text) if day_text else set(range(7))
        if not mask:
            return None
        for sh, sm, eh, em in times:
            st = int(sh) * 60 + int(sm)
            en = int(eh) * 60 + int(em)
            if en == 0:
                en = 1440
            for d in mask:
                table[d].append((st, en))
        seen = True
    return table if seen else None


def is_open(table, day, minute):
    for st, en in table.get(day, []):
        if en <= 1440 and st <= minute < en:
            return True
        if en > 1440 and (minute >= st or minute < en - 1440):
            return True
    for st, en in table.get((day - 1) % 7, []):
        if en > 1440 and minute < en - 1440:
            return True
    return False


def norm_minmax(vals):
    lo, hi = min(vals), max(vals)
    if hi == lo:
        return [0.5] * len(vals)
    return [(v - lo) / (hi - lo) for v in vals]


# ---------- load ----------
pois = list(csv.DictReader(open(f"{OUT}/tehran15_pois.csv", encoding="utf-8-sig")))
for r in pois:
    r["lat"] = float(r["lat"])
    r["lon"] = float(r["lon"])

# Google Maps enrichment (18_places15.py): only empty fields are filled
enrich = {}
if os.path.exists(f"{OUT}/tehran15_places_enrichment.csv"):
    for r in csv.DictReader(open(f"{OUT}/tehran15_places_enrichment.csv", encoding="utf-8-sig")):
        enrich[r["osm_id"]] = r
filled = Counter()
for p in pois:
    e = enrich.get(p["osm_id"])
    if not e:
        continue
    if not (p.get("phone") or "").strip() and (e.get("phone_google") or "").strip():
        p["phone"] = e["phone_google"]
        if not (p.get("phone_all") or "").strip():
            p["phone_all"] = e["phone_google"]
        filled["phone"] += 1
    if not (p.get("opening_hours") or "").strip() and (e.get("hours_google") or "").strip():
        p["opening_hours"] = e["hours_google"]
        filled["hours"] += 1
    if not (p.get("website") or "").strip() and (e.get("website_google") or "").strip():
        p["website"] = e["website_google"]
        filled["website"] += 1
print("google enrichment applied:", dict(filled), "matched records:", len(enrich))
services = [r for r in pois if r["group"] not in SERVICE_GROUPS]
shops = [r for r in pois if r["group"] in SHOP_GROUPS]
# stops come from 20_transit15.py when present; POI rows are the fallback
transit_stops = []
if os.path.exists("data/15_transit_stops.jsonl"):
    for line in open("data/15_transit_stops.jsonl", encoding="utf-8"):
        s = json.loads(line)
        s["lat"], s["lon"] = s["__lat"], s["__lon"]
        transit_stops.append(s)
if transit_stops:
    buses = [s for s in transit_stops if s["mode"] == "bus"]
    metros = [s for s in transit_stops if s["mode"] == "metro"]
else:
    buses = [r for r in pois if r["category"] in BUS_CATS]
    metros = [r for r in pois if r["category"] in METRO_CATS]
transit_lines = []
if os.path.exists("data/15_transit_lines.jsonl"):
    transit_lines = [json.loads(line) for line in
                     open("data/15_transit_lines.jsonl", encoding="utf-8")]
crossings = [r for r in pois if r["category"] == "گذرگاه عابر"]

hoods = load_json(f"{OUT}/tehran15_neighborhoods.geojson")
hood_rows = []
for f in hoods["features"]:
    g = f["geometry"]
    if g["type"] == "Polygon":
        rings = g["coordinates"]
    else:  # keep the part with the most points
        rings = max(g["coordinates"], key=lambda poly: len(poly[0]))
    hood_rows.append({"name": f["properties"]["name"],
                      "place": f["properties"].get("place") or "",
                      "area": float(f["properties"].get("area_km2") or 0),
                      "records": int(f["properties"].get("records") or 0),
                      "rings": rings, "centroid": None})
    # centroid: mean of outer ring
    r0 = rings[0]
    hood_rows[-1]["centroid"] = (sum(p[1] for p in r0) / len(r0),
                                 sum(p[0] for p in r0) / len(r0))
hood_rows = [h for h in hood_rows if h["place"] != "quarter"]

streets = load_json(f"{OUT}/tehran15_streets.geojson")["features"]
grid = load_json(f"{OUT}/tehran15_heat_grid.geojson")["features"]
buildings = list(csv.DictReader(open(f"{OUT}/tehran15_buildings.csv", encoding="utf-8-sig")))


def hood_of(lat, lon):
    for h in hood_rows:
        if in_poly(lon, lat, h["rings"]):
            return h["name"]
    return None


# ---------- per-hood samples (about 160 m spacing) ----------
STEP_S = 0.0015
samples = {h["name"]: [] for h in hood_rows}
for h in hood_rows:
    ring = h["rings"][0]
    lons = [p[0] for p in ring]
    lats = [p[1] for p in ring]
    y = min(lats) + STEP_S / 2
    while y < max(lats):
        x = min(lons) + STEP_S / 2
        while x < max(lons):
            if in_poly(x, y, h["rings"]):
                samples[h["name"]].append((y, x))
            x += STEP_S
        y += STEP_S

# heat per hood from the saved grid cells
heat = {h["name"]: [0, 0] for h in hood_rows}
for c in grid:
    nm = c["properties"].get("hood") or ""
    if nm in heat:
        heat[nm][0] += c["properties"]["count"]
        heat[nm][1] += 1

# ---------- walkability ----------
walk_len = Counter()
road_len = Counter()
cross_cnt = Counter()
node_segs = defaultdict(set)
segs_xy = []
for f in streets:
    p = f["properties"]
    mid = None
    length = 0.0
    for coords in parts(f["geometry"]):
        for i in range(len(coords) - 1):
            a, b = coords[i], coords[i + 1]
            length += hav(a[1], a[0], b[1], b[0])
            for q in (a, b):
                node_segs[(round(q[0], 4), round(q[1], 4))].add(p.get("osm_id") or id(f))
        mid = coords[len(coords) // 2]
        segs_xy.append((coords, p))
    if mid is None:
        continue
    nm = hood_of(mid[1], mid[0])
    if not nm:
        continue
    road_len[nm] += length
    if p.get("highway") in WALK_TYPES:
        walk_len[nm] += length
for c in crossings:
    nm = hood_of(c["lat"], c["lon"])
    if nm:
        cross_cnt[nm] += 1
inter_cnt = Counter()
for (lat, lon), segset in node_segs.items():
    if len(segset) >= 2:
        nm = hood_of(lat, lon)
        if nm:
            inter_cnt[nm] += 1

# ---------- transit ----------
transit = {}
for h in hood_rows:
    pts = samples[h["name"]]
    n = len(pts) or 1

    def cov(stops, rad):
        if not stops:
            return 0.0
        return sum(1 for lat, lon in pts
                   if min(hav(lat, lon, s["lat"], s["lon"]) for s in stops) <= rad) / n

    clat, clon = h["centroid"]
    nb = sum(1 for s in buses if hood_of(s["lat"], s["lon"]) == h["name"])
    nm = sum(1 for s in metros if hood_of(s["lat"], s["lon"]) == h["name"])
    nearest_metro = min((hav(clat, clon, s["lat"], s["lon"]) for s in metros), default=None)
    transit[h["name"]] = {
        "bus_stops": nb, "metro_stops": nm,
        "nearest_metro_m": round(nearest_metro) if nearest_metro is not None else "",
        "nearest_bus_m": "", "bus_lines": 0, "metro_lines": 0,
        "bus_cov400": round(cov(buses, 400), 3),
        "metro_cov400": 0.0, "metro_cov800": 0.0,
        "access_400": round(cov(buses + metros, 400), 3), "access_800": 0.0,
    }

# ---------- barriers (highways and surface railways) ----------
BARRIER_HW = {"motorway", "trunk", "motorway_link", "trunk_link"}
BARRIER_RAIL = {"rail", "light_rail", "tram", "narrow_gauge", "subway"}
raw_roads = {}
for line in open("data/15_roads.jsonl", encoding="utf-8"):
    d = json.loads(line)
    raw_roads[d.get("__osm")] = d


def span_grade(d):
    """True for bridge, tunnel or any non-zero layer: not a ground barrier."""
    return (d.get("bridge") == "yes" or d.get("tunnel") in ("yes", "building_passage")
            or (d.get("layer") or "0") not in ("0",))


# ---------- street quality from tags: sidewalk, lit, crossing, surface ----------
# Shares are by road length. Each share is computed only over roads that carry
# the tag, so a low tag coverage does not look like a low sidewalk share.
SW_YES = {"yes", "both", "left", "right", "separate"}
SW_NO = {"no", "none"}
DIRT_SURFACE = {"dirt", "unpaved", "ground", "earth", "gravel", "fine_gravel",
                "compacted", "grass_paver", "pebblestone", "sand", "mud", "woodchips"}
sp = defaultdict(lambda: defaultdict(float))
for f in streets:
    p = f["properties"]
    raw = raw_roads.get(p.get("osm_id")) or {}
    length = 0.0
    mid = None
    for coords in parts(f["geometry"]):
        for i in range(len(coords) - 1):
            length += hav(coords[i][1], coords[i][0], coords[i + 1][1], coords[i + 1][0])
        mid = coords[len(coords) // 2]
    if mid is None:
        continue
    nm = hood_of(mid[1], mid[0])
    if not nm:
        continue
    a = sp[nm]
    a["len"] += length
    sw = (raw.get("sidewalk") or "").strip().lower()
    if sw in SW_YES:
        a["sw_yes"] += length
        a["sw_tag"] += length
        a["sw_" + sw] += length
    elif sw in SW_NO:
        a["sw_no"] += length
        a["sw_tag"] += length
    lit = (raw.get("lit") or "").strip().lower()
    if lit in ("yes", "no"):
        a["lit_tag"] += length
        if lit == "yes":
            a["lit_yes"] += length
    sf = (raw.get("surface") or "").strip().lower()
    if sf:
        a["sf_tag"] += length
        if sf in DIRT_SURFACE:
            a["sf_dirt"] += length

# crossing nodes carry highway=crossing (+ crossing=marked/unmarked)
cross_nodes = Counter()
if os.path.exists("data/15_nodes.jsonl"):
    for line in open("data/15_nodes.jsonl", encoding="utf-8"):
        d = json.loads(line)
        if d.get("highway") == "crossing" and d.get("__lat") is not None:
            nm = hood_of(d["__lat"], d["__lon"])
            if nm:
                cross_nodes[nm] += 1

# ---------- greenspace from OSM: parks, green landcover and trees ----------
green_area = defaultdict(float)
green_n = Counter()
park_n = Counter()
tree_n = Counter()
if os.path.exists("data/15_green_areas.jsonl"):
    for line in open("data/15_green_areas.jsonl", encoding="utf-8"):
        d = json.loads(line)
        if d.get("__lat") is None or d.get("__area_m2") is None:
            continue
        nm = hood_of(d["__lat"], d["__lon"])
        if not nm:
            continue
        try:
            a = float(d["__area_m2"])
        except (TypeError, ValueError):
            continue
        green_area[nm] += a
        green_n[nm] += 1
        if d.get("leisure") in ("park", "garden", "recreation_ground"):
            park_n[nm] += 1
if os.path.exists("data/15_trees.jsonl"):
    for line in open("data/15_trees.jsonl", encoding="utf-8"):
        d = json.loads(line)
        if d.get("__lat") is None:
            continue
        nm = hood_of(d["__lat"], d["__lon"])
        if nm:
            tree_n[nm] += 1


barrier_segs = []
barrier_ways = {"highway": 0, "railway": 0}
for d in raw_roads.values():
    if d.get("highway") in BARRIER_HW and not span_grade(d):
        cs = d.get("__coords") or []
        for i in range(len(cs) - 1):
            barrier_segs.append(to_xy(cs[i][1], cs[i][0]) + to_xy(cs[i + 1][1], cs[i + 1][0]))
        barrier_ways["highway"] += 1
if os.path.exists("data/15_railways.jsonl"):
    for line in open("data/15_railways.jsonl", encoding="utf-8"):
        d = json.loads(line)
        if d.get("railway") in BARRIER_RAIL and not span_grade(d):
            cs = d.get("__coords") or []
            for i in range(len(cs) - 1):
                barrier_segs.append(to_xy(cs[i][1], cs[i][0]) + to_xy(cs[i + 1][1], cs[i + 1][0]))
            barrier_ways["railway"] += 1

BARRIER_CELL = 200.0
barrier_idx = defaultdict(list)
for i, (ax, ay, bx, by) in enumerate(barrier_segs):
    for gx in range(int(math.floor(min(ax, bx) / BARRIER_CELL)),
                    int(math.floor(max(ax, bx) / BARRIER_CELL)) + 1):
        for gy in range(int(math.floor(min(ay, by) / BARRIER_CELL)),
                        int(math.floor(max(ay, by) / BARRIER_CELL)) + 1):
            barrier_idx[(gx, gy)].append(i)


def seg_hits_barrier(a, b, margin=6.0):
    """A walked segment crosses a barrier away from its two end nodes."""
    ax, ay = a
    bx, by = b
    ln = math.hypot(bx - ax, by - ay)
    if not barrier_segs or ln <= margin * 2:
        return False
    seen = set()
    for gx in range(int(math.floor(min(ax, bx) / BARRIER_CELL)),
                    int(math.floor(max(ax, bx) / BARRIER_CELL)) + 1):
        for gy in range(int(math.floor(min(ay, by) / BARRIER_CELL)),
                        int(math.floor(max(ay, by) / BARRIER_CELL)) + 1):
            for i in barrier_idx.get((gx, gy), ()):
                if i in seen:
                    continue
                seen.add(i)
                cx, cy, dx, dy = barrier_segs[i]
                den = (bx - ax) * (dy - cy) - (by - ay) * (dx - cx)
                if abs(den) < 1e-12:
                    continue
                t = ((cx - ax) * (dy - cy) - (cy - ay) * (dx - cx)) / den
                u = ((cx - ax) * (by - ay) - (cy - ay) * (bx - ax)) / den
                if 0 <= t <= 1 and 0 <= u <= 1:
                    if margin < t * ln < ln - margin:
                        return True
    return False


# ---------- isochrone on the street network ----------
nodes = {}
adj = defaultdict(list)
barrier_cut = 0
for f in streets:
    p = f["properties"]
    hw = p.get("highway")
    if hw in {"motorway", "construction"}:
        continue
    raw = raw_roads.get(p.get("osm_id")) or {}
    bridge = span_grade(raw)
    for coords in parts(f["geometry"]):
        prev = None
        for lon, lat in coords:
            key = (round(lat, 6), round(lon, 6))
            if key not in nodes:
                nodes[key] = (lat, lon)
            if prev is not None and prev != key:
                if not bridge and seg_hits_barrier(
                        to_xy(nodes[prev][1], nodes[prev][0]), to_xy(lon, lat)):
                    barrier_cut += 1
                else:
                    d = hav(prev[0], prev[1], key[0], key[1])
                    t = d / WALK_SPEED
                    adj[prev].append((key, t))
                    adj[key].append((prev, t))
            prev = key

ESSENTIAL_GROUPS = {"سلامت و درمان", "آموزش", "خرید و تجارت", "خوراک و نوشیدنی",
                    "خدمات شهری و مالی", "اداری و عمومی"}
essential = [s for s in services if s["group"] in ESSENTIAL_GROUPS] or services
res_b = [(float(s["lat"]), float(s["lon"])) for s in essential]
origin_src = "خدمات ضروری (درمان، آموزش، خرید، غذا، اداری)"


snap_reject = 0
_snap_cache = {}


def snap(lat, lon, pool=None):
    """Nearest walk node, never across a barrier unless no node is on this side."""
    global snap_reject
    if not nodes:
        return None
    ck = (round(lat, 6), round(lon, 6)) if pool is not None else None
    if ck is not None and ck in _snap_cache:
        return _snap_cache[ck]
    keys = pool if pool is not None else nodes
    xy = to_xy(lat, lon)
    best, bk = 1e18, None
    for k in keys:
        a = nodes[k]
        q = to_xy(a[0], a[1])
        d = (q[0] - xy[0]) ** 2 + (q[1] - xy[1]) ** 2
        if d < best:
            best, bk = d, k
    if bk is None:
        return None
    if not seg_hits_barrier(xy, to_xy(nodes[bk][0], nodes[bk][1])):
        if ck is not None:
            _snap_cache[ck] = bk
        return bk
    snap_reject += 1
    best2, bk2 = 1e18, bk
    for k in keys:
        a = nodes[k]
        q = to_xy(a[0], a[1])
        d = (q[0] - xy[0]) ** 2 + (q[1] - xy[1]) ** 2
        if d >= best2:
            continue
        if seg_hits_barrier(xy, q):
            continue
        best2, bk2 = d, k
    if ck is not None:
        _snap_cache[ck] = bk2
    return bk2


time = {}
heap = []
for lat, lon in res_b:
    k = snap(lat, lon)
    if k and (k not in time or time[k] > 0):
        time[k] = 0.0
        heap.append((0.0, k))
heapq.heapify(heap)
while heap:
    t, k = heapq.heappop(heap)
    if t > time.get(k, 1e18):
        continue
    for nk, w in adj[k]:
        nt = t + w
        if nt < time.get(nk, 1e18):
            time[nk] = nt
            heapq.heappush(heap, (nt, nk))


# ---------- service gap (400 m / 800 m) on the walking network ----------
# snap to the largest connected component: small map fragments are not a street network
_routable, _seen = set(), set()
for _start in adj:
    if _start in _seen:
        continue
    _stack, _comp = [_start], []
    _seen.add(_start)
    while _stack:
        _k = _stack.pop()
        _comp.append(_k)
        for _nk, _w in adj[_k]:
            if _nk not in _seen:
                _seen.add(_nk)
                _stack.append(_nk)
    if len(_comp) > len(_routable):
        _routable = set(_comp)
print("routable nodes:", len(_routable), "of", len(nodes))


def network_dist(origins):
    """Walking distance in metres from the nearest origin, per network node."""
    dist = {}
    queue = []
    for lat, lon in origins:
        k = snap(lat, lon, _routable)
        if k and k not in dist:
            dist[k] = 0.0
            queue.append((0.0, k))
    heapq.heapify(queue)
    while queue:
        t, k = heapq.heappop(queue)
        if t > dist.get(k, 1e18):
            continue
        for nk, w in adj[k]:
            nt = t + w
            if nt < dist.get(nk, 1e18):
                dist[nk] = nt
                heapq.heappush(queue, (nt, nk))
    return dist


svc_dist = network_dist([(s["lat"], s["lon"]) for s in services])
gap = {}
for h in hood_rows:
    pts = samples[h["name"]]
    near = []
    for lat, lon in pts:
        k = snap(lat, lon, _routable)
        if k is None or k not in svc_dist:
            near.append(99999.0)
            continue
        near.append(svc_dist[k] * WALK_SPEED + hav(lat, lon, nodes[k][0], nodes[k][1]))
    n = len(pts) or 1
    cov400 = sum(1 for d in near if d <= 400) / n
    cov800 = sum(1 for d in near if d <= 800) / n
    avg = sum(near) / n if near else None
    gap[h["name"]] = {"samples": len(pts), "cov400": cov400, "cov800": cov800,
                      "nearest_avg_m": round(avg) if avg is not None else ""}

# ---------- public transport: walk access on the street network ----------
# Metro access is measured to entrances; a station counts only if the data has
# no entrance within 400 m of it.
ents = [s for s in metros if s.get("kind") == "entrance"]
metro_pts = [(s["lat"], s["lon"]) for s in ents]
for s in metros:
    if s.get("kind") == "entrance":
        continue
    if not any(hav(s["lat"], s["lon"], e["lat"], e["lon"]) <= 400 for e in ents):
        metro_pts.append((s["lat"], s["lon"]))
bus_pts = [(s["lat"], s["lon"]) for s in buses]
bus_dist = network_dist(bus_pts)
metro_dist = network_dist(metro_pts)
combined = {k: min(bus_dist.get(k, 1e18), metro_dist.get(k, 1e18))
            for k in set(bus_dist) | set(metro_dist)}


def near_dist(dmap, pts):
    out = []
    for lat, lon in pts:
        k = snap(lat, lon, _routable)
        if k is None or k not in dmap:
            out.append(99999.0)
        else:
            out.append(dmap[k] * WALK_SPEED + hav(lat, lon, nodes[k][0], nodes[k][1]))
    return out


hood_lines = {h["name"]: {"bus": set(), "metro": set()} for h in hood_rows}
for ln in transit_lines:
    key = ln.get("ref") or ln["__osm"]
    kind = "metro" if ln.get("route") in ("subway", "light_rail", "train") else "bus"
    for nm in ln.get("__hoods") or []:
        if nm in hood_lines:
            hood_lines[nm][kind].add(key)

for h in hood_rows:
    pts = samples[h["name"]]
    n = len(pts) or 1
    b = near_dist(bus_dist, pts)
    m = near_dist(metro_dist, pts)
    a = near_dist(combined, pts)
    transit[h["name"]].update({
        "bus_lines": len(hood_lines[h["name"]]["bus"]),
        "metro_lines": len(hood_lines[h["name"]]["metro"]),
        "nearest_bus_m": round(min(b)) if b else "",
        "nearest_metro_m": round(min(m)) if m else "",
        "bus_cov400": round(sum(1 for d in b if d <= 400) / n, 3),
        "metro_cov400": round(sum(1 for d in m if d <= 400) / n, 3),
        "metro_cov800": round(sum(1 for d in m if d <= 800) / n, 3),
        "access_400": round(sum(1 for d in a if d <= 400) / n, 3),
        "access_800": round(sum(1 for d in a if d <= 800) / n, 3),
    })

cell_rows = []
for c in grid:
    p = c["properties"]
    clat, clon = p["center_lat"], p["center_lon"]
    ring = c["geometry"]["coordinates"][0]
    lons = [q[0] for q in ring]
    lats = [q[1] for q in ring]
    center = to_xy(clat, clon)
    ts = [time[k] for k in nodes if lats[0] <= k[0] <= lats[1] and lons[0] <= k[1] <= lons[1]
          and k in time
          and not seg_hits_barrier(center, to_xy(nodes[k][0], nodes[k][1]))]
    if not ts:
        k = snap(clat, clon)
        ts = [time[k]] if k in time else []
    t = min(ts) if ts else None
    if t is None:
        band = ">15"
    elif t <= 5:
        band = "5"
    elif t <= 10:
        band = "10"
    elif t <= 15:
        band = "15"
    else:
        band = ">15"
    cell_rows.append({"cell_id": p["cell_id"], "hood": p.get("hood", ""),
                      "count": p["count"], "t_min": round(t, 1) if t is not None else "",
                      "band": band, "center_lat": clat, "center_lon": clon,
                      "geometry": c["geometry"]})
iso = {"type": "FeatureCollection",
       "features": [{"type": "Feature", "geometry": r.pop("geometry"), "properties": r}
                    for r in cell_rows]}

iso_cov = defaultdict(lambda: Counter())
for r in cell_rows:
    iso_cov[r["hood"]][r["band"]] += 1

# ---------- commercial corridors ----------
main = []
for coords, p in segs_xy:
    if p.get("highway") not in MAIN_ROADS:
        continue
    if line_len(coords) < 30:
        continue
    main.append((coords, p))
shop_xy = [to_xy(s["lat"], s["lon"]) for s in shops]
corr_feats = []
corr_agg = defaultdict(lambda: {"len": 0.0, "shops": 0, "segs": 0})
for coords, p in main:
    cxy = [to_xy(lat, lon) for lon, lat in coords]
    n = 0
    for sx, sy in shop_xy:
        if min(seg_dist(sx, sy, cxy[i][0], cxy[i][1], cxy[i + 1][0], cxy[i + 1][1])
               for i in range(len(cxy) - 1)) <= 60:
            n += 1
    if not n:
        continue
    ln = line_len(coords)
    per_km = n / (ln / 1000) if ln else 0
    prop = {"name": p.get("name") or "", "highway": p.get("highway"),
            "length_m": round(ln), "shops_near": n, "shops_per_km": round(per_km, 1),
            "corridor": bool(n >= 8 and per_km >= 5)}
    corr_feats.append({"type": "Feature",
                       "geometry": {"type": "LineString", "coordinates": coords},
                       "properties": prop})
    if p.get("name"):
        a = corr_agg[p["name"]]
        a["len"] += ln
        a["shops"] += n
        a["segs"] += 1

corr_rows = []
for nm, a in corr_agg.items():
    if a["len"] < 200 or a["shops"] < 15:
        continue
    corr_rows.append({"street": nm, "length_m": round(a["len"]),
                      "shops_near": a["shops"], "segments": a["segs"],
                      "shops_per_km": round(a["shops"] / (a["len"] / 1000), 1)})
corr_rows.sort(key=lambda r: -r["shops_per_km"])

# ---------- data completion ----------
comp = defaultdict(lambda: Counter())
for r in pois:
    g = r["group"] or "سایر"
    comp[g]["total"] += 1
    if (r.get("phone_all") or "").strip():
        comp[g]["phone"] += 1
    if (r.get("opening_hours") or "").strip():
        comp[g]["hours"] += 1
    if (r.get("website") or "").strip():
        comp[g]["web"] += 1
    if not (r.get("phone_all") or "").strip() and not (r.get("opening_hours") or "").strip():
        comp[g]["neither"] += 1
comp_rows = []
for g, c in sorted(comp.items(), key=lambda kv: -kv[1]["total"]):
    comp_rows.append({"group": g, "total": c["total"],
                      "phone_pct": round(100 * c["phone"] / c["total"], 1),
                      "hours_pct": round(100 * c["hours"] / c["total"], 1),
                      "website_pct": round(100 * c["web"] / c["total"], 1),
                      "no_phone_no_hours": c["neither"]})
tot = len(pois)
comp_all = {"group": "همه", "total": tot,
            "phone_pct": round(100 * sum(1 for r in pois if (r.get("phone_all") or "").strip()) / tot, 1),
            "hours_pct": round(100 * sum(1 for r in pois if (r.get("opening_hours") or "").strip()) / tot, 1),
            "website_pct": round(100 * sum(1 for r in pois if (r.get("website") or "").strip()) / tot, 1),
            "no_phone_no_hours": sum(1 for r in pois
                                     if not (r.get("phone_all") or "").strip()
                                     and not (r.get("opening_hours") or "").strip())}

# ---------- time-of-day and night access ----------
hours_rows = []
for h in hood_rows:
    nm = h["name"]
    recs = [r for r in pois if (r.get("neighborhood") or "") == nm]
    known = [r for r in recs if (r.get("opening_hours") or "").strip()]
    parsed = [(r, t) for r in known for t in [parse_hours(r["opening_hours"])] if t]
    evening = [r for r, t in parsed if any(is_open(t, d, 20 * 60) for d in range(7))]
    night = [r for r, t in parsed if any(is_open(t, d, 23 * 60) for d in range(7))]
    friday = [r for r, t in parsed if is_open(t, DAY_INDEX["fr"], 12 * 60)]
    all_day = [r for r, t in parsed if all(t[d] == [(0, 1440)] for d in range(7))]
    health = [(r, t) for r, t in parsed if r["group"] == "سلامت و درمان"]
    health_known = [r for r in known if r["group"] == "سلامت و درمان"]
    health_evening = [r for r, t in health if any(is_open(t, d, 20 * 60) for d in range(7))]
    health_night = [r for r, t in health if any(is_open(t, d, 23 * 60) for d in range(7))]

    def pct(a, b):
        return round(100 * a / b, 1) if b else ""

    hours_rows.append({
        "name": nm, "services": len(recs), "known_hours": len(known),
        "known_pct": pct(len(known), len(recs)), "parsed_hours": len(parsed),
        "open_evening": len(evening), "evening_pct": pct(len(evening), len(parsed)),
        "open_night": len(night), "night_pct": pct(len(night), len(parsed)),
        "open_friday": len(friday), "friday_pct": pct(len(friday), len(parsed)),
        "all_day": len(all_day),
        "health_known": len(health_known), "health_evening": len(health_evening),
        "health_night": len(health_night)})

hours_tot = {
    "known": sum(r["known_hours"] for r in hours_rows),
    "parsed": sum(r["parsed_hours"] for r in hours_rows),
    "evening": sum(r["open_evening"] for r in hours_rows),
    "night": sum(r["open_night"] for r in hours_rows),
    "all_day": sum(r["all_day"] for r in hours_rows),
    "health_known": sum(r["health_known"] for r in hours_rows),
    "health_evening": sum(r["health_evening"] for r in hours_rows),
    "health_night": sum(r["health_night"] for r in hours_rows),
}

# ---------- population template and per-capita ----------
pop_file = f"{OUT}/tehran15_neighborhood_population.csv"
if not os.path.exists(pop_file):
    with open(pop_file, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["name", "population", "year", "source"])
        for h in hood_rows:
            w.writerow([h["name"], "", "", ""])
pop_map = {}
if os.path.exists(pop_file):
    for r in csv.DictReader(open(pop_file, encoding="utf-8-sig")):
        try:
            v = int(float(r.get("population") or 0))
        except ValueError:
            v = 0
        key = norm_name(r["name"])
        key = POP_ALIASES.get(key, key)
        if v > 0:
            pop_map[key] = v
    known = {norm_name(h["name"]) for h in hood_rows}
    unknown = [r["name"] for r in csv.DictReader(open(pop_file, encoding="utf-8-sig"))
               if (r.get("population") or "").strip()
               and POP_ALIASES.get(norm_name(r["name"]), norm_name(r["name"])) not in known]
    if unknown:
        print("WARNING: population rows with no matching neighborhood:", ", ".join(unknown))

# spread each neighbourhood population evenly over its grid cells;
# cells are about 250 m and all inside the boundary, so area share is cell share
hood_cells = Counter(c["properties"].get("hood") or "" for c in grid)
cell_pop = {}
for r in cell_rows:
    n = hood_cells.get(r["hood"]) or 0
    pop = pop_map.get(norm_name(r["hood"]), 0)
    cell_pop[r["cell_id"]] = pop / n if n and pop else 0.0
print("population cells:", sum(1 for v in cell_pop.values() if v > 0),
      "people placed:", round(sum(cell_pop.values())))

# ---------- hood indicator table ----------
heat_med = sorted((heat[h["name"]][0] / (h["area"] or 1)) for h in hood_rows)[len(hood_rows) // 2]
ind_rows = []
for h in hood_rows:
    nm = h["name"]
    g = gap[nm]
    area = h["area"] or 1
    heat_total, heat_cells = heat[nm]
    cells_list = [c for c in grid if c["properties"].get("hood") == nm]
    low_share = (sum(1 for c in cells_list if c["properties"]["count"] <= 2) / len(cells_list)
                if cells_list else 0.0)
    isoc = iso_cov.get(nm, Counter())
    icells = sum(isoc.values()) or 1
    ind_rows.append({
        "name": nm, "area_km2": round(area, 3), "pois": h["records"],
        "services": sum(1 for s in services if s.get("neighborhood") == nm),
        "cells": heat_cells, "heat_total": heat_total,
        "heat_per_km2": round(heat_total / area, 1),
        "cov400": round(g["cov400"], 3), "cov800": round(g["cov800"], 3),
        "nearest_avg_m": g["nearest_avg_m"],
        "low_cell_share": round(low_share, 3),
        "gap": (g["cov400"] < 0.9 or low_share > 0.3
               or (heat_total / area) < heat_med * 0.75
               or transit[nm]["access_400"] < 0.5),
        "gap_400": g["cov400"] < 0.30, "gap_800": g["cov800"] < 0.60,
        "walk_share": round(walk_len[nm] / road_len[nm], 3) if road_len[nm] else 0,
        "road_km": round(sp[nm]["len"] / 1000, 2),
        "sidewalk_pct": (round(100 * sp[nm]["sw_yes"] / sp[nm]["sw_tag"], 1)
                         if sp[nm]["sw_tag"] else ""),
        "sidewalk_tagged_pct": (round(100 * sp[nm]["sw_tag"] / sp[nm]["len"], 1)
                                if sp[nm]["len"] else 0),
        "sidewalk_no_roads": round(sp[nm]["sw_no"] / 1000, 2),
        "lit_pct": (round(100 * sp[nm]["lit_yes"] / sp[nm]["lit_tag"], 1)
                    if sp[nm]["lit_tag"] else ""),
        "lit_tagged_pct": (round(100 * sp[nm]["lit_tag"] / sp[nm]["len"], 1)
                           if sp[nm]["len"] else 0),
        "dirt_pct": (round(100 * sp[nm]["sf_dirt"] / sp[nm]["sf_tag"], 1)
                     if sp[nm]["sf_tag"] else ""),
        "surface_tagged_pct": (round(100 * sp[nm]["sf_tag"] / sp[nm]["len"], 1)
                               if sp[nm]["len"] else 0),
        "dirt_untagged_pct": (round(100 * (sp[nm]["len"] - sp[nm]["sf_tag"]) / sp[nm]["len"], 1)
                              if sp[nm]["len"] else 0),
        "green_area_km2": round(green_area[nm] / 1e6, 3),
        "green_area_m2_per_capita": (round(green_area[nm] / rpop) if (rpop := pop_map.get(norm_name(nm), 0)) else ""),
        "green_pct_of_area": (round(100 * green_area[nm] / (area * 1e6), 1) if area else ""),
        "parks": park_n[nm],
        "trees": tree_n[nm],
        "crossing_n": cross_nodes[nm],
        "crossing_per_km2": round(cross_nodes[nm] / area, 2),
        "crossing_per_km": (round(1000 * cross_nodes[nm] / sp[nm]["len"], 2)
                            if sp[nm]["len"] else ""),
        "crossings": cross_cnt[nm], "crossings_per_km2": round(cross_cnt[nm] / area, 1),
        "intersections": inter_cnt[nm],
        "intersections_per_km2": round(inter_cnt[nm] / area, 1),
        "bus_stops": transit[nm]["bus_stops"], "metro_stops": transit[nm]["metro_stops"],
        "bus_lines": transit[nm]["bus_lines"], "metro_lines": transit[nm]["metro_lines"],
        "nearest_metro_m": transit[nm]["nearest_metro_m"],
        "nearest_bus_m": transit[nm]["nearest_bus_m"],
        "bus_cov400": transit[nm]["bus_cov400"],
        "metro_cov400": transit[nm]["metro_cov400"], "metro_cov800": transit[nm]["metro_cov800"],
        "transit_cov400": transit[nm]["access_400"],
        "transit_cov800": transit[nm]["access_800"],
        "iso5_pct": round(100 * isoc.get("5", 0) / icells, 1),
        "iso10_pct": round(100 * (isoc.get("5", 0) + isoc.get("10", 0)) / icells, 1),
        "iso15_pct": round(100 * (isoc.get("5", 0) + isoc.get("10", 0) + isoc.get("15", 0)) / icells, 1),
        "population": pop_map.get(norm_name(nm), ""),
        "pop_density": (round(rpop / area) if (rpop := pop_map.get(norm_name(nm), 0)) else ""),
        # uniform density inside the neighbourhood: people outside = population x uncovered share
        "pop_out400": (round(rpop * (1 - g["cov400"])) if rpop else ""),
        "pop_out800": (round(rpop * (1 - g["cov800"])) if rpop else ""),
        "pop_out400_pct": (round(100 * (1 - g["cov400"]), 1) if rpop else ""),
        "pop_out800_pct": (round(100 * (1 - g["cov800"]), 1) if rpop else ""),
    })

# walkability score
ws = norm_minmax([r["walk_share"] for r in ind_rows])
wc = norm_minmax([r["crossings_per_km2"] for r in ind_rows])
wi = norm_minmax([r["intersections_per_km2"] for r in ind_rows])
wa = norm_minmax([r["cov400"] for r in ind_rows])
for i, r in enumerate(ind_rows):
    r["walk_score"] = round(100 * (0.35 * ws[i] + 0.20 * wc[i] + 0.20 * wi[i] + 0.25 * wa[i]), 1)
    if r["population"]:
        r["services_per_1000"] = round(1000 * r["services"] / r["population"], 2)
    else:
        r["services_per_1000"] = ""

ind_rows.sort(key=lambda r: r["walk_score"])
# old rule kept for comparison: gap flag first, then service density
by_gap = sorted(ind_rows, key=lambda r: (not r["gap"], r["heat_per_km2"]))
for i, r in enumerate(by_gap, 1):
    r["gap_rank"] = i


# ---------- priority ranking weighted by population ----------
# need = people outside coverage (400 m, plus half weight for 800 m)
#        + shortage of services per 1000 people against the region median
pop_ranked = [r for r in ind_rows if r["population"]]


def _mm(vals):
    lo, hi = min(vals), max(vals)
    return [(v - lo) / (hi - lo) if hi > lo else 0.5 for v in vals]


spc_sorted = sorted(r["services_per_1000"] for r in pop_ranked)
spc_med = spc_sorted[len(spc_sorted) // 2] or 1e-9
need_people = [(r["pop_out400"] or 0) + 0.5 * (r["pop_out800"] or 0) for r in pop_ranked]
need_svc = [max(0.0, (spc_med - r["services_per_1000"]) / spc_med) for r in pop_ranked]
n_people, n_svc = _mm(need_people), _mm(need_svc)
for i, r in enumerate(pop_ranked):
    r["need_score"] = round(100 * (0.6 * n_people[i] + 0.4 * n_svc[i]), 1)
    r["spc_short_pct"] = round(100 * need_svc[i], 1)
    r["under_people"] = round(need_people[i])

pop_ranked.sort(key=lambda r: -r["need_score"])
for i, r in enumerate(pop_ranked, 1):
    r["priority_rank"] = i
    r["rank_change"] = r["gap_rank"] - i  # positive = moved up the priority list
for r in ind_rows:
    if not r["population"]:
        r.setdefault("need_score", "")
        r.setdefault("rank_change", "")
        r["priority_rank"] = len(pop_ranked) + 1
ranked = sorted(pop_ranked, key=lambda r: r["priority_rank"]) + \
    [r for r in ind_rows if not r["population"]]

# ---------- write files ----------
def write_csv(path, rows, cols):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


base_cols = ["name", "area_km2", "population", "services", "services_per_1000",
             "pop_out400", "pop_out800", "pop_out800_pct",
             "under_people", "spc_short_pct", "need_score", "priority_rank", "gap_rank",
             "rank_change",
             "pois", "cells", "heat_total", "heat_per_km2",
             "cov400", "cov800", "low_cell_share", "nearest_avg_m", "gap"]
write_csv(f"{OUT}/tehran15_service_gap.csv", ind_rows, base_cols)
write_csv(f"{OUT}/tehran15_walkability.csv", ind_rows,
          ["name", "walk_share", "crossings", "crossings_per_km2", "intersections",
           "intersections_per_km2", "cov400", "walk_score", "road_km",
           "sidewalk_pct", "sidewalk_tagged_pct", "sidewalk_no_roads",
           "lit_pct", "lit_tagged_pct", "dirt_pct", "surface_tagged_pct",
           "dirt_untagged_pct", "crossing_n", "crossing_per_km2", "crossing_per_km"])
write_csv(f"{OUT}/tehran15_transit_access.csv", ind_rows,
          ["name", "bus_stops", "metro_stops", "bus_lines", "metro_lines",
           "nearest_bus_m", "nearest_metro_m", "bus_cov400", "metro_cov400",
           "metro_cov800", "transit_cov400", "transit_cov800",
           "iso5_pct", "iso10_pct", "iso15_pct"])
write_csv(f"{OUT}/tehran15_data_completion.csv", [comp_all] + comp_rows,
          ["group", "total", "phone_pct", "hours_pct", "website_pct", "no_phone_no_hours"])
write_csv(f"{OUT}/tehran15_commercial_corridors.csv", corr_rows,
          ["street", "length_m", "shops_near", "segments", "shops_per_km"])
write_csv(f"{OUT}/tehran15_service_hours.csv", hours_rows,
          ["name", "services", "known_hours", "known_pct", "parsed_hours", "open_evening",
           "evening_pct", "open_night", "night_pct", "open_friday", "friday_pct", "all_day",
           "health_known", "health_evening", "health_night"])

all_cols = ["name", "area_km2", "population", "pop_density", "pop_out400", "pop_out800",
            "pop_out400_pct", "pop_out800_pct", "under_people", "spc_short_pct",
            "need_score", "priority_rank", "gap_rank", "rank_change",
            "pois", "services", "services_per_1000",
            "heat_total", "heat_per_km2", "cov400", "cov800", "low_cell_share", "nearest_avg_m",
            "gap", "walk_share", "walk_score", "crossings_per_km2",
            "road_km", "sidewalk_pct", "sidewalk_tagged_pct", "sidewalk_no_roads",
            "lit_pct", "lit_tagged_pct", "dirt_pct", "surface_tagged_pct",
            "dirt_untagged_pct", "crossing_n", "crossing_per_km2", "crossing_per_km",
            "intersections_per_km2", "bus_stops", "metro_stops", "bus_lines", "metro_lines",
            "nearest_bus_m", "nearest_metro_m", "bus_cov400", "metro_cov400",
            "metro_cov800", "transit_cov400", "transit_cov800",
            "iso5_pct", "iso10_pct", "iso15_pct",
            "green_area_km2", "green_area_m2_per_capita", "green_pct_of_area", "parks", "trees"]
write_csv(f"{OUT}/tehran15_hood_indicators.csv", ind_rows, all_cols)

geo_props = {r["name"]: r for r in ind_rows}
feats = []
for f in hoods["features"]:
    nm = f["properties"]["name"]
    p = dict(geo_props.get(nm, {"name": nm}))
    feats.append({"type": "Feature", "geometry": f["geometry"], "properties": p})
json.dump({"type": "FeatureCollection", "features": feats},
          open(f"{OUT}/tehran15_hood_indicators.geojson", "w", encoding="utf-8"),
          ensure_ascii=False)
json.dump({"type": "FeatureCollection", "features": corr_feats},
          open(f"{OUT}/tehran15_commercial_corridors.geojson", "w", encoding="utf-8"),
          ensure_ascii=False)
json.dump(iso, open(f"{OUT}/tehran15_isochrone_grid.geojson", "w", encoding="utf-8"),
          ensure_ascii=False)
pop_feats = []
for f in iso["features"]:
    p = dict(f["properties"])
    p["population"] = round(cell_pop.get(p["cell_id"], 0.0), 1)
    pop_feats.append({"type": "Feature", "geometry": f["geometry"], "properties": p})
json.dump({"type": "FeatureCollection", "features": pop_feats},
          open(f"{OUT}/tehran15_population_grid.geojson", "w", encoding="utf-8"),
          ensure_ascii=False)

missing = []
for r in pois:
    if not (r.get("phone_all") or "").strip() and not (r.get("opening_hours") or "").strip():
        missing.append({"name": r.get("name") or "", "group": r.get("group") or "",
                        "category": r.get("category") or "", "neighborhood": r.get("neighborhood") or "",
                        "lat": r["lat"], "lon": r["lon"], "osm_id": r.get("osm_id") or "",
                        "website": r.get("website") or "", "phone": r.get("phone_all") or ""})
missing.sort(key=lambda r: (r["group"], r["category"], r["name"]))
write_csv(f"{OUT}/tehran15_missing_contact.csv", missing,
          ["name", "group", "category", "neighborhood", "lat", "lon", "osm_id", "phone", "website"])

# ---------- report ----------
def esc(v):
    return str(v).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def table(rows, cols, heads, fmt=None):
    h = "".join(f"<th>{esc(c)}</th>" for c in heads)
    body = []
    for r in rows:
        tds = []
        for c in cols:
            v = r.get(c, "")
            if fmt and c in fmt:
                v = fmt[c](v)
            tds.append(f"<td>{esc(v)}</td>")
        body.append("<tr>" + "".join(tds) + "</tr>")
    return f"<table><thead><tr>{h}</tr></thead><tbody>{''.join(body)}</tbody></table>"


def yn(v):
    return "بله" if v else "خیر"


gap_rows = [r for r in ranked if r["gap"]]
walk_rows = sorted(ind_rows, key=lambda r: -r["walk_score"])
transit_rows = sorted(ind_rows, key=lambda r: -r["transit_cov400"])
line_groups = {}
for ln in transit_lines:
    key = ln.get("ref") or ln["__osm"]
    g = line_groups.setdefault(key, {"ref": key, "mode": "مترو" if ln["route"] in ("subway", "light_rail", "train") else "اتوبوس",
                                    "name": ln.get("name") or "", "from": ln.get("from") or "",
                                    "to": ln.get("to") or "", "length_m": 0, "hoods": set(),
                                    "routes": 0})
    g["routes"] += 1
    g["length_m"] = max(g["length_m"], ln["__length_m"])
    g["hoods"].update(ln.get("__hoods") or [])
    if len(ln.get("name") or "") < len(g["name"]):
        g["name"] = ln["name"]
line_rows = sorted(line_groups.values(), key=lambda x: (x["mode"] != "مترو", -x["length_m"]))
bus_route_n = sum(1 for ln in transit_lines if ln["route"] == "bus")
metro_route_n = sum(1 for ln in transit_lines if ln["route"] in ("subway", "light_rail"))
bus_ref_n = len({ln.get("ref") or ln["__osm"] for ln in transit_lines if ln["route"] == "bus"})
metro_ref_n = len({ln.get("ref") or ln["__osm"] for ln in transit_lines if ln["route"] in ("subway", "light_rail")})
metro_entrance_n = sum(1 for s in metros if s.get("kind") == "entrance")
metro_station_n = sum(1 for s in metros if s.get("kind") == "station")
for r in line_rows:
    r["length_km"] = round(r["length_m"] / 1000, 2)
    r["hoods_n"] = len(r["hoods"])
    r["from_to"] = (r["from"] + " ← " + r["to"]) if r["from"] else r["name"]
pop_rows = sorted([r for r in ind_rows if r["population"]], key=lambda r: -(r["pop_out800"] or 0))
street_rows = sorted(ind_rows, key=lambda r: -(r["sidewalk_pct"] if r["sidewalk_pct"] != "" else -1))
green_rows = sorted(ind_rows, key=lambda r: -(r["green_area_m2_per_capita"] if r["green_area_m2_per_capita"] != "" else -1))
total_green_km2 = round(sum(green_area.values()) / 1e6, 2)
total_parks = sum(park_n.values())
total_trees = sum(tree_n.values())
sw_yes_km = round(sum(v for v in (sp[h["name"]]["sw_yes"] for h in hood_rows)) / 1000, 1)
sw_no_km = round(sum(v for v in (sp[h["name"]]["sw_no"] for h in hood_rows)) / 1000, 1)
lit_yes_km = round(sum(v for v in (sp[h["name"]]["lit_yes"] for h in hood_rows)) / 1000, 1)
dirt_km = round(sum(v for v in (sp[h["name"]]["sf_dirt"] for h in hood_rows)) / 1000, 1)
sw_roads = sum(1 for f in streets if (raw_roads.get(f["properties"].get("osm_id")) or {}).get("sidewalk"))
lit_roads = sum(1 for f in streets if (raw_roads.get(f["properties"].get("osm_id")) or {}).get("lit"))
sf_roads = sum(1 for f in streets if (raw_roads.get(f["properties"].get("osm_id")) or {}).get("surface"))
cross_total = sum(cross_nodes.values())
total_pop = sum(r["population"] for r in pop_rows)
pop_cells = sum(1 for v in cell_pop.values() if v > 0)
total_out400 = sum((r["pop_out400"] or 0) for r in pop_rows)
total_out800 = sum((r["pop_out800"] or 0) for r in pop_rows)

html = f"""<!DOCTYPE html><html lang="fa" dir="rtl"><head><meta charset="utf-8">
<title>تحلیل خدمات منطقه ۱۵</title>
<style>
body{{font-family:Tahoma,sans-serif;background:#f6f7f9;color:#222;margin:0;padding:18px}}
h1{{font-size:20px;color:#1f4e78}} h2{{font-size:16px;color:#1f4e78;margin-top:26px;border-bottom:1px solid #ccd;padding-bottom:4px}}
p{{font-size:13px;line-height:1.9}} .note{{background:#fff8e1;border-right:4px solid #f0ad4e;padding:8px 12px;font-size:12px;border-radius:4px}}
table{{border-collapse:collapse;width:100%;background:#fff;font-size:11px;margin-top:8px}}
th,td{{border:1px solid #dfe3e8;padding:4px 6px;text-align:center;white-space:nowrap}}
th{{background:#eaf1f8}} tbody tr:nth-child(even){{background:#fafbfc}}
.k{{display:inline-block;background:#fdecea;color:#a12a1f;border-radius:3px;padding:0 6px}}
</style></head><body>
<h1>تحلیل خدمات و دسترسی — منطقه ۱۵ تهران</h1>
<p>منبع داده: OpenStreetMap (ODbL) و داده پاک‌شده مرحله ۱۵. شکاف خدمات و محدوده زمانی از فاصله پیاده‌روی روی شبکه معابر محاسبه شده است؛ بقیه فاصله‌ها خط مستقیم است.</p>
<p class="note">جمعیت هر محله در داده OSM نیست. فایل <b>tehran15_neighborhood_population.csv</b> به‌عنوان قالب ساخته شد؛ جمعیت سرشماری را در آن پر کنید و اسکریپت را دوباره اجرا کنید تا ستون خدمات به‌ازای ۱۰۰۰ نفر پر شود.</p>

<h2>۱. شکاف خدمات (۴۰۰ و ۸۰۰ متر)</h2>
<p>{len(gap_rows)} محله زیر آستانه است. آستانه: پوشش ۴۰۰ متر کمتر از ۹۰٪، یا بیش از ۵۰٪ سلول‌ها با کمتر از ۳ خدمت، یا تراکم خدمت کمتر از نصف میانه منطقه. پوشش از فاصله پیاده‌روی روی شبکه معابر (با احتساب بزرگراه به‌عنوان سد) حساب شده است، نه خط مستقیم.</p>
<p>رتبه اولویت با جمعیت دوباره حساب شد: ۶۰٪ از «تعداد نفر محروم» و ۴۰٪ از «کمبود خدمات سرانه». نفر محروم یعنی جمعیت بیرون از پوشش ۴۰۰ متر، به‌اضافه نیمی از جمعیت بیرون از ۸۰۰ متر. کمبود خدمات سرانه یعنی فاصله نسبی خدمات هر ۱۰۰۰ نفر از میانه منطقه ({spc_med:.2f} خدمت). هر دو بخش بین محله‌ها به بازه ۰ تا ۱۰۰ برده شد. امتیاز نیاز ۰ تا ۱۰۰ است و رتبه ۱ بالاترین نیاز است. ستون «تغییر» اختلاف با رتبه‌بندی قبلی است (بر پایه پرچم شکاف و تراکم خدمت)؛ عدد مثبت یعنی محله در اولویت بالا آمده است.</p>
{table(ranked, ["priority_rank","name","population","pop_out400","pop_out800","services","services_per_1000","spc_short_pct","need_score","gap_rank","rank_change","gap"], ["رتبه","محله","جمعیت","بیرون ۴۰۰ متر (نفر)","بیرون ۸۰۰ متر (نفر)","خدمات","خدمات به‌ازای ۱۰۰۰ نفر","کمبود سرانه","امتیاز نیاز","رتبه قبلی","تغییر","شکاف"], {"spc_short_pct": lambda v: (f"{v}٪" if v != "" else ""), "rank_change": lambda v: ("" if v == "" else (f"+{v}" if int(v) > 0 else str(v))), "gap": yn})}
<p>جزئیات مکانی هر محله در جدول زیر است: مساحت، تراکم خدمت، پوشش ۴۰۰ متر، سلول‌های کم‌خدمت و میانگین فاصله پیاده.</p>
{table(sorted(ranked, key=lambda r: r["priority_rank"]), ["priority_rank","name","area_km2","services","heat_per_km2","cov400","low_cell_share","nearest_avg_m"], ["رتبه","محله","مساحت","خدمات","خدمات در کیلومتر مربع","پوشش ۴۰۰ متر","سلول‌های کم‌خدمت","میانگین فاصله پیاده"], {"cov400": lambda v: f"{100*float(v):.0f}٪", "low_cell_share": lambda v: f"{100*float(v):.0f}٪"})}

<h2>۲. خدمات به‌ازای جمعیت</h2>
<p>جمعیت {len(pop_rows)} محله — در مجموع {total_pop:,} نفر — در فایل <b>tehran15_neighborhood_population.csv</b> وارد شد. منبع: داده‌نما، مرکز آمار و رصد شهری شهرداری تهران؛ سال نزدیک ۱۳۹۵. نام‌های سرشماری به نام محله‌های OSM نگاشت شد.</p>
<p>جمعیت هر محله به‌طور یکنواخت روی {pop_cells} سلول کاری همان محله پخش شد. «بیرون از پوشش» یعنی جمعیت ضربدر سهم نقطه‌های نمونه (شبکه ۱۶۰ متری) که فاصله پیاده‌روی آن‌ها تا نزدیک‌ترین خدمت بیشتر از ۴۰۰ یا ۸۰۰ متر است. فاصله از گراف شبکه معابر و با احتساب بزرگراه به‌عنوان سد به دست آمده است. فرض پخش یکنواخت جمعیت در محله است؛ داده بلوک جمعیتی برای دقت بیشتر لازم است.</p>
{table(pop_rows, ["name","population","pop_density","services","services_per_1000","pop_out400","pop_out800","pop_out800_pct"], ["محله","جمعیت","نفر در کیلومتر مربع","خدمات","خدمات به‌ازای ۱۰۰۰ نفر","بیرون از ۴۰۰ متر","بیرون از ۸۰۰ متر","سهم بیرون از ۸۰۰ متر"], {"pop_out800_pct": lambda v: (f"{v}٪" if v != "" else "")})}

<p>در کل، {total_out400:,} نفر بیرون از پوشش ۴۰۰ متر و {total_out800:,} نفر بیرون از پوشش ۸۰۰ متر هستند. لایه سلولی جمعیت در <b>tehran15_population_grid.geojson</b> است.</p>

<h2>۳. شاخص پیاده‌روی</h2>
<p>امتیاز ۰ تا ۱۰۰ از چهار بخش: سهم طول معابر پیاده (۳۵٪)، تراکم گذرگاه عابر (۲۰٪)، تراکم تقاطع (۲۰٪)، پوشش خدمات ۴۰۰ متر (۲۵٪).</p>
{table(walk_rows, ["name","walk_share","crossings_per_km2","intersections_per_km2","cov400","walk_score"], ["محله","سهم معابر پیاده","گذرگاه در کیلومتر مربع","تقاطع در کیلومتر مربع","پوشش ۴۰۰ متر","امتیاز"], {"walk_share": lambda v: f"{100*float(v):.0f}٪", "cov400": lambda v: f"{100*float(v):.0f}٪"})}

<h2>۴. کیفیت معابر: پیاده‌رو، روشنایی، گذرگاه و سطح خاکی</h2>
<p>هر شاخص از طول معابر همان محله حساب شد. معیارها: سهم معابر با پیاده‌رو از تگ <b>sidewalk</b> (بله، دو طرف، چپ، راست یا معبر جدا)؛ سهم معابر روشن از تگ <b>lit=yes</b>؛ شمار گذرگاه عابر از گره‌های <b>highway=crossing</b>؛ سهم معبر خاکی از تگ <b>surface</b> (dirt، unpaved، ground، earth، gravel، compacted و مانند آن).</p>
<p class="note">این تگ‌ها در OSM کم پرشده‌اند: sidewalk روی {sw_roads} معبر، lit روی {lit_roads} معبر و surface روی {sf_roads} معبر. برای همین هر درصد فقط روی معابر تگ‌دار حساب شد و ستون «پوشش تگ» نشان می‌دهد چند درصد طول معابر آن محله تگ دارد. درصد پیاده‌رو و روشنایی و خاکی را با پوشش تگ پایین به کل محله نسبت ندهید.</p>
{table(street_rows, ["name","road_km","sidewalk_pct","sidewalk_tagged_pct","sidewalk_no_roads","lit_pct","lit_tagged_pct","crossing_n","crossing_per_km2","dirt_pct","surface_tagged_pct"], ["محله","طول معابر (km)","سهم پیاده‌رو","پوشش تگ پیاده‌رو","معبر بدون پیاده‌رو (km)","سهم روشنایی","پوشش تگ روشنایی","گذرگاه عابر","گذرگاه در کیلومتر مربع","سهم خاکی","پوشش تگ سطح"], {"sidewalk_pct": lambda v: f"{v}٪" if v != "" else "بدون تگ", "sidewalk_tagged_pct": lambda v: f"{v}٪", "lit_pct": lambda v: f"{v}٪" if v != "" else "بدون تگ", "lit_tagged_pct": lambda v: f"{v}٪", "dirt_pct": lambda v: f"{v}٪" if v != "" else "بدون تگ", "surface_tagged_pct": lambda v: f"{v}٪"})}
<p>در کل {sw_yes_km:.1f} کیلومتر معبر تگ‌دار پیاده‌رو دارد و {sw_no_km:.1f} کیلومتر تگ sidewalk=no دارد. {lit_yes_km:.1f} کیلومتر روشن و {dirt_km:.1f} کیلومتر خاکی ثبت شده است. {cross_total} گذرگاه عابر در گره‌های داده هست.</p>

<h2>۵. فضای سبز: پارک و پوشش گیاهی</h2>
<p>پارک‌ها، باغ‌ها، مراتع، جنگل‌ها و پوشش گیاهی از OpenStreetMap استخراج شد. در کل {total_green_km2} کیلومتر مربع فضای سبز ثبت شده است، {total_parks} پارک/باغ و {total_trees} درخت تگ‌دار. سرانه به متر مربع برای هر نفر از جمعیت محله حساب شد.</p>
<p class="note">مساحت هر چندضلعی از مختصات گره‌ها و با تقریب متریک محاسبه شد. پارک‌های چندبخشی (مانند بوستان آزادگان) از رابطه‌های OSM گرفته شدند. تگ درخت در این محدوده ثبت نشده است، بنابراین شمار درخت صفر است.</p>
{table(green_rows, ["name","area_km2","population","green_area_km2","green_area_m2_per_capita","green_pct_of_area","parks","trees"], ["محله","مساحت محله","جمعیت","فضای سبز (km²)","سرانه فضای سبز (m²/نفر)","سهم فضای سبز","پارک/باغ","درخت"], {"green_pct_of_area": lambda v: (f"{v}٪" if v != "" else "")})}

<h2>۶. تکمیل داده تلفن و ساعات کار</h2>
<p>در {comp_all['total']} رکورد، {comp_all['phone_pct']}٪ تلفن و {comp_all['hours_pct']}٪ ساعات کار دارند. {comp_all['no_phone_no_hours']} رکورد هیچ‌کدام را ندارد و در فایل <b>tehran15_missing_contact.csv</b> فهرست شده است.</p>
<p class="note">با Google Maps از طریق SerpApi، {len(enrich)} رکورد تطبیق داده شد و {filled.get('phone', 0)} تلفن، {filled.get('hours', 0)} ساعت کار و {filled.get('website', 0)} وبگاه تازه به فیلدهای خالی اضافه شد. فهرست تطبیق‌ها در <b>tehran15_places_enrichment.csv</b> است. تطبیق بر پایه نام و فاصله انجام شد؛ رکوردهای با نام عمومی یا فاصله زیاد کنار گذاشته شدند.</p>
{table([comp_all] + comp_rows, ["group","total","phone_pct","hours_pct","website_pct","no_phone_no_hours"], ["گروه","رکورد","تلفن","ساعات کار","وبگاه","بدون تلفن و ساعت"])}

<h2>۷. محدوده دسترسی زمانی (۵، ۱۰، ۱۵ دقیقه)</h2>
<p>زمان از شبکه معابر با سرعت {int(WALK_SPEED)} متر در دقیقه و از مبدأ {origin_src} ({len(res_b)} نقطه) محاسبه شد. بزرگراه‌ها و راه‌آهن سطحی سد شمرده شدند: عبور فقط از پل، تونل و گره مشترک ممکن است. {barrier_cut} عبور غیرمجاز حذف شد و {snap_reject} نقطه به گره هم‌سمت سد منتقل شد.</p>
{table(sorted(ind_rows, key=lambda r: -r["iso15_pct"]), ["name","iso5_pct","iso10_pct","iso15_pct"], ["محله","پوشش ۵ دقیقه","پوشش ۱۰ دقیقه","پوشش ۱۵ دقیقه"], {"iso5_pct": lambda v: f"{v}٪", "iso10_pct": lambda v: f"{v}٪", "iso15_pct": lambda v: f"{v}٪"})}

<h2>۸. حمل‌ونقل عمومی: خطوط و دسترسی پیاده</h2>
<p>از OpenStreetMap {bus_route_n} مسیر اتوبوس ({bus_ref_n} خط) و {metro_route_n} مسیر مترو ({metro_ref_n} خط) استخراج شد. این خطوط از راه‌های عضو رابطه ساخته و به مرز منطقه بریده شدند. در داده {len(buses)} ایستگاه اتوبوس، {metro_station_n} ایستگاه مترو و {metro_entrance_n} ورودی مترو هست. مسیر کامل هر خط در <b>tehran15_transit_lines.geojson</b> است.</p>
<p>دسترسی برای هر محله از فاصله پیاده‌روی روی شبکه معابر سنجیده شد. نقطه‌های نمونه هر محله با فاصله ۱۶۰ متر به نزدیک‌ترین گره معبر وصل شدند و فاصله تا نزدیک‌ترین ایستگاه با گراف محاسبه شد. بزرگراه و راه‌آهن سطحی سد شمرده شد. «پوشش ۴۰۰ متر» یعنی سهم نقطه‌های نمونه که فاصله پیاده‌روی آن‌ها تا ایستگاه ۴۰۰ متر یا کمتر است. برای مترو ورودی مبنا است، نه خود ایستگاه.</p>
<table><thead><tr><th>خط</th><th>حالت</th><th>مسیر</th><th>طول در منطقه (km)</th><th>محله‌های مسیر</th></tr></thead><tbody>{''.join(f'<tr><td>{esc(r["ref"])}</td><td>{r["mode"]}</td><td>{esc(r["from_to"])}</td><td>{r["length_km"]}</td><td>{r["hoods_n"]}</td></tr>' for r in line_rows)}</tbody></table>
<p>دسترسی پیاده هر محله:</p>
{table(transit_rows, ["name","bus_stops","metro_stops","bus_lines","metro_lines","nearest_bus_m","bus_cov400","nearest_metro_m","metro_cov400","metro_cov800","transit_cov400","transit_cov800"], ["محله","ایستگاه اتوبوس","ایستگاه/ورودی مترو","خط اتوبوس","خط مترو","فاصله پیاده تا اتوبوس (m)","پوشش اتوبوس ۴۰۰ متر","فاصله پیاده تا مترو (m)","پوشش مترو ۴۰۰ متر","پوشش مترو ۸۰۰ متر","پوشش ترکیبی ۴۰۰ متر","پوشش ترکیبی ۸۰۰ متر"], {"bus_cov400": lambda v: f"{100*float(v):.0f}٪", "metro_cov400": lambda v: f"{100*float(v):.0f}٪", "metro_cov800": lambda v: f"{100*float(v):.0f}٪", "transit_cov400": lambda v: f"{100*float(v):.0f}٪", "transit_cov800": lambda v: f"{100*float(v):.0f}٪"})}

<h2>۹. کریدورهای تجاری</h2>
<p>فروشگاه‌ها و خدمات تجاری در فاصله ۶۰ متری معابر اصلی شمرده شدند. {len(corr_rows)} خیابان آستانه را گذراند (دست‌کم ۱۵ واحد و ۲۰۰ متر طول).</p>
{table(corr_rows[:25], ["street","length_m","shops_near","segments","shops_per_km"], ["خیابان","طول","واحد تجاری","قطعه","واحد در کیلومتر"])}

<h2>۱۰. دسترسی زمانی خدمات (عصر و شب)</h2>
<p>ساعت کار فقط برای {hours_tot['known']} رکورد از {len(pois)} رکورد ({round(100*hours_tot['known']/len(pois),1)}٪) ثبت شده است. از این تعداد، {hours_tot['parsed']} مورد قابل خواندن بود. ساعت ۲۰:۰۰، ۲۳:۰۰ و ظهر جمعه بررسی شد. نتیجه فقط برای همین زیرمجموعه معتبر است و به همه خدمات محله تعمیم داده نمی‌شود.</p>
<p class="note">بخشی از این ساعت‌ها از Google Maps (SerpApi) آمده است: {filled.get('hours', 0)} رکورد. بقیه از OSM است. ساعت‌های Google از متن فارسی روزهای هفته به قالب استاندارد تبدیل شد. ساعت‌های مبهم یا ناسازگار کنار گذاشته شدند.</p>
<p>در کل {hours_tot['evening']} خدمت تا ساعت ۲۰:۰۰ باز است، {hours_tot['night']} خدمت تا ۲۳:۰۰ و {hours_tot['all_day']} خدمت تمام‌وقت است. از {hours_tot['health_known']} خدمت درمانی با ساعت معلوم، {hours_tot['health_evening']} مورد عصر و {hours_tot['health_night']} مورد شب باز است.</p>
{table(sorted(hours_rows, key=lambda r: -(r["evening_pct"] or 0)), ["name","services","known_hours","open_evening","evening_pct","open_night","night_pct","all_day","health_known","health_evening"], ["محله","خدمات","ساعت معلوم","باز در ۲۰:۰۰","سهم عصر","باز در ۲۳:۰۰","سهم شب","تمام‌وقت","درمان با ساعت","درمان عصر"], {"evening_pct": lambda v: f"{v}٪" if v != "" else "", "night_pct": lambda v: f"{v}٪" if v != "" else ""})}

<p style="margin-top:24px;font-size:11px;color:#666">فایل‌های خروجی: tehran15_hood_indicators.csv/.geojson، tehran15_service_gap.csv، tehran15_walkability.csv، tehran15_transit_access.csv، tehran15_data_completion.csv، tehran15_missing_contact.csv، tehran15_isochrone_grid.geojson، tehran15_isochrone_changes.csv، tehran15_service_hours.csv، tehran15_commercial_corridors.csv/.geojson، tehran15_population_grid.geojson، tehran15_places_enrichment.csv، tehran15_transit_lines.csv/.geojson</p>
</body></html>"""
open(f"{OUT}/tehran15_analysis_report.html", "w", encoding="utf-8").write(html)

print("hoods:", len(ind_rows), "gap hoods:", len(gap_rows),
      "walk best:", walk_rows[0]["name"], walk_rows[0]["walk_score"])
print("isochrone cells:", len(iso), "origin pts:", len(res_b), "origin:", origin_src)
print("grid nodes:", len(nodes), "corridor streets:", len(corr_rows),
      "corr segments:", sum(1 for f in corr_feats if f["properties"]["corridor"]))
print("barriers:", barrier_ways, "segments:", len(barrier_segs),
      "unauthorised crossings cut:", barrier_cut,
      "snaps moved off barrier:", snap_reject)
print("median cov800:", sorted(r["cov800"] for r in ind_rows)[len(ind_rows) // 2])
print("hours known:", hours_tot["known"], "parsed:", hours_tot["parsed"],
      "evening:", hours_tot["evening"], "night:", hours_tot["night"],
      "all_day:", hours_tot["all_day"], "health evening:", hours_tot["health_evening"])
print("DONE", flush=True)
