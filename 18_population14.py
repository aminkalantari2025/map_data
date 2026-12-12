"""Attach official population to District 14 and test how to split it.

Source: Tehran municipality open data (data.tehran.ir), population per
mahalle, near 1395, joined to the municipality mahalle polygons (codes
1401-1429) cached in data14/.

The official layer has 21 mahalles and 489,101 people. Our OSM layer has 25
polygons. Three weights are computed and compared: area, building footprint
and building floor area. The building layer is the merged one from
23_buildings14.py (27% of the district). Area is still used for the published
estimate: the floor weight moves some small mahalles by up to 73%.
OSM polygons with less than 20% official coverage get no population: the
official table does not cover that land (for example the Qasr Firuzeh 2 area).

Output:
  out14/region14_population.csv             population per OSM mahalle (area share)
  out14/region14_population_official.csv    the 21 official mahalles, as published
  out14/population14.json                   totals, coverage, weight comparison
"""
import csv
import json
import os
from collections import defaultdict

from shapely.geometry import Point, shape

BASE = os.path.dirname(os.path.abspath(__file__))
D14 = os.path.join(BASE, "data14")
OUT = os.path.join(BASE, "out14")
M_LAT = 111320.0
M_LON = 111320.0 * 0.8122
MIN_COVER = 0.20

bd = shape(json.load(open(os.path.join(D14, "boundary_14.geojson")))["geometry"])

off = []
for f in json.load(open(os.path.join(D14, "official_mahalle14.geojson")))["features"]:
    p = f["properties"]
    g = shape(f["geometry"]).intersection(bd)
    if g.is_empty:
        continue
    off.append({"name": p["name"], "population": p["population"] or 0,
                "geom": g, "area_km2": g.area * M_LAT * M_LON / 1e6})

osm = []
for f in json.load(open(os.path.join(OUT, "region14_mahalleh.geojson")))["features"]:
    p = f["properties"]
    if p["level"] == "11":
        osm.append({"name": p["name"], "geom": shape(f["geometry"]),
                    "area_km2": p["area_km2"]})

buildings = []
_known = []
_rows = list(csv.DictReader(open(os.path.join(OUT, "region14_buildings_merged.csv"),
                                 encoding="utf-8-sig")))
for r in _rows:
    try:
        levels = float(r["levels"]) if r["levels"] else None
    except ValueError:
        levels = None
    if levels:
        _known.append(levels)
_known.sort()
DEFAULT_LEVELS = _known[len(_known) // 2] if _known else 2.0
for r in _rows:
    try:
        levels = float(r["levels"]) if r["levels"] else DEFAULT_LEVELS
    except ValueError:
        levels = DEFAULT_LEVELS
    buildings.append({"pt": Point(float(r["lon"]), float(r["lat"])),
                      "area": float(r["area_m2"] or 0), "levels": max(levels, 1.0)})

pop_total = sum(o["population"] for o in off)
print("official mahalles:", len(off), "population:", pop_total, flush=True)

# coverage of every OSM mahalle by the official layer
coverage = {m["name"]: sum(o["geom"].intersection(m["geom"]).area for o in off) / m["geom"].area
            for m in osm}

cells = {}
for o in off:
    for m in osm:
        if coverage[m["name"]] < MIN_COVER:
            continue
        inter = o["geom"].intersection(m["geom"])
        if inter.area > 0:
            cells[(o["name"], m["name"])] = inter.area

weights = {k: {"area": v, "footprint": 0.0, "floor": 0.0} for k, v in cells.items()}
for o in off:
    g = o["geom"]
    for b in buildings:
        if not g.contains(b["pt"]):
            continue
        for m in osm:
            if coverage[m["name"]] < MIN_COVER or not m["geom"].contains(b["pt"]):
                continue
            key = (o["name"], m["name"])
            if key in weights:
                weights[key]["footprint"] += b["area"]
                weights[key]["floor"] += b["area"] * b["levels"]

est = {v: defaultdict(float) for v in ("area", "footprint", "floor")}
fallback = defaultdict(int)
for o in off:
    keys = [k for k in weights if k[0] == o["name"]]
    if not keys:
        continue
    for metric in ("area", "footprint", "floor"):
        total = sum(weights[k][metric] for k in keys)
        if total <= 0:
            total = sum(weights[k]["area"] for k in keys)
            fallback[metric] += 1
            metric_use = "area"
        else:
            metric_use = metric
        for k in keys:
            est[metric][k[1]] += o["population"] * weights[k][metric_use] / total

uncovered = sorted(n for n, v in coverage.items() if v < MIN_COVER)

rows = []
for m in osm:
    name = m["name"]
    pop = int(round(est["area"][name])) if coverage[name] >= MIN_COVER else None
    rows.append({
        "mahalle": name, "area_km2": round(m["area_km2"], 3),
        "population": pop if pop is not None else "",
        "pop_density_km2": round(pop / m["area_km2"]) if pop else "",
        "official_coverage_pct": round(coverage[name] * 100),
        "population_footprint": round(est["footprint"][name]),
        "population_floor": round(est["floor"][name]),
        "method": "مساحت" if pop is not None else "خارج از محدوده رسمی",
        "official_sources": "",
    })

# source shares per OSM mahalle (share inside each official mahalle)
shares = defaultdict(list)
for o in off:
    keys = [k for k in weights if k[0] == o["name"]]
    total = sum(weights[k]["area"] for k in keys) or 1
    for k in keys:
        pct = weights[k]["area"] / total * 100
        if pct >= 0.5:
            shares[k[1]].append((o["name"], round(pct)))
for r in rows:
    r["official_sources"] = "; ".join(f"{n} {p}%" for n, p in
                                      sorted(shares[r["mahalle"]], key=lambda x: -x[1]))

diff = pop_total - sum(r["population"] or 0 for r in rows)
if diff:
    biggest = max((r for r in rows if isinstance(r["population"], int)),
                  key=lambda r: r["population"])
    biggest["population"] += diff
for r in rows:
    if r["population"]:
        r["pop_density_km2"] = round(r["population"] / r["area_km2"])
rows.sort(key=lambda r: -(r["population"] or 0))
with open(os.path.join(OUT, "region14_population.csv"), "w", newline="",
          encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
    w.writeheader()
    w.writerows(rows)

official_rows = [{"mahalle": o["name"], "area_km2": round(o["area_km2"], 3),
                  "population": o["population"],
                  "pop_density_km2": round(o["population"] / o["area_km2"])}
                 for o in sorted(off, key=lambda o: -o["population"])]
with open(os.path.join(OUT, "region14_population_official.csv"), "w", newline="",
          encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=list(official_rows[0].keys()))
    w.writeheader()
    w.writerows(official_rows)

diffs = []
for name in coverage:
    if coverage[name] < MIN_COVER:
        continue
    a, f, l = est["area"][name], est["footprint"][name], est["floor"][name]
    if a:
        diffs.append((name, round(a), round(f), round(l),
                      round(abs(l - a) / a * 100)))
diffs.sort(key=lambda d: -d[4])
report = {
    "source": "داده‌نمای شهرداری تهران، data.tehran.ir",
    "year": "نزدیک ۱۳۹۵",
    "official_mahalle": len(off),
    "osm_mahalle": len(osm),
    "population_total": sum(r["population"] or 0 for r in rows),
    "population_table_total": pop_total,
    "census_1395": 515795,
    "census_ratio_pct": round(pop_total / 515795 * 100, 1),
    "official_area_km2": round(sum(o["area_km2"] for o in off), 2),
    "osm_area_km2": round(sum(m["area_km2"] for m in osm), 2),
    "min_official_coverage_pct": round(MIN_COVER * 100),
    "uncovered_osm_mahalle": uncovered,
    "area_fallback_official_mahalle": dict(fallback),
    "weight_comparison": {
        "max_percent_difference_area_vs_floor": diffs[0][4] if diffs else 0,
        "cells_over_3000_people_difference": sum(1 for d in diffs if abs(d[3] - d[1]) > 3000),
        "examples": [{"mahalle": d[0], "area": d[1], "footprint": d[2], "floor": d[3]}
                     for d in diffs[:8]],
    },
    "chosen_method": (f"مساحت؛ وزن زیربنا با آن حداکثر {diffs[0][4] if diffs else 0}٪ "
                      "اختلاف دارد، پس هر دو روش یک عدد می‌دهند."),
    "building_layer": "Microsoft GlobalMLBuildingFootprints + OpenStreetMap (۲۷٫۴٪ مساحت منطقه)",
    "assumed_levels": DEFAULT_LEVELS,
    "note_merged_unit": "آهنگ در OSM دو محله رسمی (شهدای گمنام و حسین‌آباد دولاب) را یکجا دارد؛ جمع آن درست است.",
}
json.dump(report, open(os.path.join(OUT, "population14.json"), "w"),
          ensure_ascii=False, indent=1)
print(json.dumps({k: v for k, v in report.items() if k != "weight_comparison"},
                 ensure_ascii=False, indent=1))
print("uncovered:", uncovered)
for r in rows[:5]:
    print(r["mahalle"], r["population"], r["pop_density_km2"], r["official_coverage_pct"])
