"""Building and land-use density per official mahalle: the real capacity.

For each of the 21 official mahalles it reports building count, footprint,
floor area, floor area ratio (FAR), land-use mix and floor area per person.

Uses the merged building layer from 23_buildings14.py: OSM footprints plus
Microsoft satellite footprints, so 27% of the district is covered instead of
4.5%. Levels are tagged on 2% of the merged buildings, so FAR is given as a
range: `far_low` assumes 2 floors for untagged buildings, `far_est` uses the
median tagged level (5 floors).

Output:
  out14/region14_density.csv   one row per official mahalle
  out14/density14.json         district totals and limits
"""
import csv
import json
import math
import os
from collections import defaultdict

from shapely.geometry import Point, shape

BASE = os.path.dirname(os.path.abspath(__file__))
D14 = os.path.join(BASE, "data14")
OUT = os.path.join(BASE, "out14")
M_LAT = 111320.0
M_LON = 111320.0 * math.cos(math.radians(35.665))
LOW_LEVELS = 2.0

bd = shape(json.load(open(os.path.join(D14, "boundary_14.geojson")))["geometry"])
off = []
for f in json.load(open(os.path.join(D14, "official_mahalle14.geojson")))["features"]:
    p = f["properties"]
    g = shape(f["geometry"]).intersection(bd)
    if not g.is_empty:
        off.append({"name": p["name"], "population": p["population"] or 0,
                    "geom": g, "area_km2": g.area * M_LAT * M_LON / 1e6})

buildings = list(csv.DictReader(open(os.path.join(OUT, "region14_buildings_merged.csv"),
                                    encoding="utf-8-sig")))
_known = sorted(float(b["levels"]) for b in buildings
                if b["levels"] and float(b["levels"]) >= 1)
ASSUMED_LEVELS = _known[len(_known) // 2] if _known else 2.0
landuse = list(csv.DictReader(open(os.path.join(OUT, "region14_landuse.csv"),
                                   encoding="utf-8-sig")))

GROUPS = {
    "residential": {"residential"},
    "commercial": {"commercial", "retail"},
    "industrial": {"industrial", "port"},
    "green": {"park", "grass", "forest", "recreation_ground", "garden", "meadow",
              "village_green", "playground", "pitch", "sports_centre"},
    "military": {"military"},
}
LANDUSE_TYPES = {"residential", "commercial", "retail", "industrial", "port",
                 "park", "grass", "forest", "recreation_ground", "garden", "meadow",
                 "village_green", "playground", "pitch", "sports_centre", "military",
                 "religious", "education", "cemetery", "quarry", "landfill"}

rows = []
for o in off:
    g = o["geom"]
    bb = [b for b in buildings if g.contains(Point(float(b["lon"]), float(b["lat"])))]
    foot = sum(float(b["area_m2"] or 0) for b in bb) / 1e6
    floor_low = 0.0
    floor_est = 0.0
    known = 0
    for b in bb:
        a = float(b["area_m2"] or 0)
        try:
            lv = float(b["levels"])
        except (TypeError, ValueError):
            lv = None
        floor_low += a * (lv if lv and lv >= 1 else LOW_LEVELS) / 1e6
        if lv and lv >= 1:
            floor_est += a * lv / 1e6
            known += 1
        else:
            floor_est += a * ASSUMED_LEVELS / 1e6
    lu_area = defaultdict(float)
    for r in landuse:
        t = r["type"]
        if t not in LANDUSE_TYPES:
            continue
        if g.contains(Point(float(r["lon"]), float(r["lat"]))):
            lu_area[t] += float(r["area_m2"] or 0) / 1e6
    group_area = {k: sum(lu_area[t] for t in v) for k, v in GROUPS.items()}
    pop = o["population"]
    rows.append({
        "mahalle": o["name"], "area_km2": round(o["area_km2"], 3),
        "population": pop,
        "buildings": len(bb),
        "buildings_per_km2": round(len(bb) / o["area_km2"]),
        "footprint_km2": round(foot, 3),
        "footprint_pct": round(foot / o["area_km2"] * 100, 1),
        "floor_km2_low": round(floor_low, 3),
        "floor_km2_est": round(floor_est, 3),
        "far_low": round(floor_low / o["area_km2"], 2),
        "far_est": round(floor_est / o["area_km2"], 2),
        "levels_known_pct": round(known / len(bb) * 100) if bb else 0,
        "floor_per_person_m2": round(floor_est * 1e6 / pop) if pop else "",
        "floor_per_person_m2_low": round(floor_low * 1e6 / pop) if pop else "",
        "residential_km2": round(group_area["residential"], 3),
        "commercial_km2": round(group_area["commercial"], 3),
        "industrial_km2": round(group_area["industrial"], 3),
        "green_km2": round(group_area["green"], 3),
        "military_km2": round(group_area["military"], 3),
    })

rows.sort(key=lambda r: -r["buildings"])
with open(os.path.join(OUT, "region14_density.csv"), "w", newline="",
          encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
    w.writeheader()
    w.writerows(rows)

tot_area = sum(o["area_km2"] for o in off)
tot_foot = sum(r["footprint_km2"] for r in rows)
tot_floor = sum(r["floor_km2_est"] for r in rows)
summary = {
    "official_mahalle": len(rows),
    "area_km2": round(tot_area, 2),
    "buildings": sum(r["buildings"] for r in rows),
    "footprint_km2": round(tot_foot, 2),
    "footprint_pct": round(tot_foot / tot_area * 100, 1),
    "floor_km2_est": round(tot_floor, 2),
    "far_est": round(tot_floor / tot_area, 2),
    "assumed_levels_for_missing": ASSUMED_LEVELS,
    "low_levels_for_range": LOW_LEVELS,
    "building_source": "Microsoft GlobalMLBuildingFootprints + OpenStreetMap",
    "far_range": [round(sum(r["floor_km2_low"] for r in rows) / tot_area, 2),
                  round(tot_floor / tot_area, 2)],
    "levels_known_pct": round(sum(r["levels_known_pct"] * r["buildings"] for r in rows)
                              / max(1, sum(r["buildings"] for r in rows))),
    "floor_per_person_m2_avg": round(tot_floor * 1e6 / 489101),
    "floor_per_person_m2_range": [round(sum(r["floor_km2_low"] for r in rows) * 1e6 / 489101),
                                  round(tot_floor * 1e6 / 489101)],
    "densest": rows[:5],
    "caveat": "طبقه فقط برای بخش کمی از بناها ثبت شده؛ FAR یک بازه است، نه عدد قطعی.",
}
json.dump(summary, open(os.path.join(OUT, "density14.json"), "w"),
          ensure_ascii=False, indent=1)
print(json.dumps({k: v for k, v in summary.items() if k != "densest"},
                 ensure_ascii=False, indent=1))
for r in rows[:6]:
    print(r["mahalle"], r["buildings"], r["far_est"], r["footprint_pct"])
