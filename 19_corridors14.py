"""Find commercial corridors: clusters of shops and food places along main streets.

A corridor is a named street with at least 10 retail or food places within 45 m
of its centre line inside District 14. Density is places per kilometre of the
street inside the district. A second table lists 250 m grid cells with the
highest number of commercial places, for clusters that cross streets.

Output:
  out14/region14_corridors.csv          one row per named street
  out14/region14_corridor_hotspots.csv  dense 250 m cells
  out14/corridors14.json                totals and top corridors
"""
import csv
import json
import math
import os
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict

from shapely.geometry import LineString, Point, shape
from shapely.ops import transform

BASE = os.path.dirname(os.path.abspath(__file__))
D14 = os.path.join(BASE, "data14")
OUT = os.path.join(BASE, "out14")
TILES = os.path.join(D14, "tiles")
M_LAT = 111320.0
M_LON = 111320.0 * math.cos(math.radians(35.665))
NEAR_M = 45.0
CELL_M = 250.0

poly = shape(json.load(open(os.path.join(D14, "boundary_14.geojson")))["geometry"])
pm = transform(lambda x, y, z=None: (x * M_LON, y * M_LAT), poly)

nodes, ways = {}, {}
for fn in sorted(os.listdir(TILES)):
    if not fn.endswith(".osm"):
        continue
    for _ev, el in ET.iterparse(os.path.join(TILES, fn), events=("end",)):
        if el.tag == "node":
            nodes[el.get("id")] = (float(el.get("lat")), float(el.get("lon")))
            el.clear()
        elif el.tag == "way":
            ways[el.get("id")] = ([n.get("ref") for n in el.findall("nd")],
                                  {c.get("k"): c.get("v") for c in el.findall("tag")})
            el.clear()

MAIN = {"trunk", "primary", "secondary", "tertiary", "trunk_link", "primary_link",
        "secondary_link", "tertiary_link", "unclassified"}
MIN_SHOPS = 6
roads = []
for wid, (nds, t) in ways.items():
    hw = t.get("highway")
    if hw not in MAIN or not t.get("name"):
        continue
    pts = [(nodes[r][1], nodes[r][0]) for r in nds if r in nodes]
    if len(pts) < 2:
        continue
    line = LineString(pts)
    if not line.intersects(poly):
        continue
    g = line.intersection(poly)
    if g.is_empty:
        continue
    gm = transform(lambda x, y, z=None: (x * M_LON, y * M_LAT), g)
    roads.append({"name": t["name"], "highway": hw, "geom": gm, "length_m": gm.length})
print("main road ways:", len(roads), flush=True)

places = list(csv.DictReader(open(os.path.join(OUT, "region14_pois.csv"),
                                  encoding="utf-8-sig")))
COMMERCIAL = {"خرید و تجارت", "خوراک و نوشیدنی"}
shops = []
for r in places:
    if r["group"] in COMMERCIAL:
        lon, lat = float(r["lon"]), float(r["lat"])
        shops.append({"id": r["osm_id"], "name": r["name"], "cat": r["category"],
                      "group": r["group"], "mahalle": r["mahalle"],
                      "x": lon * M_LON, "y": lat * M_LAT,
                      "lon": lon, "lat": lat})
print("commercial places:", len(shops), flush=True)

by_street = defaultdict(lambda: {"length": 0.0, "shops": set(), "cats": Counter(),
                                 "highways": Counter(), "mahalle": Counter()})
for s in shops:
    for rd in roads:
        if rd["geom"].distance(Point(s["x"], s["y"])) <= NEAR_M:
            b = by_street[rd["name"]]
            b["shops"].add(s["id"])
            b["cats"][s["cat"]] += 1
            b["highways"][rd["highway"]] += 1
            b["mahalle"][s["mahalle"]] += 1
for name, b in by_street.items():
    b["length"] = sum(rd["length_m"] for rd in roads if rd["name"] == name)

rows = []
for name, b in by_street.items():
    n = len(b["shops"])
    if n < 10 or b["length"] <= 0:
        continue
    km = b["length"] / 1000
    rows.append({"street": name, "length_km": round(km, 2), "shops": n,
                 "shops_per_km": round(n / km, 1),
                 "food": sum(v for k, v in b["cats"].items()
                             if k in {"restaurant", "fast_food", "cafe", "food_court"}),
                 "road_class": b["highways"].most_common(1)[0][0],
                 "mahalle": b["mahalle"].most_common(1)[0][0],
                 "top_categories": "، ".join(k for k, _v in b["cats"].most_common(3))})
rows.sort(key=lambda r: (-r["shops"], -r["shops_per_km"]))
tot = sum(r["shops"] for r in rows)
uniq = set()
for s in shops:
    for rd in roads:
        if rd["geom"].distance(Point(s["x"], s["y"])) <= NEAR_M:
            uniq.add(s["id"])
            break
shared = len(uniq)
for r in rows:
    r["share_pct"] = round(r["shops"] / shared * 100, 1) if shared else 0
with open(os.path.join(OUT, "region14_corridors.csv"), "w", newline="",
          encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
    w.writeheader()
    w.writerows(rows)

cells = defaultdict(lambda: {"n": 0, "cats": Counter(), "mahalle": Counter(),
                             "streets": Counter(), "x": 0.0, "y": 0.0})
for s in shops:
    key = (int(s["x"] // CELL_M), int(s["y"] // CELL_M))
    c = cells[key]
    c["n"] += 1
    c["cats"][s["cat"]] += 1
    c["mahalle"][s["mahalle"]] += 1
    c["x"] += s["x"] / 1.0
    c["y"] += s["y"] / 1.0
hot = []
for (ix, iy), c in cells.items():
    if c["n"] < MIN_SHOPS:
        continue
    cx, cy = c["x"] / c["n"], c["y"] / c["n"]
    if not pm.contains(Point(cx, cy)):
        continue
    hot.append({"cell": f"{ix}_{iy}", "shops": c["n"],
                "lat": round(cy / M_LAT, 6), "lon": round(cx / M_LON, 6),
                "mahalle": c["mahalle"].most_common(1)[0][0],
                "top_categories": "، ".join(k for k, _v in c["cats"].most_common(3))})
hot.sort(key=lambda r: -r["shops"])
with open(os.path.join(OUT, "region14_corridor_hotspots.csv"), "w", newline="",
          encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=list(hot[0].keys()))
    w.writeheader()
    w.writerows(hot[:40])

summary = {
    "commercial_places": len(shops),
    "retail": sum(1 for s in shops if s["group"] == "خرید و تجارت"),
    "food": sum(1 for s in shops if s["group"] == "خوراک و نوشیدنی"),
    "main_road_km": round(sum(r["length_m"] for r in roads) / 1000, 1),
    "corridors": len(rows),
    "corridor_shops": shared,
    "corridor_share_pct": round(shared / len(shops) * 100, 1),
    "hotspot_cells": len(hot),
    "hotspot_min_shops": MIN_SHOPS,
    "top_corridors": rows[:8],
    "top_hotspots": hot[:5],
}
json.dump(summary, open(os.path.join(OUT, "corridors14.json"), "w"),
          ensure_ascii=False, indent=1)
print("corridors", len(rows), "shops", tot, "share", summary["corridor_share_pct"])
for r in rows[:10]:
    print(f"{r['street']:28} {r['shops']:4} {r['shops_per_km']:6.1f}/km {r['mahalle']}")
