"""15-minute access analysis for every mahalle of District 14.

For each mahalle and six service classes it reports how many facilities are
inside the mahalle, the distance from the mahalle centre to the nearest one,
and the share of the mahalle area within 1,200 m (about a 15-minute walk).

Population per mahalle is not in the source data. The district total from the
2016 census (515,795) is used only for district-level per-capita numbers.

Output:
  out14/region14_access.csv    one row per mahalle, wide format
  out14/region14_access.json   district totals, per-capita, weakest mahalles
"""
import csv
import json
import math
import os
from collections import defaultdict

from shapely.geometry import Point, shape
from shapely.ops import transform, unary_union

BASE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(BASE, "out14")

M_LAT = 111320.0
M_LON = 111320.0 * math.cos(math.radians(35.665))
LAT0, LON0 = 35.66, 51.48
WALK_M = 1200
POP_2016 = 515795

CLASSES = {
    "edu": ("آموزش", {"school", "kindergarten", "college", "university", "library",
                      "language_school", "driving_school", "music_school"}),
    "health": ("سلامت", {"pharmacy", "clinic", "hospital", "dentist", "doctors",
                         "laboratory", "nursing_home"}),
    "green": ("فضای سبز", {"park", "garden", "playground", "pitch"}),
    "daily": ("خرید روزانه", {"supermarket", "bakery", "greengrocer", "convenience",
                             "butcher", "marketplace"}),
    "safety": ("اداری و ایمنی", {"bank", "atm", "post_office", "police", "fire_station",
                                 "townhall", "government", "courthouse"}),
}
CLASSES["transit"] = ("حمل‌ونقل عمومی", set())


def project(lon, lat):
    return ((lon - LON0) * M_LON, (lat - LAT0) * M_LAT)


def dist_m(a, b):
    R = 6371008.8
    p1, p2 = math.radians(a[1]), math.radians(b[1])
    dp = p2 - p1
    dl = math.radians(b[0] - a[0])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))


places = list(csv.DictReader(open(os.path.join(OUT, "region14_pois.csv"),
                                  encoding="utf-8-sig")))
pop_rows = list(csv.DictReader(open(os.path.join(OUT, "region14_population.csv"),
                                   encoding="utf-8-sig")))
population = {r["mahalle"]: (int(r["population"]) if r["population"] else None)
              for r in pop_rows}
density = {r["mahalle"]: (int(r["pop_density_km2"]) if r["pop_density_km2"] else None)
           for r in pop_rows}
bd_shape = shape(json.load(open(os.path.join(BASE, "data14", "boundary_14.geojson")))["geometry"])
official = []
for f in json.load(open(os.path.join(BASE, "data14", "official_mahalle14.geojson")))["features"]:
    p = f["properties"]
    g = shape(f["geometry"]).intersection(bd_shape)
    if not g.is_empty:
        official.append({"name": p["name"], "population": p["population"] or 0,
                         "geom": g, "area_km2": g.area * M_LAT * M_LON / 1e6})
stops = list(csv.DictReader(open(os.path.join(OUT, "region14_transit_stops.csv"),
                                 encoding="utf-8-sig")))

points = defaultdict(list)   # class -> [(lon, lat)]
for r in places:
    for key, (_label, cats) in CLASSES.items():
        if r["category_raw"] in cats:
            points[key].append((float(r["lon"]), float(r["lat"])))
for s in stops:
    if s["name"]:
        points["transit"].append((float(s["lon"]), float(s["lat"])))
print({k: len(v) for k, v in points.items()}, flush=True)

union = {k: unary_union([Point(project(lon, lat)).buffer(WALK_M) for lon, lat in v])
         if v else None for k, v in points.items()}

admin, nahiyes = [], []
for f in json.load(open(os.path.join(OUT, "region14_mahalleh.geojson")))["features"]:
    p = f["properties"]
    if p["level"] == "11":
        admin.append({"name": p["name"], "geom": shape(f["geometry"]),
                      "area_km2": p["area_km2"]})
    else:
        nahiyes.append((p["name"], shape(f["geometry"])))

rows = []
for a in sorted(admin, key=lambda x: x["name"]):
    g = a["geom"]
    gm = transform(lambda x, y, z=None: ((x - LON0) * M_LON, (y - LAT0) * M_LAT), g)
    rp = g.representative_point()
    pop = population.get(a["name"])
    row = {"mahalle": a["name"], "area_km2": round(a["area_km2"], 3),
           "population": pop if pop else "",
           "pop_density_km2": density.get(a["name"]) or "",
           "pois": sum(1 for r in places if r["mahalle"] == a["name"])}
    row["nahiye"] = next((name for name, ny in nahiyes
                          if ny.contains(g.representative_point())), "")
    for key, (label, _cats) in CLASSES.items():
        pts = points[key]
        inside = sum(1 for lon, lat in pts if g.contains(Point(lon, lat)))
        nearest = min((dist_m((rp.x, rp.y), (lon, lat)) for lon, lat in pts), default=None)
        share = 0.0
        if union[key] is not None and gm.area:
            share = union[key].intersection(gm).area / gm.area * 100
        row[f"{key}_count"] = inside
        row[f"{key}_per_km2"] = round(inside / a["area_km2"]) if a["area_km2"] else 0
        # below 500 people a single facility makes the rate meaningless
        row[f"{key}_per_1000"] = (round(inside / pop * 1000, 1)
                                   if pop and pop >= 500 else "")
        row[f"{key}_nearest_m"] = round(nearest) if nearest is not None else ""
        row[f"{key}_share15"] = round(share)
    rows.append(row)

keys = ["mahalle", "nahiye", "area_km2", "population", "pop_density_km2", "pois"]
for key in CLASSES:
    keys += [f"{key}_count", f"{key}_per_km2", f"{key}_per_1000",
             f"{key}_nearest_m", f"{key}_share15"]
with open(os.path.join(OUT, "region14_access.csv"), "w", newline="", encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=keys)
    w.writeheader()
    w.writerows(rows)

pop_sum = sum(p for p in population.values() if p)
# the same indicators on the 21 official mahalles: no allocation needed
official_rows = []
for o in sorted(official, key=lambda x: -x["population"]):
    g = o["geom"]
    gm = transform(lambda x, y, z=None: ((x - LON0) * M_LON, (y - LAT0) * M_LAT), g)
    rp = g.representative_point()
    row = {"mahalle": o["name"], "area_km2": round(o["area_km2"], 3),
           "population": o["population"],
           "pop_density_km2": round(o["population"] / o["area_km2"]) if o["area_km2"] else 0,
           "pois": sum(1 for r in places if g.contains(Point(float(r["lon"]), float(r["lat"]))))}
    for key, (label, _cats) in CLASSES.items():
        pts = points[key]
        inside = sum(1 for lon, lat in pts if g.contains(Point(lon, lat)))
        nearest = min((dist_m((rp.x, rp.y), (lon, lat)) for lon, lat in pts), default=None)
        share = (union[key].intersection(gm).area / gm.area * 100
                 if union[key] is not None and gm.area else 0)
        row[f"{key}_count"] = inside
        row[f"{key}_per_km2"] = round(inside / o["area_km2"]) if o["area_km2"] else 0
        row[f"{key}_per_1000"] = (round(inside / o["population"] * 1000, 1)
                                   if o["population"] else "")
        row[f"{key}_nearest_m"] = round(nearest) if nearest is not None else ""
        row[f"{key}_share15"] = round(share)
    official_rows.append(row)
if official_rows:
    with open(os.path.join(OUT, "region14_access_official.csv"), "w", newline="",
              encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(official_rows[0].keys()))
        w.writeheader()
        w.writerows(official_rows)


district = {}
for key, (label, _c) in CLASSES.items():
    total = len(points[key])
    district[key] = {"label": label, "total": total,
                     "per_1000": round(total / pop_sum * 1000, 2)}
weak = {}
for key in CLASSES:
    bad = [r["mahalle"] for r in official_rows if r[f"{key}_share15"] < 50]
    weak[key] = {"mahalle_below_50pct": bad,
                 "count": len(bad)}
report = {
    "walk_minutes": 15, "walk_radius_m": WALK_M,
    "population": pop_sum, "population_year": 1395,
    "population_source": "داده‌نمای شهرداری تهران، data.tehran.ir",
    "population_note": "جمعیت هر محله از جدول رسمی شهرداری گرفته و به نسبت هم‌پوشانی به محله‌های OSM توزیع شد.",
    "population_census_1395": POP_2016,
    "official_mahalle": len(official_rows),
    "mahalle": len(rows),
    "places_used": len(places),
    "district": district,
    "weak": weak,
}
json.dump(report, open(os.path.join(OUT, "region14_access.json"), "w"),
          ensure_ascii=False, indent=1)
print(json.dumps({k: v for k, v in report.items() if k != "weak"}, ensure_ascii=False, indent=1))
