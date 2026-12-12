"""Green space per person for District 14.

Uses OSM green polygons (parks, grass, trees, gardens, playgrounds) plus park
points. For each official mahalle it reports green area, square metres per
person and the share of people who live within 300 m (about a 5-minute walk)
of a green polygon or park point. Compares with the common standard of 8 to
12 m2 per person.

A satellite cross-check reads the ESA WorldCover 2021 land cover (10 m) for the
district. It measures all vegetation, including street trees and private
gardens, so it is an upper band, not public green space. The gap between the
OSM figure and the satellite figure shows how much green OSM misses.

Output:
  out14/region14_green.csv   one row per official mahalle
  out14/green14.json         district totals, satellite check and comparison
"""
import csv
import json
import math
import os
import urllib.request
import xml.etree.ElementTree as ET

import numpy as np
import rasterio
from rasterio.features import geometry_mask
from rasterio.windows import from_bounds
from shapely.geometry import Point, shape
from shapely.ops import transform, unary_union

BASE = os.path.dirname(os.path.abspath(__file__))
D14 = os.path.join(BASE, "data14")
OUT = os.path.join(BASE, "out14")
TILES = os.path.join(D14, "tiles")
RASTER = os.path.join(D14, "raster")
M_LAT = 111320.0
M_LON = 111320.0 * math.cos(math.radians(35.665))
STANDARD_LOW, STANDARD_HIGH = 8, 12
WALK_M = 300
WC_URL = ("https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/"
          "ESA_WorldCover_10m_2021_v200_N33E051_Map.tif")
WC_FILE = os.path.join(RASTER, "esa_worldcover_N33E051_2021.tif")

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
tree = green_m.buffer(WALK_M) if green_m else None

# park points: OSM nodes tagged leisure=park or leisure=garden inside the district
park_points = []
mnx, mny, mxx, mxy = bd.bounds
for fn in sorted(os.listdir(TILES)):
    if not fn.endswith(".osm"):
        continue
    for _ev, el in ET.iterparse(os.path.join(TILES, fn), events=("end",)):
        if el.tag != "node":
            continue
        lon, lat = float(el.get("lon")), float(el.get("lat"))
        if not (mnx <= lon <= mxx and mny <= lat <= mxy):
            el.clear()
            continue
        t = {c.get("k"): c.get("v") for c in el.findall("tag")}
        if t.get("leisure") in ("park", "garden") and bd.contains(Point(lon, lat)):
            park_points.append({"name": t.get("name", ""), "lon": lon, "lat": lat})
        el.clear()
print("park points", len(park_points), flush=True)

pt_m = [transform(lambda x, y, z=None: (x * M_LON, y * M_LAT), Point(p["lon"], p["lat"]))
        for p in park_points]
buffers = unary_union([tree] + [p.buffer(WALK_M) for p in pt_m]) if (tree or pt_m) else None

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

# ---------- satellite cross-check: all vegetation, ESA WorldCover 2021 ----------
sat = {"available": False}
try:
    os.makedirs(RASTER, exist_ok=True)
    if not os.path.exists(WC_FILE):
        print("downloading ESA WorldCover tile", flush=True)
        urllib.request.urlretrieve(WC_URL, WC_FILE + ".part")
        os.replace(WC_FILE + ".part", WC_FILE)
    with rasterio.open(WC_FILE) as src:
        win = from_bounds(mnx, mny, mxx, mxy, src.transform)
        data = src.read(1, window=win)
        tr = src.window_transform(win)
        px = tr.a * M_LON * -tr.e * M_LAT  # pixel area in m2
        inb = ~geometry_mask([bdf["geometry"]], out_shape=data.shape, transform=tr,
                            invert=False)
        veg = np.isin(data, (10, 20, 30))  # tree, shrub, grass
        sat["available"] = True
        sat["green_km2"] = round(float((veg & inb).sum()) * px / 1e6, 3)
        sat["green_share_pct"] = round(float((veg & inb).sum()) / float(inb.sum()) * 100, 1)
        sat["m2_per_person"] = round(float((veg & inb).sum()) * px / pop, 1)
        sat["classes"] = {"10 tree cover": round(float((data[inb] == 10).mean()) * 100, 1),
                          "20 shrubland": round(float((data[inb] == 20).mean()) * 100, 1),
                          "30 grassland": round(float((data[inb] == 30).mean()) * 100, 1),
                          "50 built-up": round(float((data[inb] == 50).mean()) * 100, 1)}
        for o in off:
            m = ~geometry_mask([o["geom"].__geo_interface__], out_shape=data.shape,
                              transform=tr, invert=False)
            if m.sum():
                o["sat_green_pct"] = round(float((veg & m).sum()) / float(m.sum()) * 100, 1)
            else:
                o["sat_green_pct"] = ""
except Exception as exc:  # noqa: BLE001
    print("satellite check skipped:", exc, flush=True)

sat_by = {o["name"]: o.get("sat_green_pct", "") for o in off}
for r in rows:
    r["vegetation_share_pct"] = sat_by.get(r["mahalle"], "")
with open(os.path.join(OUT, "region14_green.csv"), "w", newline="",
          encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
    w.writeheader()
    w.writerows(rows)
summary = {
    "official_mahalle": len(rows),
    "population": pop,
    "green_polygons": len(polys),
    "green_park_points": len(park_points),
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
    "satellite_check": sat,
    "satellite_note": "تصویر ماهواره‌ای همه پوشش گیاهی را می‌شمارد (درخت خیابان و باغ خصوصی هم)، پس کران بالا است.",
}
json.dump(summary, open(os.path.join(OUT, "green14.json"), "w"),
          ensure_ascii=False, indent=1)
print(json.dumps({k: v for k, v in summary.items() if k not in ("best", "worst")},
                 ensure_ascii=False, indent=1))
