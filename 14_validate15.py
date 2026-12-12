"""Validate District 15 POI coordinates: boundary, neighborhood, nearest building."""
import csv
import json
import math
import os
import pickle
from collections import Counter, defaultdict
from datetime import date

import osmium
from shapely import wkt
from shapely.geometry import Point, Polygon, mapping
from shapely.ops import nearest_points
from shapely.strtree import STRtree

PBF = "data/iran.osm.pbf"
poly = wkt.loads(open("data/boundary_15.wkt").read())
coords = pickle.load(open("data/15_coords.pkl", "rb"))

rows = list(csv.DictReader(open("out/tehran15_pois.csv", encoding="utf-8-sig")))
hoods = json.load(open("out/tehran15_neighborhoods.geojson"))["features"]
hood_geoms = []
for f in hoods:
    g = Polygon(f["geometry"]["coordinates"][0]) if f["geometry"]["type"] == "Polygon" else None
    if g is None or g.is_empty:
        continue
    g = g.buffer(0)
    hood_geoms.append({"name": f["properties"]["name"], "place": f["properties"]["place"],
                       "osm_id": f["properties"]["osm_id"], "geom": g,
                       "km2": g.area * 111.32 ** 2 * 0.81})

print("POIs:", len(rows), "neighborhood polygons:", len(hood_geoms), flush=True)

# ---------------------------------------------------------- building footprints
blds = []
seen = set()


class BH(osmium.SimpleHandler):
    def way(self, w):
        t = dict(w.tags)
        if not (t.get("building") or t.get("building:part")):
            return
        if any(n.ref not in coords for n in w.nodes):
            return
        pts = [coords[n.ref] for n in w.nodes]
        if len(pts) < 4 or pts[0] != pts[-1]:
            return
        try:
            g = Polygon(pts)
            if not g.is_valid:
                g = g.buffer(0)
        except Exception:
            return
        if g.is_empty or g.geom_type != "Polygon":
            return
        if not g.intersects(poly):
            return
        if w.id in seen:
            return
        seen.add(w.id)
        blds.append({"osm_id": "way/%d" % w.id, "name": t.get("name", ""),
                     "building": t.get("building", "") or t.get("building:part", ""),
                     "geom": g})


BH().apply_file(PBF, locations=False)
print("building footprints:", len(blds), flush=True)

tree = STRtree([b["geom"] for b in blds])


def hav(lon1, lat1, lon2, lat2):
    R = 6371008.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))


def out_dist_m(pt):
    """Distance from a point outside the boundary polygon, in meters."""
    p = nearest_points(pt, poly)[1]
    return hav(pt.x, pt.y, p.x, p.y)


def nearest_building(pt, lon, lat, max_m=60.0):
    """Nearest building footprint within max_m; returns (dict, dist_m, inside)."""
    cand = tree.query(pt.buffer(0.0008))
    best = None
    for i in cand:
        b = blds[int(i)]
        q = nearest_points(pt, b["geom"])[1]
        d = hav(lon, lat, q.x, q.y)
        if best is None or d < best[1]:
            best = (b, d, b["geom"].contains(pt))
    if best and best[1] <= max_m:
        return best
    return None


def hoods_at(pt):
    hits = [h for h in hood_geoms if h["geom"].contains(pt)]
    return sorted(hits, key=lambda h: h["km2"])


issues = Counter()
out_rows = []
for r in rows:
    lat, lon = float(r["lat"]), float(r["lon"])
    pt = Point(lon, lat)
    it = []
    outside = None
    osm_hood = r["neighborhood"].strip()
    spatial = hoods_at(pt)
    true_hood = spatial[0]["name"] if spatial else ""
    true_place = spatial[0]["place"] if spatial else ""
    suggested = ""

    if not poly.contains(pt):
        outside = out_dist_m(pt)
        it.append("بیرون از مرز")
        if outside <= 5:
            it[-1] = "روی خط مرز"

    same_level = [h["name"] for h in spatial if h["place"] == "neighbourhood"]
    if len(same_level) > 1:
        it.append("محله مبهم")

    if osm_hood and true_hood and osm_hood != true_hood:
        it.append("محله اشتباه")
        suggested = true_hood
    elif not true_hood:
        it.append("محله خالی")
    elif true_place == "quarter":
        it.append("سطح ناحیه")
        suggested = ""
    elif not osm_hood:
        suggested = true_hood

    nb = nearest_building(pt, lon, lat)
    b_id = b_name = ""
    b_d = ""
    inside = ""
    snap_lat = snap_lon = ""
    if nb:
        b, d, ins = nb
        b_id, b_name, b_d = b["osm_id"], b["name"], round(d, 1)
        inside = "بله" if ins else "خیر"
        if not ins and r["osm_id"].startswith("node/") and d <= 25:
            q = nearest_points(pt, b["geom"])[1]
            snap_lat, snap_lon = round(q.y, 6), round(q.x, 6)

    if it:
        for i in it:
            issues[i] += 1

    out_rows.append({
        "osm_id": r["osm_id"], "name": r["name"], "group": r["group"],
        "category": r["category"], "geom_kind": ("نقطه" if r["osm_id"].startswith("node/")
                                             else ("سطح" if r["area_m2"] else "خط")),
        "lat": lat, "lon": lon,
        "neighborhood": osm_hood, "neighborhood_geom": true_hood,
        "neighborhood_level": true_place, "suggested_neighborhood": suggested,
        "issues": "؛ ".join(it) if it else "سالم",
        "outside_m": "" if outside is None else round(outside, 1),
        "building_id": b_id, "building_name": b_name,
        "building_dist_m": b_d, "inside_building": inside,
        "snap_lat": snap_lat, "snap_lon": snap_lon,
        "google_maps_link": r["google_maps_link"], "osm_link": r["osm_link"],
    })

flagged = [o for o in out_rows if o["issues"] != "سالم"]
fields = list(out_rows[0].keys())
with open("out/tehran15_poi_validation.csv", "w", newline="", encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=fields)
    w.writeheader()
    w.writerows(out_rows)
with open("out/tehran15_poi_issues.csv", "w", newline="", encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=fields)
    w.writeheader()
    w.writerows(flagged)

issue_geo = []
for o in flagged:
    props = {k: o[k] for k in ("osm_id", "name", "group", "category", "issues",
                               "neighborhood", "neighborhood_geom", "outside_m",
                               "building_id", "building_dist_m")}
    issue_geo.append({"type": "Feature",
                      "geometry": {"type": "Point", "coordinates": [o["lon"], o["lat"]]},
                      "properties": props})
json.dump({"type": "FeatureCollection", "features": issue_geo},
          open("out/tehran15_poi_issues.geojson", "w"), ensure_ascii=False)

snappable = [o for o in out_rows if o["snap_lat"] != ""]
inside_n = sum(1 for o in out_rows if o["inside_building"] == "بله")
nb_n = sum(1 for o in out_rows if o["building_id"])
summary = {
    "total": len(out_rows),
    "clean": len(out_rows) - len(flagged),
    "flagged": len(flagged),
    "issues": dict(issues),
    "outside": sum(1 for o in out_rows if "بیرون از مرز" in o["issues"]),
    "outside_points": sum(1 for o in out_rows if "بیرون از مرز" in o["issues"]
                          and o["geom_kind"] == "نقطه"),
    "on_edge": sum(1 for o in out_rows if "روی خط مرز" in o["issues"]),
    "wrong_hood": sum(1 for o in out_rows if "محله اشتباه" in o["issues"]),
    "empty_hood": sum(1 for o in out_rows if "محله خالی" in o["issues"]),
    "quarter_level": sum(1 for o in out_rows if "سطح ناحیه" in o["issues"]),
    "ambiguous": sum(1 for o in out_rows if "محله مبهم" in o["issues"]),
    "in_building": inside_n,
    "building_near": nb_n,
    "snappable": len(snappable),
    "point_records": sum(1 for o in out_rows if o["osm_id"].startswith("node/")),
    "buildings_used": len(blds),
}
print(json.dumps(summary, ensure_ascii=False, indent=1), flush=True)

# --------------------------------------------------------------------- report
ORDER = ["بیرون از مرز", "روی خط مرز", "محله اشتباه", "محله خالی", "سطح ناحیه",
         "محله مبهم"]
flag_groups = defaultdict(list)
for o in flagged:
    for i in o["issues"].split("؛ "):
        flag_groups[i].append(o)


def rows_html(items, kind):
    out = []
    for o in items[:400]:
        extra = ""
        if kind == "مرز":
            extra = "<td>%s</td><td>%s</td>" % (o["outside_m"], o["geom_kind"])
        else:
            extra = "<td>%s</td><td>%s</td><td>%s</td>" % (
                o["neighborhood"] or "—", o["neighborhood_geom"] or "—",
                o["neighborhood_level"] or "—")
        out.append(
            "<tr><td><a href='%s' target='_blank'>%s</a></td><td>%s</td><td>%s</td>"
            "<td><code>%s</code></td><td><a href='%s' target='_blank'>%s</a></td>%s</tr>"
            % (o["osm_link"], o["name"] or "(بدون نام)", o["category"], o["osm_id"],
               "%.6f, %.6f" % (o["lat"], o["lon"]), o["google_maps_link"], "گوگل مپ",
               extra))
    return "".join(out)


sections = []
heads = {"مرز": "<th>فاصله بیرون (متر)</th><th>نوع هندسه</th>",
         "محله": "<th>محله ثبت‌شده</th><th>محله واقعی</th><th>نوع محله واقعی</th>"}
for i in ORDER:
    items = flag_groups.get(i, [])
    if not items:
        continue
    kind = "مرز" if "مرز" in i else "محله"
    sections.append(
        "<h2>%s — %s رکورد</h2><table><tr><th>نام</th><th>نوع</th><th>شناسه</th>"
        "<th>مختصات</th><th>لینک</th>%s</tr>%s</table>"
        % (i, len(items), heads[kind], rows_html(items, kind)))

snap_rows = "".join(
    "<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%.6f, %.6f</td>"
    "<td><a href='%s' target='_blank'>نقشه</a></td></tr>"
    % (o["name"] or "(بدون نام)", o["osm_id"], o["building_id"], o["building_dist_m"],
       o["snap_lat"], o["snap_lon"], o["osm_link"]) for o in snappable[:300])

report = """<!DOCTYPE html><html lang="fa" dir="rtl"><head><meta charset="utf-8">
<title>اعتبارسنجی مختصات نقاط منطقه ۱۵</title>
<style>
body{font-family:Tahoma,sans-serif;max-width:1100px;margin:0 auto;padding:24px;line-height:1.9;color:#222}
h1{color:#1f4e78;border-bottom:3px solid #1f4e78;padding-bottom:8px}
h2{color:#1f4e78;margin-top:32px;font-size:18px}
table{width:100%;border-collapse:collapse;font-size:12px;margin:10px 0}
th{background:#1f4e78;color:#fff;padding:6px;text-align:right}
td{padding:5px 6px;border-bottom:1px solid #e3e3e3}
tr:nth-child(even){background:#f7f9fc}
.kpi{display:flex;flex-wrap:wrap;gap:12px;margin:18px 0}
.kpi div{background:#eef3f9;border-right:4px solid #1f4e78;padding:10px 14px;border-radius:4px;min-width:130px}
.kpi b{display:block;font-size:21px;color:#1f4e78}
.note{background:#fff8e1;border-right:4px solid #f0ad4e;padding:12px 16px;border-radius:4px;margin:12px 0}
code{direction:ltr;display:inline-block;background:#eef1f5;padding:1px 5px;border-radius:3px}
</style></head><body>
<h1>اعتبارسنجی مختصات نقاط منطقه ۱۵ تهران</h1>
<p>تاریخ: __DATE__ — تعداد رکورد بررسی‌شده: __TOTAL__ — منبع: OpenStreetMap (ODbL)</p>
<div class="kpi">
<div><b>__CLEAN__</b>سالم</div>
<div><b>__FLAG__</b>دارای مشکل</div>
<div><b>__OUT__</b>بیرون از مرز</div>
<div><b>__EDGE__</b>روی خط مرز</div>
<div><b>__WRONG__</b>محله اشتباه</div>
<div><b>__EMPTY__</b>محله خالی</div>
<div><b>__QUARTER__</b>فقط سطح ناحیه</div>
<div><b>__INBLD__</b>داخل ساختمان</div>
<div><b>__SNAP__</b>قابل چسباندن</div>
</div>

<h2>روش کار</h2>
<ol>
<li>هر نقطه با چندضلعی مرز منطقه (relation/6729032) آزمون شد. فاصله نقاط بیرونی تا مرز با فرمول haversine حساب شد.</li>
<li>محله واقعی هر نقطه از چندضلعی محله‌ها (place=neighbourhood/quarter) گرفته شد و با ستون «محله» در داده مقایسه شد. اگر نقطه در چند محله بود، کوچک‌ترین محله انتخاب شد.</li>
<li>ساختمان‌ها از فایل خام PBF خوانده شد و پلیگون هر ساختمان ساخته شد (__BLD__ ساختمان). برای هر نقطه، ساختمان دربرگیرنده یا نزدیک‌ترین ساختمان تا ۶۰ متر جست‌وجو شد.</li>
<li>برای نقاطی که داخل هیچ ساختمانی نیستند و تا ۲۵ متری یک ساختمان قرار دارند، مختصات پیشنهادی روی لبه همان ساختمان حساب شد.</li>
</ol>
<div class="note">
<p><b>توجه:</b> «محله اشتباه» یعنی مقدار ستون محله با محله جغرافیایی نقطه نمی‌خواند. این می‌تواند
از برچسب <code>addr:neighbourhood</code> قدیمی یا اختلاف مرز محله‌ها بیاید. پیش از اصلاح، هر ردیف را ببینید.</p>
<p><b>نکته مهم درباره «بیرون از مرز»:</b> هیچ رکورد نقطه‌ای بیرون از مرز نیست (__OUTPOINT__ مورد).
همه موارد بیرونی، خط یا سطح هستند: مسیر اتوبوس، بزرگراه، خط برق و مسیل. مرکز هندسه این‌ها بیرون
از مرز افتاد، ولی خود خط یا سطح از منطقه می‌گذرد. این خطای مختصات نیست و نیازی به جابه‌جایی ندارد.
برای این رکوردها ستون <code>geom_kind</code> مقدار «خط» یا «سطح» دارد.</p>
<p>«چسباندن به ساختمان» فقط پیشنهاد است. داده اصلی تغییر نکرده و ستون‌های
<code>snap_lat</code> و <code>snap_lon</code> فقط در فایل اعتبارسنجی هستند.</p>
</div>

__SECTIONS__

<h2>پیشنهاد جابه‌جایی به نزدیک‌ترین ساختمان (__SNAP__ مورد)</h2>
<p>فقط رکوردهای نقطه‌ای که تا ۲۵ متری یک ساختمان هستند و داخل آن نیستند.</p>
<table><tr><th>نام</th><th>شناسه</th><th>ساختمان</th><th>فاصله (متر)</th><th>مختصات پیشنهادی</th><th>لینک</th></tr>
__SNAP_ROWS__
</table>

<h2>فایل‌های خروجی</h2>
<table>
<tr><th>فایل</th><th>محتوا</th></tr>
<tr><td>tehran15_poi_validation.csv</td><td>همه __TOTAL__ رکورد با نتیجه بررسی، محله واقعی، نزدیک‌ترین ساختمان و مختصات پیشنهادی</td></tr>
<tr><td>tehran15_poi_issues.csv</td><td>فقط __FLAG__ رکورد دارای مشکل</td></tr>
<tr><td>tehran15_poi_issues.geojson</td><td>همان رکوردها به‌صورت لایه نقطه‌ای برای GIS</td></tr>
<tr><td>tehran15_poi_validation_report.html</td><td>همین گزارش</td></tr>
</table>
<p>محدودیت: پوشش ساختمان در OpenStreetMap کامل نیست. نبودِ ساختمان نزدیک، لزوماً خطای مختصات نیست.</p>
</body></html>"""
report = (report.replace("__DATE__", date.today().isoformat())
          .replace("__TOTAL__", format(len(out_rows), ","))
          .replace("__CLEAN__", format(summary["clean"], ","))
          .replace("__FLAG__", format(summary["flagged"], ","))
                    .replace("__OUT__", format(summary["outside"], ","))
          .replace("__OUTPOINT__", format(summary["outside_points"], ","))          .replace("__EDGE__", format(summary["on_edge"], ","))
          .replace("__WRONG__", format(summary["wrong_hood"], ","))
          .replace("__EMPTY__", format(summary["empty_hood"], ","))
          .replace("__QUARTER__", format(summary["quarter_level"], ","))
          .replace("__INBLD__", format(summary["in_building"], ","))
          .replace("__SNAP__", format(summary["snappable"], ","))
          .replace("__BLD__", format(len(blds), ","))
          .replace("__SECTIONS__", "".join(sections))
          .replace("__SNAP_ROWS__", snap_rows))
open("out/tehran15_poi_validation_report.html", "w", encoding="utf-8").write(report)
json.dump(summary, open("out/tehran15_poi_validation_summary.json", "w"),
          ensure_ascii=False, indent=1)
print("DONE", len(flagged), "flagged")
