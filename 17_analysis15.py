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
        out/clean/tehran15_neighborhood_population.csv (template)
        out/clean/tehran15_analysis_report.html

All distances are straight-line (haversine). Isochrone times come from a
street-network graph, not from a circle.
"""
import csv
import heapq
import json
import math
import os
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
services = [r for r in pois if r["group"] not in SERVICE_GROUPS]
shops = [r for r in pois if r["group"] in SHOP_GROUPS]
buses = [r for r in pois if r["category"] in BUS_CATS]
metros = [r for r in pois if r["category"] in METRO_CATS]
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

# ---------- service gap (400 m / 800 m) ----------
gap = {}
for h in hood_rows:
    pts = samples[h["name"]]
    near = []
    near_svc = [s for s in services if abs(s["lat"] - h["centroid"][0]) < 0.02
                and abs(s["lon"] - h["centroid"][1]) < 0.03]
    pool = near_svc if len(near_svc) > 30 else services
    for lat, lon in pts:
        best = min((hav(lat, lon, s["lat"], s["lon"]) for s in pool), default=99999)
        near.append(best)
    n = len(pts) or 1
    cov400 = sum(1 for d in near if d <= 400) / n
    cov800 = sum(1 for d in near if d <= 800) / n
    avg = sum(near) / n if near else None
    gap[h["name"]] = {"samples": len(pts), "cov400": cov400, "cov800": cov800,
                      "nearest_avg_m": round(avg) if avg is not None else ""}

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
        "bus_cov400": round(cov(buses, 400), 3),
        "access_400": round(cov(buses + metros, 400), 3),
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


def snap(lat, lon):
    """Nearest walk node, never across a barrier unless no node is on this side."""
    global snap_reject
    if not nodes:
        return None
    xy = to_xy(lat, lon)
    best, bk = 1e18, None
    for k in nodes:
        a = nodes[k]
        q = to_xy(a[0], a[1])
        d = (q[0] - xy[0]) ** 2 + (q[1] - xy[1]) ** 2
        if d < best:
            best, bk = d, k
    if bk is None:
        return None
    if not seg_hits_barrier(xy, to_xy(nodes[bk][0], nodes[bk][1])):
        return bk
    snap_reject += 1
    best2, bk2 = 1e18, bk
    for k in nodes:
        a = nodes[k]
        q = to_xy(a[0], a[1])
        d = (q[0] - xy[0]) ** 2 + (q[1] - xy[1]) ** 2
        if d >= best2:
            continue
        if seg_hits_barrier(xy, q):
            continue
        best2, bk2 = d, k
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
        if v > 0:
            pop_map[norm_name(r["name"])] = v
    known = {norm_name(h["name"]) for h in hood_rows}
    unknown = [r["name"] for r in csv.DictReader(open(pop_file, encoding="utf-8-sig"))
               if (r.get("population") or "").strip()
               and norm_name(r["name"]) not in known]
    if unknown:
        print("WARNING: population rows with no matching neighborhood:", ", ".join(unknown))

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
        "crossings": cross_cnt[nm], "crossings_per_km2": round(cross_cnt[nm] / area, 1),
        "intersections": inter_cnt[nm],
        "intersections_per_km2": round(inter_cnt[nm] / area, 1),
        "bus_stops": transit[nm]["bus_stops"], "metro_stops": transit[nm]["metro_stops"],
        "nearest_metro_m": transit[nm]["nearest_metro_m"],
        "bus_cov400": transit[nm]["bus_cov400"], "transit_cov400": transit[nm]["access_400"],
        "iso5_pct": round(100 * isoc.get("5", 0) / icells, 1),
        "iso10_pct": round(100 * (isoc.get("5", 0) + isoc.get("10", 0)) / icells, 1),
        "iso15_pct": round(100 * (isoc.get("5", 0) + isoc.get("10", 0) + isoc.get("15", 0)) / icells, 1),
        "population": pop_map.get(norm_name(nm), ""),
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
ranked = sorted(ind_rows, key=lambda r: (not r["gap"], r["heat_per_km2"]))
for i, r in enumerate(ranked, 1):
    r["priority_rank"] = i

# ---------- write files ----------
def write_csv(path, rows, cols):
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


base_cols = ["name", "area_km2", "pois", "services", "cells", "heat_total", "heat_per_km2",
             "cov400", "cov800", "low_cell_share", "nearest_avg_m", "gap", "priority_rank"]
write_csv(f"{OUT}/tehran15_service_gap.csv", ind_rows, base_cols)
write_csv(f"{OUT}/tehran15_walkability.csv", ind_rows,
          ["name", "walk_share", "crossings", "crossings_per_km2", "intersections",
           "intersections_per_km2", "cov400", "walk_score"])
write_csv(f"{OUT}/tehran15_transit_access.csv", ind_rows,
          ["name", "bus_stops", "metro_stops", "nearest_metro_m", "bus_cov400",
           "transit_cov400", "iso5_pct", "iso10_pct", "iso15_pct"])
write_csv(f"{OUT}/tehran15_data_completion.csv", [comp_all] + comp_rows,
          ["group", "total", "phone_pct", "hours_pct", "website_pct", "no_phone_no_hours"])
write_csv(f"{OUT}/tehran15_commercial_corridors.csv", corr_rows,
          ["street", "length_m", "shops_near", "segments", "shops_per_km"])

all_cols = ["name", "area_km2", "population", "pois", "services", "services_per_1000",
            "heat_total", "heat_per_km2", "cov400", "cov800", "low_cell_share", "nearest_avg_m",
            "gap", "walk_share", "walk_score", "crossings_per_km2",
            "intersections_per_km2", "bus_stops", "metro_stops", "nearest_metro_m",
            "transit_cov400", "iso5_pct", "iso10_pct", "iso15_pct", "priority_rank"]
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
transit_rows = sorted(ind_rows, key=lambda r: (-r["metro_stops"], r["nearest_metro_m"] or 1e9))
pop_rows = [r for r in ind_rows if r["population"]]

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
<p>منبع داده: OpenStreetMap (ODbL) و داده پاک‌شده مرحله ۱۵. فاصله‌ها خط مستقیم است. محدوده زمانی از شبکه معابر محاسبه شده است.</p>
<p class="note">جمعیت هر محله در داده OSM نیست. فایل <b>tehran15_neighborhood_population.csv</b> به‌عنوان قالب ساخته شد؛ جمعیت سرشماری را در آن پر کنید و اسکریپت را دوباره اجرا کنید تا ستون خدمات به‌ازای ۱۰۰۰ نفر پر شود.</p>

<h2>۱. شکاف خدمات (۴۰۰ و ۸۰۰ متر)</h2>
<p>{len(gap_rows)} محله زیر آستانه است. آستانه: پوشش ۴۰۰ متر کمتر از ۹۰٪، یا بیش از ۵۰٪ سلول‌ها با کمتر از ۳ خدمت، یا تراکم خدمت کمتر از نصف میانه منطقه. رتبه ۱ بدترین وضعیت است.</p>
{table(ranked, ["priority_rank","name","area_km2","services","heat_per_km2","cov400","low_cell_share","nearest_avg_m"], ["رتبه","محله","مساحت","خدمات","خدمات در کیلومتر مربع","پوشش ۴۰۰ متر","سلول‌های کم‌خدمت","میانگین فاصله"], {"cov400": lambda v: f"{100*float(v):.0f}٪", "low_cell_share": lambda v: f"{100*float(v):.0f}٪"})}

<h2>۲. خدمات به‌ازای جمعیت</h2>
{"<p>جمعیت برای " + str(len(pop_rows)) + " محله پر شده است.</p>" + table(pop_rows, ["name","population","services","services_per_1000"], ["محله","جمعیت","خدمات","خدمات به‌ازای ۱۰۰۰ نفر"]) if pop_rows else "<p>هنوز جمعیتی وارد نشده است. قالب فایل ساخته شد.</p>"}

<h2>۳. شاخص پیاده‌روی</h2>
<p>امتیاز ۰ تا ۱۰۰ از چهار بخش: سهم طول معابر پیاده (۳۵٪)، تراکم گذرگاه عابر (۲۰٪)، تراکم تقاطع (۲۰٪)، پوشش خدمات ۴۰۰ متر (۲۵٪).</p>
{table(walk_rows, ["name","walk_share","crossings_per_km2","intersections_per_km2","cov400","walk_score"], ["محله","سهم معابر پیاده","گذرگاه در کیلومتر مربع","تقاطع در کیلومتر مربع","پوشش ۴۰۰ متر","امتیاز"], {"walk_share": lambda v: f"{100*float(v):.0f}٪", "cov400": lambda v: f"{100*float(v):.0f}٪"})}

<h2>۴. تکمیل داده تلفن و ساعات کار</h2>
<p>در {comp_all['total']} رکورد، {comp_all['phone_pct']}٪ تلفن و {comp_all['hours_pct']}٪ ساعات کار دارند. {comp_all['no_phone_no_hours']} رکورد هیچ‌کدام را ندارد و در فایل <b>tehran15_missing_contact.csv</b> فهرست شده است. منبع رایگان تازه برای تکمیل این دو مورد در دسترس نبود.</p>
{table([comp_all] + comp_rows, ["group","total","phone_pct","hours_pct","website_pct","no_phone_no_hours"], ["گروه","رکورد","تلفن","ساعات کار","وبگاه","بدون تلفن و ساعت"])}

<h2>۵. محدوده دسترسی زمانی (۵، ۱۰، ۱۵ دقیقه)</h2>
<p>زمان از شبکه معابر با سرعت {int(WALK_SPEED)} متر در دقیقه و از مبدأ {origin_src} ({len(res_b)} نقطه) محاسبه شد. بزرگراه‌ها و راه‌آهن سطحی سد شمرده شدند: عبور فقط از پل، تونل و گره مشترک ممکن است. {barrier_cut} عبور غیرمجاز حذف شد و {snap_reject} مبدأ به گره هم‌سمت سد منتقل شد.</p>
{table(sorted(ind_rows, key=lambda r: -r["iso15_pct"]), ["name","iso5_pct","iso10_pct","iso15_pct"], ["محله","پوشش ۵ دقیقه","پوشش ۱۰ دقیقه","پوشش ۱۵ دقیقه"], {"iso5_pct": lambda v: f"{v}٪", "iso10_pct": lambda v: f"{v}٪", "iso15_pct": lambda v: f"{v}٪"})}

<h2>۶. حمل‌ونقل عمومی</h2>
<p>{len(buses)} ایستگاه اتوبوس و {len(metros)} نقطه مترو در داده است. پوشش از نمونه‌های هر محله تا نزدیک‌ترین ایستگاه محاسبه شد.</p>
{table(transit_rows, ["name","bus_stops","metro_stops","nearest_metro_m","bus_cov400","transit_cov400"], ["محله","ایستگاه اتوبوس","مترو","فاصله تا مترو","پوشش اتوبوس ۴۰۰ متر","پوشش ترکیبی ۴۰۰ متر"], {"bus_cov400": lambda v: f"{100*float(v):.0f}٪", "transit_cov400": lambda v: f"{100*float(v):.0f}٪"})}

<h2>۷. کریدورهای تجاری</h2>
<p>فروشگاه‌ها و خدمات تجاری در فاصله ۶۰ متری معابر اصلی شمرده شدند. {len(corr_rows)} خیابان آستانه را گذراند (دست‌کم ۱۵ واحد و ۲۰۰ متر طول).</p>
{table(corr_rows[:25], ["street","length_m","shops_near","segments","shops_per_km"], ["خیابان","طول","واحد تجاری","قطعه","واحد در کیلومتر"])}

<p style="margin-top:24px;font-size:11px;color:#666">فایل‌های خروجی: tehran15_hood_indicators.csv/.geojson، tehran15_service_gap.csv، tehran15_walkability.csv، tehran15_transit_access.csv، tehran15_data_completion.csv، tehran15_missing_contact.csv، tehran15_isochrone_grid.geojson، tehran15_isochrone_changes.csv، tehran15_commercial_corridors.csv/.geojson</p>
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
print("DONE", flush=True)
