"""Measure how complete the building and address layers are for District 14.

Compares the raw OSM ways with the published building layer to show where the
shortage comes from: missing OSM data or the boundary clipping method.

Output:
  out14/coverage14.json                 all counts and ratios
  out14/region14_coverage_mahalle.csv   buildings, footprint and addresses per mahalle
"""
import csv
import json
import math
import os
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict

from shapely.geometry import Point, Polygon, shape

BASE = os.path.dirname(os.path.abspath(__file__))
D14 = os.path.join(BASE, "data14")
OUT = os.path.join(BASE, "out14")
TILES = os.path.join(D14, "tiles")

M_LAT = 111320.0
M_LON = 111320.0 * math.cos(math.radians(35.665))

bd = json.load(open(os.path.join(D14, "boundary_14.geojson")))
poly = shape(bd["geometry"])
boundary_km2 = poly.area * M_LAT * M_LON / 1e6

admin = []
for f in json.load(open(os.path.join(OUT, "region14_mahalleh.geojson")))["features"]:
    p = f["properties"]
    if p["level"] == "11":
        admin.append({"name": p["name"], "geom": shape(f["geometry"])})

nodes, ways = {}, {}
for fn in sorted(os.listdir(TILES)):
    if not fn.endswith(".osm"):
        continue
    for _ev, el in ET.iterparse(os.path.join(TILES, fn), events=("end",)):
        if el.tag == "node":
            nodes[el.get("id")] = (float(el.get("lon")), float(el.get("lat")),
                                   {c.get("k"): c.get("v") for c in el.findall("tag")})
            el.clear()
        elif el.tag == "way":
            ways[el.get("id")] = ([n.get("ref") for n in el.findall("nd")],
                                  {c.get("k"): c.get("v") for c in el.findall("tag")})
            el.clear()
print("tiles loaded: nodes", len(nodes), "ways", len(ways), flush=True)

MINX, MINY, MAXX, MAXY = poly.bounds


def near(lon, lat):
    return MINX - 0.01 <= lon <= MAXX + 0.01 and MINY - 0.01 <= lat <= MAXY + 0.01


def area_m2(g):
    return g.area * M_LAT * M_LON


stats = Counter()
buildings = []
parts = 0
addr_nodes, addr_ways = 0, 0

for nid, (lon, lat, t) in nodes.items():
    if not near(lon, lat):
        continue
    if t.get("building"):
        stats["building_nodes_in_bbox"] += 1
    if t.get("addr:housenumber"):
        stats["addr_nodes_in_bbox"] += 1
        if poly.contains(Point(lon, lat)):
            addr_nodes += 1

for wid, (nds, t) in ways.items():
    pts = [nodes[r][:2] for r in nds if r in nodes]
    if len(pts) < 3 or not any(near(p[0], p[1]) for p in pts):
        continue
    if t.get("building:part"):
        parts += 1
    if not t.get("building"):
        if t.get("addr:housenumber"):
            stats["addr_ways_in_bbox"] += 1
            c = Point(sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
            if poly.contains(c):
                addr_ways += 1
        continue
    stats["building_ways_in_bbox"] += 1
    closed = pts[0] == pts[-1]
    g = Polygon(pts) if closed else None
    if g is not None and not g.is_valid:
        g = g.buffer(0)
    if g is not None and g.geom_type != "Polygon":
        g = Polygon(g.geoms[0].exterior) if g.geom_type == "MultiPolygon" else None
    centroid = Point(sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
    cin = poly.contains(centroid)
    any_in = any(poly.contains(Point(p[0], p[1])) for p in pts)
    inter = g is not None and g.intersects(poly)
    if cin:
        stats["centroid_inside"] += 1
    elif any_in or inter:
        stats["centroid_outside_but_clipped"] += 1
    if not (cin or any_in or inter):
        stats["outside_district"] += 1
        continue
    if g is None:
        stats["not_closed_footprint"] += 1
        continue
    try:
        clip = g.intersection(poly)
    except Exception:  # noqa: BLE001
        clip = None
    if clip is None or clip.is_empty:
        continue
    a = area_m2(clip)
    if a < 4:
        continue
    buildings.append({"osm_id": "way/" + wid, "lat": centroid.y, "lon": centroid.x,
                      "area_m2": a, "levels": t.get("building:levels", ""),
                      "building": t.get("building", ""), "name": t.get("name", "")})

print("building footprints kept:", len(buildings), flush=True)

published = list(csv.DictReader(open(os.path.join(OUT, "region14_buildings_all.csv"),
                                     encoding="utf-8-sig")))
footprint_m2 = sum(b["area_m2"] for b in buildings)
published_m2 = sum(float(b["area_m2"]) for b in published if b["area_m2"])

per = defaultdict(lambda: {"buildings": 0, "area_m2": 0.0, "addresses": 0,
                           "residential_landuse_m2": 0.0, "area_km2": 0.0})
for a in admin:
    per[a["name"]]["area_km2"] = a["geom"].area * M_LAT * M_LON / 1e6

for b in buildings:
    p = Point(b["lon"], b["lat"])
    for a in admin:
        if a["geom"].contains(p):
            per[a["name"]]["buildings"] += 1
            per[a["name"]]["area_m2"] += b["area_m2"]
            break

addr = list(csv.DictReader(open(os.path.join(OUT, "region14_addresses.csv"),
                                encoding="utf-8-sig")))
for r in addr:
    p = Point(float(r["lon"]), float(r["lat"]))
    for a in admin:
        if a["geom"].contains(p):
            per[a["name"]]["addresses"] += 1
            break

lu = list(csv.DictReader(open(os.path.join(OUT, "region14_landuse.csv"),
                              encoding="utf-8-sig")))
for r in lu:
    if r["type"] != "residential":
        continue
    p = Point(float(r["lon"]), float(r["lat"]))
    for a in admin:
        if a["geom"].contains(p):
            per[a["name"]]["residential_landuse_m2"] += float(r["area_m2"])
            break

rows = []
for name, v in per.items():
    rows.append({"mahalle": name, "area_km2": round(v["area_km2"], 3),
                 "buildings": v["buildings"],
                 "building_area_m2": round(v["area_m2"]),
                 "footprint_pct": round(v["area_m2"] / (v["area_km2"] * 1e6) * 100, 1)
                 if v["area_km2"] else 0,
                 "buildings_per_km2": round(v["buildings"] / v["area_km2"])
                 if v["area_km2"] else 0,
                 "addresses": v["addresses"],
                 "residential_landuse_m2": round(v["residential_landuse_m2"])})
rows.sort(key=lambda r: -r["buildings"])
with open(os.path.join(OUT, "region14_coverage_mahalle.csv"), "w", newline="",
          encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
    w.writeheader()
    w.writerows(rows)

report = {
    "district_km2": round(boundary_km2, 2),
    "building_ways_in_bbox": stats["building_ways_in_bbox"],
    "building_footprints_kept": len(buildings),
    "building_ways_centroid_inside": stats["centroid_inside"],
    "building_ways_recovered_by_clipping": stats["centroid_outside_but_clipped"],
    "building_ways_outside_district": stats["outside_district"],
    "building_ways_not_closed": stats["not_closed_footprint"],
    "building_parts": parts,
    "building_nodes": stats["building_nodes_in_bbox"],
    "published_buildings": len(published),
    "published_area_m2": round(published_m2),
    "raw_area_m2": round(footprint_m2),
    "footprint_share_pct": round(footprint_m2 / (boundary_km2 * 1e6) * 100, 2),
    "buildings_per_km2": round(len(buildings) / boundary_km2),
    "named_buildings": sum(1 for b in buildings if b["name"]),
    "with_levels": sum(1 for b in buildings if b["levels"]),
    "addresses": len(addr),
    "addresses_ways_in_bbox": stats["addr_ways_in_bbox"],
    "addresses_from_ways_inside": addr_ways,
    "addresses_from_nodes_inside": addr_nodes,
}
json.dump(report, open(os.path.join(OUT, "coverage14.json"), "w"),
          ensure_ascii=False, indent=1)
print(json.dumps(report, ensure_ascii=False, indent=1))
