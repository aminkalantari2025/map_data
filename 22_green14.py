"""Green space per person for District 14.

Uses OSM green polygons (parks, grass, trees, gardens, playgrounds). For each
official mahalle it reports green area, square metres per person and the share
of people who live within 300 m (about a 5-minute walk) of a green polygon.
Compares with the common standard of 8 to 12 m2 per person.

Output:
  out14/region14_green.csv   one row per official mahalle
  out14/green14.json         district totals and comparison
"""
import csv
import json
import math
import os

from shapely.geometry import Point, shape
from shapely.ops import transform, unary_union

BASE = os.path.dirname(os.path.abspath(__file__))
D14 = os.path.join(BASE, "data14")
OUT = os.path.join(BASE, "out14")
M_LAT = 111320.0
M_LON = 111320.0 * math.cos(math.radians(35.665))
STANDARD_LOW, STANDARD_HIGH = 8, 12
WALK_M = 300

bd = shape(json.load(open(os.path.join(D14, "boundary_14.geojson")))["geometry"])
bdf = json.load(open(os.path.join(D14, "boundary_14.geojson")))
off = []
for f in json.load(open(os.path.join(D14, "official_mahalle14.geojson")))["features"]:
    p = f["properties"]
    g = shape(f["geometry"]).intersection(bd)
    if not g.is_empty:
        off.append({"name": p["name"], "population": p["population"] or 0, "geom": g})

GREEN_LU = {"park", "grass", "forest", "recreation_ground", "garden", "meadow",
            "village_green", "playground", "shrubbery"}
GREEN_NAT = {"wood", "scrub", "grassland", "heath"}
GREEN_LEISURE = {"park", "garden", "playground"}

# green polygons come from the GeoJSON, not the CSV, to get the real shape
gj = json.load(open(os.path.join(OUT, "region14_landuse.geojson")))
polys = []
for f in gj["features"]:
    p = f["properties"]
    if (p.get("type") in GREEN_LU or p.get("natural") in GREEN_NAT
            or p.get("leisure") in GREEN_LEISURE):
        g = shape(f["geometry"]).intersection(bd)
        if not g.is_empty and g.area > 0:
            polys.append(g)
green_union = unary_union(polys) if polys else None
green_area = green_union.area * M_LAT * M_LON / 1e6 if green_union else 0
print("green polygons", len(polys), "area km2", round(green_area, 3), flush=True)

green_m = transform(lambda x, y, z=None: (x * M_LON, y * M_LAT), green_union) \
    if green_union else None
buffers = green_m.buffer(WALK_M) if green_m else None

rows = []
for o in off:
    g = o["geom"]
    a = (green_union.intersection(g).area * M_LAT * M_LON / 1e6) if green_union else 0
    gm = transform(lambda x, y, z=None: (x * M_LON, y * M_LAT), g)
    inside = gm.intersection(buffers).area / gm.area * 100 if buffers is not None and gm.area else 0
    rows.append({
        "mahalle": o["name"], "area_km2": round(g.area * M_LAT * M_LON / 1e6, 3),
        "population": o["population"],
        "green_km2": round(a, 3),
        "green_share_pct": round(a / (g.area * M_LAT * M_LON / 1e6) * 100, 1),
        "green_m2_per_person": round(a * 1e6 / o["population"], 1) if o["population"] else "",
        "people_within_300m_pct": round(inside),
        "meets_standard": ("بله" if a * 1e6 / o["population"] >= STANDARD_LOW else "خیر")
        if o["population"] else "",
    })
rows.sort(key=lambda r: -(r["green_m2_per_person"] or 0))
with open(os.path.join(OUT, "region14_green.csv"), "w", newline="",
          encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
    w.writeheader()
    w.writerows(rows)

pop = sum(o["population"] for o in off)
summary = {
    "official_mahalle": len(rows),
    "population": pop,
    "green_polygons": len(polys),
    "green_km2": round(green_area, 3),
    "green_share_pct": round(green_area / 21.96 * 100, 1),
    "green_m2_per_person": round(green_area * 1e6 / pop, 1),
    "standard_m2_per_person": [STANDARD_LOW, STANDARD_HIGH],
    "mahalle_below_standard": [r["mahalle"] for r in rows if r["meets_standard"] == "خیر"],
    "people_within_300m_pct": round(
        sum((r["people_within_300m_pct"] / 100) * r["population"] for r in rows)
        / pop * 100),
    "best": rows[:5],
    "worst": rows[-5:],
}
json.dump(summary, open(os.path.join(OUT, "green14.json"), "w"),
          ensure_ascii=False, indent=1)
print(json.dumps({k: v for k, v in summary.items() if k not in ("best", "worst")},
                 ensure_ascii=False, indent=1))
