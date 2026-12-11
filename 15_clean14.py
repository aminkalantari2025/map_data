"""Clean and validate the District 14 place layer.

Reads out14/region14_pois.csv, fixes labels, removes records that are not
places (bus platforms, unnamed land cover, neighbourhood boundaries,
unnamed ditches), removes node/way duplicates, and rebuilds the mahalle,
nahiye and nearest-stop columns with a single copy of each.

Output:
  out14/region14_pois.csv            clean places (43 columns, one copy each)
  out14/region14_places_all.csv      every input record with status + reason
  out14/region14_places_excluded.csv rejected records with reason
  out14/region14_cleanup_report.json counts, reasons, duplicates, overlaps
"""
import csv
import json
import math
import os
import shutil
from collections import Counter, defaultdict

from shapely.geometry import Point, mapping, shape

import taxonomy

BASE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(BASE, "out14")
D14 = os.path.join(BASE, "data14")

LANDCOVER = {"grass", "shrubbery", "water", "wood", "tree_row", "tree", "forest",
             "scrub", "farmland", "residential", "industrial", "commercial",
             "meadow", "bare_rock", "wetland", "sand"}
DUP_M = 100
M_LAT = 111320.0
M_LON = 111320.0 * math.cos(math.radians(35.665))
EXTRA = ["nahiye", "mahalle", "nearest_stop", "nearest_stop_kind", "nearest_stop_m"]


def read_rows(name):
    """Read a CSV and keep the first copy of every column name."""
    path = os.path.join(OUT, name)
    with open(path, encoding="utf-8-sig") as f:
        rd = csv.reader(f)
        hdr = next(rd)
        keep, seen = [], set()
        for i, h in enumerate(hdr):
            if h in seen:
                continue
            seen.add(h)
            keep.append(i)
        rows = []
        for r in rd:
            rows.append({hdr[i]: (r[i] if i < len(r) else "") for i in keep})
    return rows, [hdr[i] for i in keep]


def hav(a, b):
    R = 6371008.8
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp = p2 - p1
    dl = math.radians(b[1] - a[1])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))


def norm(s):
    return " ".join((s or "").replace("ي", "ی").replace("ك", "ک").split()).strip()


def fix_label(raw, category):
    """Return (raw, persian label) with the known bad labels corrected."""
    raw = raw or ""
    if raw == "shelte":
        raw = "shelter"
    if raw == "place_of_worship":
        return raw, "محل عبادت"
    if raw == "industrial":
        return raw, "صنعتی"
    if raw == "grave_yard":
        return raw, "قبرستان"
    if raw in taxonomy.LABELS:
        return raw, taxonomy.LABELS[raw]
    return raw, category


def exclude_reason(r):
    raw = r["category_raw"]
    name = r["name"].strip()
    grp = r["group"]
    if raw == "platform":
        return "سکوی ایستگاه؛ در لایه حمل‌ونقل"
    if raw in ("neighbourhood", "quarter", "suburb"):
        return "مرز محله؛ در لایه محله‌ها"
    if not name and grp.startswith("فضای سبز") and raw in LANDCOVER:
        return "پوشش زمین بدون نام"
    if not name and not raw:
        return "بدون نام و بدون دسته"
    if not name and grp == "سایر":
        return "بدون نام و بدون دسته"
    if raw == "shelter" and not name:
        return "پناهگاه بدون نام"
    return ""


RAW = os.path.join(OUT, "region14_pois_raw.csv")
if not os.path.exists(RAW):
    shutil.copy(os.path.join(OUT, "region14_pois.csv"), RAW)
rows, cols = read_rows("region14_pois_raw.csv")
print("input rows:", len(rows), "columns:", len(cols), flush=True)

bd = shape(json.load(open(os.path.join(D14, "boundary_14.geojson")))["geometry"])
admin = json.load(open(os.path.join(OUT, "region14_mahalleh.geojson")))
# Some boundary relations describe mahalles outside the district that only touch
# its edge. Clip every polygon to the district and drop those mostly outside.
kept_admin, dropped_admin = [], []
for f in admin["features"]:
    g = shape(f["geometry"])
    share = g.intersection(bd).area / g.area if g.area else 0
    if share < 0.2:
        dropped_admin.append({"name": f["properties"]["name"],
                              "level": f["properties"]["level"],
                              "inside_pct": round(share * 100)})
        continue
    clipped = g.intersection(bd)
    f["geometry"] = mapping(clipped)
    f["properties"]["area_km2"] = round(clipped.area * M_LAT * M_LON / 1e6, 3)
    kept_admin.append(f)
admin["features"] = kept_admin
json.dump(admin, open(os.path.join(OUT, "region14_mahalleh.geojson"), "w"),
          ensure_ascii=False)
print("admin kept:", len(kept_admin), "dropped outside:", dropped_admin, flush=True)
areas = []
for f in admin["features"]:
    p = f["properties"]
    areas.append({"name": p["name"], "level": p["level"], "level_fa": p["level_fa"],
                  "area_km2": p["area_km2"], "geom": shape(f["geometry"])})
areas.sort(key=lambda a: a["area_km2"])

stops = read_rows("region14_transit_stops.csv")[0]
stop_pts = [(float(s["lon"]), float(s["lat"]), s["name"], s["kind"], float(s["area_km2"]))
            if False else (float(s["lon"]), float(s["lat"]), s["name"], s["kind"])
            for s in stops if s["name"]]

fixes = Counter()
kept, excluded, dups = [], [], []
seen = defaultdict(list)

for r in rows:
    raw, cat = fix_label(r["category_raw"], r["category"])
    if (raw, cat) != (r["category_raw"], r["category"]):
        fixes[f'{r["category_raw"]} → {raw} / {cat}'] += 1
    r["category_raw"], r["category"] = raw, cat
    if not r["name"].strip() and raw == "shelter":
        r["category"] = "پناهگاه"

    reason = exclude_reason(r)
    r["status"] = "حذف" if reason else "نگهداشته"
    r["exclude_reason"] = reason
    r["quality_flag"] = "بدون نام" if not r["name"].strip() else ""

    if reason:
        excluded.append(r)
        continue
    # nearest duplicate with the same name and category
    key = (norm(r["name"]), raw)
    lat, lon = float(r["lat"]), float(r["lon"])
    twin = None
    if r["name"].strip():
        for other in seen.get(key, []):
            d = hav((lat, lon), (float(other["lat"]), float(other["lon"])))
            if d < DUP_M:
                twin = (other, d)
                break
    if twin:
        dups.append({"name": r["name"], "category": r["category"],
                     "kept": twin[0]["osm_id"], "removed": r["osm_id"],
                     "distance_m": round(twin[1])})
        r["status"] = "حذف"
        r["exclude_reason"] = "تکراری؛ همان مکان در " + twin[0]["osm_id"]
        excluded.append(r)
        continue

    # mahalle / nahiye: smallest containing polygon first, then nearest
    p = Point(lon, lat)
    nahiye = mahalle = ""
    for a in areas:
        if a["level"] == "10" and not nahiye and (a["geom"].contains(p) or a["geom"].touches(p)):
            nahiye = a["name"]
        if a["level"] == "11" and not mahalle and (a["geom"].contains(p) or a["geom"].touches(p)):
            mahalle = a["name"]
    if not mahalle:
        best, bd_ = None, 1e9
        for a in areas:
            if a["level"] != "11":
                continue
            d = a["geom"].distance(p)
            if d < bd_:
                best, bd_ = a["name"], d
        if best and bd_ * M_LAT < 400:
            mahalle = best + " (مجاور)"
    r["nahiye"], r["mahalle"] = nahiye, mahalle

    best, bkind, bdist = "", "", None
    for slon, slat, snm, skind in stop_pts:
        d = hav((lat, lon), (slat, slon))
        if bdist is None or d < bdist:
            best, bkind, bdist = snm, skind, d
    r["nearest_stop"], r["nearest_stop_kind"] = best, bkind
    r["nearest_stop_m"] = round(bdist) if bdist is not None else ""

    kept.append(r)
    seen[key].append(r)


def score(r):
    contact = sum(1 for k in ("phone", "mobile", "contact:phone", "website",
                              "contact:website", "email", "opening_hours",
                              "addr:street", "addr:housenumber") if r.get(k))
    rank = {"node": 1, "way": 2, "relation": 3}[r["osm_id"].split("/")[0]]
    return (contact, len(r.get("other_tags", "")), rank, float(r.get("area_m2") or 0))


kept.sort(key=lambda r: (r["group"], r["category"], r["name"]))
base_cols = [c for c in cols if c not in EXTRA]
with open(os.path.join(OUT, "region14_pois.csv"), "w", newline="", encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=base_cols + EXTRA, extrasaction="ignore")
    w.writeheader()
    w.writerows(kept)

all_cols = base_cols + EXTRA + ["status", "exclude_reason", "quality_flag"]
with open(os.path.join(OUT, "region14_places_all.csv"), "w", newline="",
          encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=all_cols, extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)

with open(os.path.join(OUT, "region14_places_excluded.csv"), "w", newline="",
          encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=all_cols, extrasaction="ignore")
    w.writeheader()
    w.writerows(excluded)

feats = [{"type": "Feature",
          "geometry": {"type": "Point", "coordinates": [float(r["lon"]), float(r["lat"])]},
          "properties": {k: r.get(k, "") for k in
                         ("name", "group", "category", "nahiye", "mahalle",
                          "phone", "website", "opening_hours", "osm_id")}}
         for r in kept]
feats.append({"type": "Feature", "geometry": mapping(bd),
              "properties": {"name": "منطقه ۱۴ تهران", "kind": "boundary"}})
json.dump({"type": "FeatureCollection", "features": feats},
          open(os.path.join(OUT, "region14_pois.geojson"), "w"), ensure_ascii=False)

by_reason = Counter(r["exclude_reason"].split("؛")[0] if "تکراری" not in r["exclude_reason"]
                    else "تکراری" for r in excluded)
mahalle_area = round(sum(a["area_km2"] for a in areas if a["level"] == "11"), 2)
boundary_area = round(bd.area * M_LAT * M_LON / 1e6, 2)
counts = Counter(r["mahalle"].replace(" (مجاور)", "") for r in kept)
report = {
    "input": len(rows),
    "kept": len(kept),
    "excluded": len(excluded),
    "excluded_by_reason": dict(by_reason.most_common()),
    "duplicates": dups,
    "label_fixes": dict(fixes.most_common()),
    "unnamed_kept": sum(1 for r in kept if not r["name"].strip()),
    "groups": dict(Counter(r["group"] for r in kept).most_common()),
    "with_phone": sum(1 for r in kept if r.get("phone") or r.get("mobile")
                      or r.get("contact:phone")),
    "with_web": sum(1 for r in kept if r.get("website") or r.get("contact:website")),
    "with_hours": sum(1 for r in kept if r.get("opening_hours")),
    "with_addr": sum(1 for r in kept if r.get("addr:street")),
    "with_mahalle": sum(1 for r in kept if r["mahalle"]),
    "mahalle": sum(1 for a in areas if a["level"] == "11"),
    "nahiye": sum(1 for a in areas if a["level"] == "10"),
    "mahalle_area_sum_km2": mahalle_area,
    "boundary_km2": boundary_area,
    "mahalle_overlap_km2": round(mahalle_area - boundary_area, 2),
    "pois_per_mahalle": dict(counts.most_common()),
    "zero_place_mahalle": sorted(m for m in
                                 (a["name"] for a in areas if a["level"] == "11")
                                 if counts.get(m, 0) == 0),
    "admin_dropped_outside": dropped_admin,
}
json.dump(report, open(os.path.join(OUT, "region14_cleanup_report.json"), "w"),
          ensure_ascii=False, indent=1)
print(json.dumps({k: v for k, v in report.items()
                  if k not in ("duplicates", "groups", "pois_per_mahalle")},
                 ensure_ascii=False, indent=1))
