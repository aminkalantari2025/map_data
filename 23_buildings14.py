"""Complete the building layer for District 14 with satellite-mapped footprints.

OSM maps only 4.5% of the district. Microsoft GlobalMLBuildingFootprints covers
the whole city from satellite imagery, so it fills the gap. This script:

1. rebuilds the OSM building polygons from the cached tiles (with levels),
2. reads the Microsoft footprints for the quadkey that covers the district,
3. keeps a Microsoft footprint only when no OSM building already covers it,
4. writes the merged layer and a quality report.

Source: Microsoft GlobalMLBuildingFootprints, region Iran, quadkey 123003003,
release 2026-02-03 (ODbL). Cached in data14/buildings/.

Output:
  out14/region14_buildings_merged.csv   one row per building with source
  out14/buildings14.json                counts, coverage and weight comparison
"""
import csv
import gzip
import json
import math
import os
import xml.etree.ElementTree as ET
from collections import defaultdict

from shapely.geometry import Point, Polygon, shape
from shapely.strtree import STRtree

BASE = os.path.dirname(os.path.abspath(__file__))
D14 = os.path.join(BASE, "data14")
OUT = os.path.join(BASE, "out14")
TILES = os.path.join(D14, "tiles")
MS_GZ = os.path.join(D14, "buildings", "ms_123003003.csv.gz")
M_LAT = 111320.0
M_LON = 111320.0 * math.cos(math.radians(35.665))
OVERLAP_SKIP = 0.5

bd = shape(json.load(open(os.path.join(D14, "boundary_14.geojson")))["geometry"])
off = []
for f in json.load(open(os.path.join(D14, "official_mahalle14.geojson")))["features"]:
    p = f["properties"]
    g = shape(f["geometry"]).intersection(bd)
    if not g.is_empty:
        off.append({"name": p["name"], "population": p["population"] or 0, "geom": g,
                    "area_km2": g.area * M_LAT * M_LON / 1e6})
district_km2 = bd.area * M_LAT * M_LON / 1e6

# ---------- 1. OSM buildings ----------
nodes, ways = {}, {}
for fn in sorted(os.listdir(TILES)):
    if not fn.endswith(".osm"):
        continue
    for _ev, el in ET.iterparse(os.path.join(TILES, fn), events=("end",)):
        if el.tag == "node":
            nodes[el.get("id")] = (float(el.get("lon")), float(el.get("lat")))
            el.clear()
        elif el.tag == "way":
            ways[el.get("id")] = ([n.get("ref") for n in el.findall("nd")],
                                  {c.get("k"): c.get("v") for c in el.findall("tag")})
            el.clear()
print("tiles loaded: nodes", len(nodes), "ways", len(ways), flush=True)

osm = []
for wid, (nds, t) in ways.items():
    if not t.get("building"):
        continue
    pts = [nodes[r] for r in nds if r in nodes]
    if len(pts) < 3 or pts[0] != pts[-1]:
        continue
    g = Polygon(pts)
    if not g.is_valid:
        g = g.buffer(0)
    if g.is_empty:
        continue
    inter = g.intersection(bd)
    if inter.is_empty:
        continue
    a = inter.area * M_LAT * M_LON
    if a < 4:
        continue
    c = inter.centroid
    osm.append({"geom": g if g.geom_type == "Polygon" else g.buffer(0),
                "clip_area": a, "lat": c.y, "lon": c.x,
                "levels": t.get("building:levels", ""), "building": t.get("building", ""),
                "name": t.get("name", ""), "osm_id": "way/" + wid})
print("OSM buildings", len(osm), flush=True)
osm_area_total = sum(b["clip_area"] for b in osm) / 1e6

# ---------- 2. Microsoft footprints ----------
tree = STRtree([b["geom"] for b in osm]) if osm else None
mnx, mny, mxx, mxy = bd.bounds
ms, ms_total_seen = [], 0
with gzip.open(MS_GZ, "rt", encoding="utf-8") as f:
    for line in f:
        # cheap bbox prefilter: every footprint in the district has these digits
        if "35.6" not in line and "35.7" not in line:
            continue
        if "51.4" not in line and "51.5" not in line:
            continue
        ms_total_seen += 1
        try:
            feat = json.loads(line)
            geo = feat["geometry"]
        except (ValueError, KeyError):
            continue
        rings = geo["coordinates"]
        polys = [rings] if geo["type"] == "Polygon" else rings
        best = 0.0
        best_g = None
        for ring in polys:
            g = Polygon(ring[0])
            if not g.is_valid:
                g = g.buffer(0)
            if g.is_empty:
                continue
            inter = g.intersection(bd)
            if inter.is_empty:
                continue
            a = inter.area * M_LAT * M_LON
            if a > best:
                best, best_g = a, inter
        if best_g is None:
            continue
        # skip when an OSM building already covers this footprint
        if tree is not None:
            dup = False
            for i in tree.query(best_g):
                ob = osm[i]["geom"]
                ia = ob.intersection(best_g).area
                if ia > 0 and ia / min(ob.area, best_g.area) > OVERLAP_SKIP:
                    dup = True
                    break
            if dup:
                continue
        else:
            dup = False
        c = best_g.centroid
        ms.append({"geom": best_g, "clip_area": best, "lat": c.y, "lon": c.x,
                   "levels": "", "building": "yes", "name": "",
                   "osm_id": "ms/" + str(feat["properties"].get("confidence", ""))[:6],
                   "confidence": feat["properties"].get("confidence", "")})
print("MS candidates in bbox", ms_total_seen, "kept", len(ms), flush=True)

rows = []
for b in osm:
    rows.append({"source": "OSM", "id": b["osm_id"], "lat": round(b["lat"], 7),
                 "lon": round(b["lon"], 7), "area_m2": round(b["clip_area"], 1),
                 "levels": b["levels"], "building": b["building"], "name": b["name"],
                 "confidence": ""})
for b in ms:
    rows.append({"source": "Microsoft", "id": b["osm_id"], "lat": round(b["lat"], 7),
                 "lon": round(b["lon"], 7), "area_m2": round(b["clip_area"], 1),
                 "levels": "", "building": "yes", "name": "",
                 "confidence": round(float(b["confidence"]), 3) if b["confidence"] != "" else ""})
with open(os.path.join(OUT, "region14_buildings_merged.csv"), "w", newline="",
          encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
    w.writeheader()
    w.writerows(rows)

# ---------- 3. coverage, levels and population weight ----------
foot_total = sum(r["area_m2"] for r in rows) / 1e6
known = [float(r["levels"]) for r in rows if r["levels"]]
known = [k for k in known if k >= 1]
median_levels = sorted(known)[len(known) // 2] if known else 2.0

weight = defaultdict(lambda: {"area": 0.0, "footprint": 0.0, "floor": 0.0})
for o in off:
    for r in rows:
        if not o["geom"].contains(Point(r["lon"], r["lat"])):
            continue
        lv = float(r["levels"]) if r["levels"] else median_levels
        weight[o["name"]]["footprint"] += r["area_m2"]
        weight[o["name"]]["floor"] += r["area_m2"] * lv
    weight[o["name"]]["area"] = o["geom"].area

pop_by_area, pop_by_foot, pop_by_floor = {}, {}, {}
for metric, store in (("area", pop_by_area), ("footprint", pop_by_foot),
                      ("floor", pop_by_floor)):
    tot = sum(weight[o["name"]][metric] for o in off) or 1
    for o in off:
        store[o["name"]] = o["population"] * weight[o["name"]][metric] / tot
compare = []
for o in off:
    a = pop_by_area[o["name"]]
    f = pop_by_floor[o["name"]]
    compare.append({"mahalle": o["name"], "area_weight": round(a),
                    "floor_weight": round(f),
                    "difference_pct": round(abs(f - a) / a * 100) if a else 0})
compare.sort(key=lambda r: -r["difference_pct"])

report = {
    "district_km2": round(district_km2, 2),
    "osm_buildings": len(osm),
    "osm_footprint_km2": round(osm_area_total, 3),
    "osm_footprint_pct": round(osm_area_total / district_km2 * 100, 1),
    "microsoft_buildings_added": len(ms),
    "merged_buildings": len(rows),
    "merged_footprint_km2": round(foot_total, 3),
    "merged_footprint_pct": round(foot_total / district_km2 * 100, 1),
    "gain_factor_footprint": round(foot_total / osm_area_total, 1) if osm_area_total else None,
    "levels_known_pct": round(len(known) / len(rows) * 100, 1),
    "median_levels_osm": median_levels,
    "buildings_per_km2": round(len(rows) / district_km2),
    "population_weight_comparison": {
        "max_percent_difference_vs_area": compare[0]["difference_pct"] if compare else 0,
        "mahalle_over_3000_people_difference": sum(
            1 for c in compare if abs(c["floor_weight"] - c["area_weight"]) > 3000),
        "examples": compare[:8],
    },
    "source": "Microsoft GlobalMLBuildingFootprints 2026-02-03 + OpenStreetMap",
}
json.dump(report, open(os.path.join(OUT, "buildings14.json"), "w"),
          ensure_ascii=False, indent=1)
print(json.dumps(report, ensure_ascii=False, indent=1))
