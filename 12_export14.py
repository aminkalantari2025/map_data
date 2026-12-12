"""Export District 14 datasets v2: Excel workbook, interactive Leaflet map, HTML report.

Adds the deep layers built by 14_deep14.py: neighbourhoods, transit routes and
stops, all buildings, addresses, land use, full road network, street furniture
and the tag dictionary.
"""
import csv
import json
import html
import os
from collections import Counter, defaultdict
from datetime import date

from openpyxl import Workbook
from openpyxl.styles import Font, Alignment, PatternFill
from openpyxl.utils import get_column_letter

BASE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(BASE, "out14")
D14 = os.path.join(BASE, "data14")


def rd(name):
    path = os.path.join(OUT, name)
    if not os.path.exists(path):
        return []
    return list(csv.DictReader(open(path, encoding="utf-8-sig")))


rows = rd("region14_pois.csv")
streets = rd("region14_streets.csv")
buildings = rd("region14_buildings_all.csv")
addresses = rd("region14_addresses.csv")
landuse = rd("region14_landuse.csv")
roads = rd("region14_roads.csv")
furniture = rd("region14_furniture.csv")
routes = rd("region14_transit_routes.csv")
stops = rd("region14_transit_stops.csv")
def rd_json(name):
    path = os.path.join(OUT, name)
    if not os.path.exists(path):
        return {}
    return json.load(open(path))


stats = json.load(open(os.path.join(OUT, "stats.json")))
deep = json.load(open(os.path.join(OUT, "stats_deep.json")))
mahalle = json.load(open(os.path.join(OUT, "region14_mahalleh.geojson")))
clean = rd_json("region14_cleanup_report.json")
coverage = rd_json("coverage14.json")
access = rd_json("region14_access.json")
excluded = rd("region14_places_excluded.csv")
coverage_rows = rd("region14_coverage_mahalle.csv")
access_rows = rd("region14_access.csv")
population_rows = rd("region14_population.csv")
population14 = rd_json("population14.json")
official_pop = rd("region14_population_official.csv")
official_access = rd("region14_access_official.csv")
corridors = rd("region14_corridors.csv")
hotspots = rd("region14_corridor_hotspots.csv")
density_rows = rd("region14_density.csv")
walk_mahalle = rd("region14_walk_mahalle.csv")
walk_edges = rd("region14_walk_edges.csv")
green_rows = rd("region14_green.csv")
corr14 = rd_json("corridors14.json")
dens14 = rd_json("density14.json")
walk14 = rd_json("walk14.json")
green14 = rd_json("green14.json")
groups_d = dict(Counter(r["group"] for r in rows).most_common())
cats_d = Counter((r["group"], r["category"]) for r in rows).most_common()
mahalle_counts = clean.get("pois_per_mahalle") or deep["pois_per_mahalle"]
ACCESS_CLASSES = [("edu", "آموزش"), ("health", "سلامت"), ("green", "فضای سبز"),
                  ("daily", "خرید روزانه"), ("safety", "اداری و ایمنی"),
                  ("transit", "حمل‌ونقل عمومی")]

HDR = {
    "name": "نام", "name_en": "نام لاتین", "group": "گروه", "category": "نوع",
    "category_raw": "کد نوع", "lat": "عرض جغرافیایی", "lon": "طول جغرافیایی",
    "has_name": "دارای نام", "addr:street": "خیابان", "addr:housenumber": "پلاک",
    "addr:postcode": "کد پستی", "phone": "تلفن", "mobile": "موبایل",
    "contact:phone": "تلفن تماس", "website": "وبگاه", "contact:website": "وبگاه تماس",
    "email": "ایمیل", "contact:email": "ایمیل تماس", "opening_hours": "ساعت کاری",
    "operator": "بهره‌بردار", "brand": "برند", "cuisine": "نوع آشپزی", "capacity": "ظرفیت",
    "wheelchair": "دسترسی ویلچر", "religion": "دین", "denomination": "شاخه",
    "healthcare:speciality": "تخصص", "beds": "تعداد تخت", "description": "توضیح",
    "wikipedia": "ویکی‌پدیا", "wikidata": "ویکی‌داده", "internet_access": "اینترنت",
    "outdoor_seating": "فضای باز", "takeaway": "بیرون‌بر", "delivery": "ارسال",
    "area_m2": "مساحت (مترمربع)", "osm_id": "شناسه OSM", "other_tags": "سایر برچسب‌ها",
    "type": "نوع معبر", "highway": "کد معبر", "length_m": "طول (متر)", "lanes": "تعداد خط",
    "surface": "روسازی", "oneway": "یک‌طرفه", "maxspeed": "سرعت مجاز", "bridge": "پل",
    "tunnel": "تونل", "nahiye": "ناحیه", "mahalle": "محله",
    "nearest_stop": "نزدیک‌ترین ایستگاه", "nearest_stop_kind": "نوع ایستگاه",
    "nearest_stop_m": "فاصله تا ایستگاه (متر)",
    # deep layers
    "kind": "نوع", "code": "کد", "extra": "توضیح", "building": "کاربری ساختمان",
    "levels": "تعداد طبقه", "height": "ارتفاع", "amenity": "امکانات", "shop": "فروشگاه",
    "street": "خیابان", "housenumber": "پلاک", "postcode": "کد پستی", "city": "شهر",
    "place": "محل", "landuse": "کاربری زمین", "natural": "طبیعی", "leisure": "فراغت",
    "access": "دسترسی", "width": "عرض", "sidewalk": "پیاده‌رو", "lit": "روشنایی",
    "smoothness": "کیفیت سطح", "ref": "شماره خط", "route": "نوع مسیر", "from": "مبدأ",
    "to": "مقصد", "network": "شبکه", "length_km": "طول (کیلومتر)",
    "stops_declared": "تعداد ایستگاه ثبت‌شده", "stops_in_region": "ایستگاه در منطقه",
    "shelter": "سرپناه", "level_fa": "سطح", "area_km2": "مساحت (کیلومترمربع)",
    "count": "تعداد", "top_values": "پرتکرارترین مقدارها", "key": "کلید",
    "status": "وضعیت", "exclude_reason": "دلیل حذف", "quality_flag": "هشدار کیفیت",
    "footprint_pct": "سهم بنا از مساحت (٪)", "buildings_per_km2": "ساختمان در کیلومترمربع",
    "building_area_m2": "مساحت بنا (مترمربع)", "addresses": "تعداد آدرس",
    "residential_landuse_m2": "مساحت مسکونی (مترمربع)", "pois": "تعداد مکان",
}
for _k, _l in ACCESS_CLASSES:
    HDR[f"{_k}_count"] = f"تعداد {_l}"
    HDR[f"{_k}_per_km2"] = f"{_l} در کیلومترمربع"
    HDR[f"{_k}_per_1000"] = f"{_l} در هر ۱٬۰۰۰ نفر"
    HDR[f"{_k}_nearest_m"] = f"فاصله تا نزدیک‌ترین {_l} (متر)"
    HDR[f"{_k}_share15"] = f"سهم منطقه ۱۵ دقیقه‌ای {_l} (٪)"
HDR.update({"population": "جمعیت", "pop_density_km2": "تراکم جمعیت (نفر در کیلومترمربع)",
            "official_sources": "محله رسمی و سهم مساحت", "census_1395": "سرشماری ۱۳۹۵"})

COLS = ["name", "name_en", "category", "category_raw", "nahiye", "mahalle", "lat", "lon",
        "addr:street", "addr:housenumber", "phone", "mobile", "website", "email",
        "opening_hours", "operator", "brand", "cuisine", "wheelchair", "area_m2",
        "nearest_stop", "nearest_stop_kind", "nearest_stop_m", "description", "wikipedia",
        "wikidata", "osm_id", "other_tags"]
SCOLS = ["name", "name_en", "type", "highway", "length_m", "lanes", "surface", "oneway",
         "maxspeed", "bridge", "tunnel", "lat", "lon", "osm_id"]
BCOLS = ["name", "building", "levels", "height", "area_m2", "amenity", "shop",
         "addr:street", "addr:housenumber", "lat", "lon", "osm_id"]
ACOLS = ["street", "housenumber", "postcode", "city", "place", "name", "lat", "lon", "osm_id"]
LCOLS = ["type", "name", "area_m2", "landuse", "natural", "leisure", "access", "lat", "lon", "osm_id"]
RCOLS = ["name", "name_en", "type", "highway", "length_m", "lanes", "surface", "width",
         "maxspeed", "oneway", "sidewalk", "lit", "bridge", "tunnel", "access",
         "smoothness", "osm_id"]
TRCOLS = ["ref", "route", "name", "from", "to", "operator", "network", "length_km",
          "stops_declared", "stops_in_region", "osm_id"]
STCOLS = ["name", "kind", "operator", "ref", "shelter", "lat", "lon", "osm_id"]
FCOLS = ["kind", "code", "name", "extra", "lat", "lon", "osm_id"]

HEAD_FILL = PatternFill("solid", fgColor="1F4E78")
HEAD_FONT = Font(color="FFFFFF", bold=True, size=11)


def sheet(wb, title, cols, data):
    ws = wb.create_sheet(title[:31])
    ws.sheet_view.rightToLeft = True
    ws.freeze_panes = "A2"
    for i, c in enumerate(cols, 1):
        cell = ws.cell(row=1, column=i, value=HDR.get(c, c))
        cell.fill = HEAD_FILL
        cell.font = HEAD_FONT
        cell.alignment = Alignment(horizontal="center", vertical="center")
        ws.column_dimensions[get_column_letter(i)].width = 28 if c in (
            "name", "other_tags", "description", "top_values") else 16
    for r_i, rec in enumerate(data, 2):
        for c_i, c in enumerate(cols, 1):
            v = rec.get(c, "")
            if c in ("lat", "lon", "area_m2", "length_m", "nearest_stop_m", "length_km",
                     "area_km2", "height", "levels") and v not in ("", None):
                try:
                    v = float(v)
                except ValueError:
                    pass
            ws.cell(row=r_i, column=c_i, value=v)
    ws.auto_filter.ref = f"A1:{get_column_letter(len(cols))}{len(data) + 1}"
    return ws


def kpi_sheet(wb):
    ws = wb.create_sheet("خلاصه")
    ws.sheet_view.rightToLeft = True
    ws.column_dimensions["A"].width = 50
    ws.column_dimensions["B"].width = 24
    ws["A1"] = "استخراج داده‌های منطقه ۱۴ شهرداری تهران — نسخه گسترده"
    ws["A1"].font = Font(bold=True, size=16, color="1F4E78")
    ws.merge_cells("A1:C1")
    meta = [
        ("مساحت محدوده (کیلومترمربع)", stats["boundary_km2"]),
        ("مرکز تقریبی", "۳۵٫۶۶ شمالی، ۵۱٫۴۸ شرقی"),
        ("تاریخ استخراج", date.today().isoformat()),
        ("منبع داده", "OpenStreetMap — API رسمی، رابطه مرزی ۶۷۲۹۰۳۳"),
        ("تعداد مکان پس از پاک‌سازی", len(rows)),
        ("رکورد ورودی خام", clean.get("input", deep["pois"])),
        ("رکورد حذف‌شده (غیرمکان یا تکراری)", clean.get("excluded", 0)),
        ("جمعیت منطقه (برآورد شهرداری)", population14.get("population_total", 0)),
        ("تعداد محله رسمی", population14.get("official_mahalle", 0)),
        ("مکان‌های دارای نام", sum(1 for r in rows if r["name"].strip())),
        ("مکان‌های دارای محله", sum(1 for r in rows if r.get("mahalle"))),
        ("تعداد محله", deep["mahalle"]),
        ("تعداد ناحیه", deep["nahiye"]),
        ("تعداد ساختمان", deep["buildings"]),
        ("ساختمان دارای نام", deep["named_buildings"]),
        ("مساحت کل ساختمان (مترمربع)", deep["building_area_m2"]),
        ("نقاط آدرس", deep["addresses"]),
        ("قطعه کاربری زمین", deep["landuse_polygons"]),
        ("مساحت کاربری زمین (کیلومترمربع)", round(deep["landuse_area_m2"] / 1e6, 2)),
        ("مساحت فضای سبز (کیلومترمربع)", round(deep["green_area_m2"] / 1e6, 2)),
        ("قطعه معبر", deep["roads"]),
        ("طول کل معابر (کیلومتر)", deep["road_km"]),
        ("طول معابر نام‌دار (کیلومتر)", deep["named_road_km"]),
        ("تجهیزات شهری ثبت‌شده", sum(deep["furniture"].values())),
        ("ایستگاه حمل‌ونقل", deep["transit_stops"]),
        ("ایستگاه مترو", deep["transit_metro"]),
        ("خط حمل‌ونقل عمومی", deep["transit_routes"]),
        ("کلید برچسب یکتا", deep["tag_keys"]),
        ("قطعه خیابان (نسخه قبلی)", stats["streets"]),
        ("رکوردهای دارای تلفن", stats["with_phone"]),
        ("رکوردهای دارای وبگاه", stats["with_web"]),
        ("رکوردهای دارای ساعت کاری", stats["with_hours"]),
        ("رکوردهای دارای آدرس", stats["with_addr"]),
    ]
    r0 = 3
    ws.cell(row=r0, column=1, value="مشخصات کلی").font = Font(bold=True, size=12)
    for i, (k, v) in enumerate(meta, r0 + 1):
        ws.cell(row=i, column=1, value=k).font = Font(bold=True)
        ws.cell(row=i, column=2, value=v)

    start = r0 + len(meta) + 3
    ws.cell(row=start, column=1, value="تعداد رکورد به تفکیک گروه").font = Font(bold=True, size=12)
    for j, h in enumerate(("گروه", "تعداد"), 1):
        c = ws.cell(row=start + 1, column=j, value=h)
        c.fill, c.font = HEAD_FILL, HEAD_FONT
    for i, (g, n) in enumerate(groups_d.items(), start + 2):
        ws.cell(row=i, column=1, value=g)
        ws.cell(row=i, column=2, value=n)

    start2 = start + len(groups_d) + 5
    ws.cell(row=start2, column=1, value="تعداد مکان به تفکیک محله").font = Font(bold=True, size=12)
    for j, h in enumerate(("محله", "تعداد مکان"), 1):
        c = ws.cell(row=start2 + 1, column=j, value=h)
        c.fill, c.font = HEAD_FILL, HEAD_FONT
    for i, (m, n) in enumerate(mahalle_counts.items(), start2 + 2):
        ws.cell(row=i, column=1, value=m)
        ws.cell(row=i, column=2, value=n)

    start3 = start2 + len(mahalle_counts) + 5
    ws.cell(row=start3, column=1, value="کاربری زمین (بر اساس مساحت)").font = Font(bold=True, size=12)
    for j, h in enumerate(("کاربری", "تعداد قطعه", "مساحت (مترمربع)"), 1):
        c = ws.cell(row=start3 + 1, column=j, value=h)
        c.fill, c.font = HEAD_FILL, HEAD_FONT
    for i, l in enumerate(deep["landuse_breakdown"], start3 + 2):
        ws.cell(row=i, column=1, value=l["type"])
        ws.cell(row=i, column=2, value=l["count"])
        ws.cell(row=i, column=3, value=l["area_m2"])
    return ws


wb = Workbook()
wb.remove(wb.active)
kpi_sheet(wb)

by_group = defaultdict(list)
for r in rows:
    by_group[r["group"]].append(r)
for g in groups_d:
    data = by_group.get(g, [])
    if data:
        sheet(wb, g, COLS, data)
sheet(wb, "همه مکان‌ها", COLS, rows)
sheet(wb, "مکان‌های حذف‌شده", ["name", "group", "category", "osm_id", "exclude_reason"],
      excluded)
sheet(wb, "پوشش ساختمان", ["mahalle", "area_km2", "buildings", "building_area_m2",
                            "footprint_pct", "buildings_per_km2", "addresses",
                            "residential_landuse_m2"], coverage_rows)
sheet(wb, "دسترسی محله", ["mahalle", "nahiye", "area_km2", "population",
                          "pop_density_km2", "pois"]
      + [f"{k}_{s}" for k, _l in ACCESS_CLASSES
         for s in ("count", "per_km2", "per_1000", "nearest_m", "share15")], access_rows)
sheet(wb, "جمعیت محله", ["mahalle", "area_km2", "population", "pop_density_km2",
                          "official_coverage_pct", "population_footprint",
                          "population_floor", "method", "official_sources"], population_rows)
sheet(wb, "جمعیت و سرانه رسمی", ["mahalle", "area_km2", "population", "pop_density_km2"]
      + [f"{k}_{s}" for k, _l in ACCESS_CLASSES
         for s in ("count", "per_1000", "nearest_m", "share15")], official_access)
sheet(wb, "کریدور تجاری", ["street", "length_km", "shops", "shops_per_km", "food",
                          "road_class", "mahalle", "top_categories", "share_pct"], corridors)
sheet(wb, "خوشه تجاری", ["cell", "shops", "mahalle", "top_categories", "lat", "lon"], hotspots)
sheet(wb, "تراکم و کاربری", ["mahalle", "area_km2", "population", "buildings",
                            "buildings_per_km2", "footprint_km2", "footprint_pct",
                            "far_low", "far_est", "levels_known_pct", "floor_per_person_m2",
                            "floor_per_person_m2_low",
                            "residential_km2", "commercial_km2", "industrial_km2",
                            "green_km2", "military_km2"], density_rows)
sheet(wb, "گلوگاه پیاده", ["mahalle", "population", "segments", "segments_per_km2",
                           "mean_betweenness", "max_betweenness", "bottleneck_segments",
                           "bottleneck_per_km2"], walk_mahalle)
sheet(wb, "قطعات پیاده", ["street", "highway", "length_m", "betweenness",
                          "bottleneck", "lat", "lon"], walk_edges)
sheet(wb, "فضای سبز", ["mahalle", "area_km2", "population", "green_km2",
                        "green_share_pct", "green_m2_per_person",
                        "people_within_300m_pct", "meets_standard",
                        "vegetation_share_pct"], green_rows)
sheet(wb, "خیابان‌ها", SCOLS, streets)
sheet(wb, "معابر کامل", RCOLS, roads)
sheet(wb, "ساختمان‌ها", BCOLS, buildings)
sheet(wb, "آدرس‌ها", ACOLS, addresses)
sheet(wb, "کاربری زمین", LCOLS, landuse)
sheet(wb, "خطوط حمل‌ونقل", TRCOLS, routes)
sheet(wb, "ایستگاه‌ها", STCOLS, stops)
sheet(wb, "تجهیزات شهری", FCOLS, furniture)
wb.save(os.path.join(OUT, "region14_pois.xlsx"))
print("xlsx sheets:", len(wb.sheetnames), flush=True)

# ------------------------------------------------------------------ map
pts = [[float(r["lat"]), float(r["lon"]), r["name"] or "(بدون نام)", r["category"],
        r["group"], r["phone"] or r["mobile"] or r["contact:phone"],
        r["website"] or r["contact:website"], r["osm_id"],
        r.get("mahalle", ""), r.get("nahiye", ""), r.get("opening_hours", "")]
       for r in rows]
groups = list(stats["groups"])
colors = ["#e6194b", "#3cb44b", "#ffe119", "#4363d8", "#f58231", "#911eb4", "#46f0f0",
          "#f032e6", "#bcf60c", "#fabebe", "#008080", "#e6beff", "#9a6324", "#fffac8",
          "#800000", "#aaffc3", "#808000", "#ffd8b1", "#000075", "#808080"]
cmap = {g: colors[i % len(colors)] for i, g in enumerate(groups)}
boundary = json.load(open(os.path.join(D14, "boundary_14.geojson")))
center = [35.665, 51.484]
route_colors = {"bus": "#2e86de", "subway": "#c0392b", "tram": "#8e44ad",
                "trolleybus": "#16a085", "light_rail": "#d35400"}

map_html = """<!DOCTYPE html>
<html lang="fa" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>نقشه داده‌های منطقه ۱۴ تهران</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<link rel="stylesheet" href="https://unpkg.com/leaflet.markercluster@1.5.3/dist/MarkerCluster.css">
<link rel="stylesheet" href="https://unpkg.com/leaflet.markercluster@1.5.3/dist/MarkerCluster.Default.css">
<style>
body{margin:0;font-family:Tahoma,sans-serif;background:#f5f6f8}
#head{padding:10px 16px;background:#1f4e78;color:#fff}
#head b{font-size:17px}
#bar{padding:6px 16px;background:#fff;border-bottom:1px solid #ddd;font-size:12px;max-height:120px;overflow:auto}
#bar label{display:inline-block;margin:2px 0 2px 14px;white-space:nowrap;cursor:pointer}
#map{height:calc(100vh - 168px)}
.dot{display:inline-block;width:11px;height:11px;border-radius:50%;margin-left:5px}
.pop{font-size:12px;line-height:1.7;max-width:280px}
.pop b{font-size:13px}
#tools{padding:5px 16px;background:#eef3f9;font-size:12px;border-bottom:1px solid #ddd}
#tools button{margin-left:6px;font-family:inherit;font-size:12px;cursor:pointer}
.mlabel{background:transparent;border:none;box-shadow:none;font-size:10px;color:#3d2f8f;white-space:nowrap;text-shadow:0 0 2px #fff,0 0 3px #fff;font-weight:bold}
</style></head><body>
<div id="head"><b>داده‌های منطقه ۱۴ شهرداری تهران</b> &nbsp;|&nbsp; __N__ مکان &nbsp;|&nbsp; __M__ محله &nbsp;|&nbsp; __R__ خط حمل‌ونقل &nbsp;|&nbsp; منبع: OpenStreetMap</div>
<div id="tools">
<button onclick="toggleHeat()">نقشه حرارتی</button>
<button onclick="toggleMahalle()">مرز محله‌ها</button>
<button onclick="toggleRoutes()">خطوط حمل‌ونقل</button>
<button onclick="toggleStops()">ایستگاه‌ها</button>
<button onclick="map.setView([35.665,51.484],14)">بازنشانی نما</button>
<span id="hint" style="color:#666"></span>
</div>
<div id="bar"></div><div id="map"></div>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script src="https://unpkg.com/leaflet.markercluster@1.5.3/dist/leaflet.markercluster.js"></script>
<script src="https://unpkg.com/leaflet.heat@0.2.0/dist/leaflet-heat.js"></script>
<script>
var DATA=__DATA__, COL=__COL__, BD=__BD__, MAH=__MAH__, ROUTES=__ROUTES__, STOPS=__STOPS__, RC=__RC__;
var map=L.map('map').setView(__CENTER__,14);
var ESRI='https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}';
var ESRI_ATTR='Tiles &copy; Esri &mdash; Source: Esri, Maxar, Earthstar Geographics';
var base=L.tileLayer(ESRI,{maxZoom:19,attribution:ESRI_ATTR}).addTo(map);
var bd=L.geoJSON(BD,{style:{color:'#c0392b',weight:3,fill:false,dashArray:'6 4'}}).addTo(map);
map.fitBounds(bd.getBounds());
var cluster=L.markerClusterGroup({chunkedLoading:true,maxClusterRadius:48});
map.addLayer(cluster);
var markers={}, active={};
var bar=document.getElementById('bar');
Object.keys(COL).forEach(function(g){
  active[g]=true;
  var l=document.createElement('label');
  l.innerHTML='<input type="checkbox" checked data-g="'+g+'"><span class="dot" style="background:'+COL[g]+'"></span>'+g;
  l.querySelector('input').onchange=function(e){active[g]=e.target.checked;draw();};
  bar.appendChild(l);
});
DATA.forEach(function(d,i){
  var m=L.circleMarker([d[0],d[1]],{radius:4,color:COL[d[4]],weight:1,fillColor:COL[d[4]],fillOpacity:.85});
  m.bindPopup('<div class="pop"><b>'+(d[2]||'(بدون نام)')+'</b><br>'+d[3]+' — '+d[4]+
    (d[8]?'<br>محله: '+d[8]:'')+(d[9]?' — ناحیه: '+d[9]:'')+
    (d[10]?'<br>ساعت کاری: '+d[10]:'')+
    (d[5]?'<br>تلفن: '+d[5]:'')+(d[6]?'<br>وبگاه: '+d[6]:'')+'<br>'+d[7]+'</div>');
  markers[i]=m; m._g=d[4];
});
function draw(){
  cluster.clearLayers();
  for(var i in markers){ if(active[markers[i]._g]) cluster.addLayer(markers[i]); }
}
draw();

var heat=L.heatLayer(DATA.map(function(d){return [d[0],d[1],1];}),{radius:22,blur:18,maxZoom:16,minOpacity:.25});
var heatOn=false;
function toggleHeat(){ heatOn=!heatOn; if(heatOn){map.addLayer(heat); if(map.hasLayer(cluster))map.removeLayer(cluster);} else {map.removeLayer(heat); map.addLayer(cluster);} }

var mahLabels=L.layerGroup();
var mahLayer=L.geoJSON(MAH,{style:{color:'#6c5ce7',weight:1.4,fillColor:'#a29bfe',fillOpacity:.07},
  onEachFeature:function(f,l){l.bindTooltip(f.properties.name+' ('+f.properties.level_fa+')',{sticky:true});
    var c=l.getBounds().getCenter();
    mahLabels.addLayer(L.marker(c,{icon:L.divIcon({className:'mlabel',html:f.properties.name,iconSize:null}),interactive:false}));}});
var mahOn=false;
function toggleMahalle(){ mahOn=!mahOn;
  if(mahOn){map.addLayer(mahLayer); map.addLayer(mahLabels);} else {map.removeLayer(mahLayer); map.removeLayer(mahLabels);} }

var routeLayer=L.geoJSON(ROUTES,{style:function(f){return {color:RC[f.properties.route]||'#2e86de',weight:2.5,opacity:.8};},
  onEachFeature:function(f,l){var p=f.properties;l.bindPopup('<div class="pop"><b>خط '+p.ref+'</b><br>'+p.from+' ← '+p.to+'<br>'+(p.operator||'')+'<br>طول: '+p.length_km+' کیلومتر</div>');}});
var routesOn=false;
function toggleRoutes(){ routesOn=!routesOn; if(routesOn)map.addLayer(routeLayer); else map.removeLayer(routeLayer); }

var stopLayer=L.layerGroup(STOPS.map(function(s){
  return L.circleMarker([s.lat,s.lon],{radius:5,color:'#fff',weight:1.5,fillColor:s.kind==='مترو'?'#c0392b':'#0984e3',fillOpacity:.95})
    .bindPopup('<div class="pop"><b>'+s.name+'</b><br>'+s.kind+(s.operator?'<br>'+s.operator:'')+'</div>');}));
var stopsOn=false;
function toggleStops(){ stopsOn=!stopsOn; if(stopsOn)map.addLayer(stopLayer); else map.removeLayer(stopLayer); }
</script></body></html>"""

stop_payload = [{"name": s["name"], "kind": s["kind"], "operator": s["operator"],
                 "lat": float(s["lat"]), "lon": float(s["lon"])} for s in stops if s["name"]]
route_geo = json.load(open(os.path.join(OUT, "region14_transit_routes.geojson")))
map_html = (map_html.replace("__DATA__", json.dumps(pts, ensure_ascii=False))
            .replace("__COL__", json.dumps(cmap, ensure_ascii=False))
            .replace("__BD__", json.dumps(boundary, ensure_ascii=False))
            .replace("__MAH__", json.dumps(mahalle, ensure_ascii=False))
            .replace("__ROUTES__", json.dumps(route_geo, ensure_ascii=False))
            .replace("__STOPS__", json.dumps(stop_payload, ensure_ascii=False))
            .replace("__RC__", json.dumps(route_colors, ensure_ascii=False))
            .replace("__CENTER__", json.dumps(center))
            .replace("__N__", format(len(pts), ","))
            .replace("__M__", format(deep["mahalle"], ","))
            .replace("__R__", format(deep["transit_routes"], ",")))
open(os.path.join(OUT, "region14_map.html"), "w", encoding="utf-8").write(map_html)


# ------------------------------------------------------------------ report
def bar_css(n, mx):
    return f'<div style="background:#1f4e78;height:14px;width:{max(2, round(n / mx * 100))}%;border-radius:3px"></div>'


gmax = max(groups_d.values())
grows = "".join(f"<tr><td>{html.escape(g)}</td><td>{n:,}</td><td style='width:42%'>{bar_css(n, gmax)}</td></tr>"
                for g, n in groups_d.items())
cmax = cats_d[0][1]
crows = "".join(f"<tr><td>{html.escape(g)}</td><td>{html.escape(c)}</td><td>{n:,}</td>"
                f"<td style='width:32%'>{bar_css(n, cmax)}</td></tr>"
                for (g, c), n in cats_d[:40])
smax = stats["top_streets"][0][1] if stats["top_streets"] else 1
srows = "".join(f"<tr><td>{i}</td><td>{html.escape(n)}</td><td>{round(l / 1000, 2)}</td>"
                f"<td style='width:32%'>{bar_css(l, smax)}</td></tr>"
                for i, (n, l) in enumerate(stats["top_streets"], 1))
mmax = max(mahalle_counts.values()) if mahalle_counts else 1
mrows = "".join(f"<tr><td>{html.escape(m)}</td><td>{n:,}</td>"
                f"<td style='width:40%'>{bar_css(n, mmax)}</td></tr>"
                for m, n in mahalle_counts.items())
reason_rows = "".join(f"<tr><td>{html.escape(k)}</td><td>{v:,}</td></tr>"
                      for k, v in clean.get("excluded_by_reason", {}).items())
fix_rows = "".join(f"<tr><td>{html.escape(k)}</td><td>{v:,}</td></tr>"
                   for k, v in clean.get("label_fixes", {}).items())
cov_rows = "".join(f"<tr><td>{html.escape(r['mahalle'])}</td><td>{r['buildings']}</td>"
                   f"<td>{r['footprint_pct']}</td><td>{r['buildings_per_km2']}</td>"
                   f"<td>{r['addresses']}</td></tr>"
                   for r in coverage_rows)
def acc_cells(r):
    return "".join(f"<td>{r[f'{k}_count']}</td><td>{r[f'{k}_per_1000']}</td>"
                   f"<td>{r[f'{k}_share15']}٪</td>" for k, _l in ACCESS_CLASSES)


acc_rows = "".join(f"<tr><td>{html.escape(r['mahalle'])}</td><td>{r['area_km2']}</td>"
                   + acc_cells(r) + "</tr>" for r in access_rows)
acc_head = "".join(f"<th>{l} (تعداد)</th><th>{l} (سرانه)</th><th>{l} (۱۵ دقیقه)</th>"
                   for _k, l in ACCESS_CLASSES)
pop_rows = "".join(f"<tr><td>{html.escape(r['mahalle'])}</td>"
                    f"<td>{(format(int(r['population']), ',') if r['population'] else '—')}</td>"
                    f"<td>{(format(int(r['pop_density_km2']), ',') if r['pop_density_km2'] else '—')}</td>"
                    f"<td>{r['official_coverage_pct']}٪</td>"
                    f"<td>{html.escape(r['official_sources'])}</td></tr>"
                    for r in population_rows)
off_rows = "".join(f"<tr><td>{html.escape(r['mahalle'])}</td><td>{int(r['population']):,}</td>"
                   f"<td>{int(r['pop_density_km2']):,}</td><td>{r['edu_count']}</td>"
                   f"<td>{r['edu_per_1000']}</td><td>{r['health_per_1000']}</td>"
                   f"<td>{r['green_per_1000']}</td><td>{r['transit_per_1000']}</td></tr>"
                   for r in official_access)
wc = population14.get("weight_comparison", {})
corr_rows = "".join(f"<tr><td>{i}</td><td>{html.escape(r['street'])}</td><td>{r['length_km']}</td>"
                    f"<td>{r['shops']}</td><td>{r['shops_per_km']}</td>"
                    f"<td>{html.escape(r['mahalle'])}</td>"
                    f"<td>{html.escape(r['top_categories'])}</td></tr>"
                    for i, r in enumerate(corridors, 1))
hot_rows = "".join(f"<tr><td>{html.escape(r['mahalle'])}</td><td>{r['shops']}</td>"
                   f"<td>{html.escape(r['top_categories'])}</td>"
                   f"<td>{r['lat']}, {r['lon']}</td></tr>" for r in hotspots[:10])
dens_html = "".join(f"<tr><td>{html.escape(r['mahalle'])}</td><td>{r['buildings']}</td>"
                    f"<td>{r['buildings_per_km2']}</td><td>{r['footprint_pct']}</td>"
                    f"<td>{r['far_low']} – {r['far_est']}</td>"
                    f"<td>{r['levels_known_pct']}٪</td>"
                    f"<td>{r['floor_per_person_m2_low']} – {r['floor_per_person_m2']}</td>"
                    f"<td>{r['residential_km2']}</td></tr>" for r in density_rows)
walk_html = "".join(f"<tr><td>{html.escape(r['mahalle'])}</td><td>{r['segments']}</td>"
                    f"<td>{r['bottleneck_segments']}</td><td>{r['bottleneck_per_km2']}</td>"
                    f"<td>{float(r['mean_betweenness']):.5f}</td></tr>"
                    for r in walk_mahalle[:15])
wstreet_html = "".join(f"<tr><td>{i}</td><td>{html.escape(t['street'])}</td>"
                       f"<td>{t['score']}</td></tr>"
                       for i, t in enumerate(walk14.get("top_bottleneck_streets", []), 1))
green_html = "".join(f"<tr><td>{html.escape(r['mahalle'])}</td><td>{r['green_km2']}</td>"
                     f"<td>{r['green_share_pct']}</td><td>{r['green_m2_per_person']}</td>"
                     f"<td>{r['vegetation_share_pct']}٪</td>"
                     f"<td>{r['people_within_300m_pct']}٪</td>"
                     f"<td>{r['meets_standard']}</td></tr>" for r in green_rows)
dist_rows = "".join(f"<tr><td>{v['label']}</td><td>{v['total']:,}</td>"
                    f"<td>{v['per_1000']}</td></tr>"
                    for v in access.get("district", {}).values())
lrows = "".join(f"<tr><td>{html.escape(l['type'])}</td><td>{l['count']:,}</td>"
                f"<td>{l['area_m2'] / 1e6:.2f}</td></tr>" for l in deep["landuse_breakdown"][:20])
xrows = "".join(f"<tr><td>{html.escape(k)}</td><td>{v:,.1f}</td></tr>"
                for k, v in deep["road_km_by_type"].items())
trows = "".join(f"<tr><td>{html.escape(r['ref'])}</td><td>{html.escape(r['from'])} ← {html.escape(r['to'])}</td>"
                f"<td>{html.escape(r['operator'])}</td><td>{r['length_km']}</td>"
                f"<td>{r['stops_declared']}</td></tr>" for r in routes[:40])
frows = "".join(f"<tr><td>{html.escape(k)}</td><td>{v:,}</td></tr>"
                for k, v in deep["furniture"].items())

report = f"""<!DOCTYPE html><html lang="fa" dir="rtl"><head><meta charset="utf-8">
<title>گزارش داده‌های منطقه ۱۴ تهران</title>
<style>
body{{font-family:Tahoma,sans-serif;max-width:1040px;margin:0 auto;padding:24px;line-height:1.9;color:#222}}
h1{{color:#1f4e78;border-bottom:3px solid #1f4e78;padding-bottom:8px}}
h2{{color:#1f4e78;margin-top:32px}}
table{{width:100%;border-collapse:collapse;font-size:13px;margin:12px 0}}
th{{background:#1f4e78;color:#fff;padding:7px;text-align:right}}
td{{padding:6px 7px;border-bottom:1px solid #e3e3e3}}
tr:nth-child(even){{background:#f7f9fc}}
.kpi{{display:flex;flex-wrap:wrap;gap:12px;margin:18px 0}}
.kpi div{{background:#eef3f9;border-right:4px solid #1f4e78;padding:10px 14px;border-radius:4px;min-width:140px}}
.kpi b{{display:block;font-size:22px;color:#1f4e78}}
.note{{background:#fff8e1;border-right:4px solid #f0ad4e;padding:12px 16px;border-radius:4px}}
</style></head><body>
<h1>استخراج داده‌های منطقه ۱۴ شهرداری تهران</h1>
<p>تاریخ تهیه: {date.today().isoformat()} — منبع: OpenStreetMap</p>
<div class="kpi">
<div><b>{len(rows):,}</b>مکان پاک‌شده</div>
<div><b>{clean.get('excluded', 0):,}</b>رکورد حذف‌شده</div>
<div><b>{deep['buildings']:,}</b>ساختمان</div>
<div><b>{deep['roads']:,}</b>قطعه معبر</div>
<div><b>{deep['mahalle']:,}</b>محله</div>
<div><b>{deep['transit_routes']:,}</b>خط حمل‌ونقل</div>
<div><b>{deep['addresses']:,}</b>نقطه آدرس</div>
</div>
<h2>۱. روش کار</h2>
<p>مرز منطقه ۱۴ از رابطه اداری ۶۷۲۹۰۳۳ گرفته شد. کادر محدوده در ۲۴ قطعه از API رسمی
OpenStreetMap دانلود شد (۶۰٫۵ هزار نقطه، ۱۳٫۲ هزار راه و ۲۴۲ رابطه). سپس ۱۵۹ رابطه کامل
(مرز ناحیه و محله، خطوط اتوبوس و مترو، ایستگاه‌ها) جداگانه از API دانلود شد. هر عارضه با
هندسه واقعی بر مرز منطقه برش خورد، دسته‌بندی و تکراری‌ها حذف شدند.</p>
<h2>۲. مکان‌ها به تفکیک گروه</h2>
<table><tr><th>گروه</th><th>تعداد</th><th>سهم</th></tr>{grows}</table>
<h2>۳. پرتکرارترین انواع</h2>
<table><tr><th>گروه</th><th>نوع</th><th>تعداد</th><th>نمودار</th></tr>{crows}</table>
<h2>۴. محله‌ها</h2>
<p>مرز {deep['mahalle']} محله و {deep['nahiye']} ناحیه از رابطه‌های اداری سطح ۱۰ و ۱۱
بازسازی شد. هر مکان به محله و ناحیه خود نسبت داده شد ({deep['pois_with_mahalle']:,} مکان).</p>
<table><tr><th>محله</th><th>تعداد مکان</th><th>نمودار</th></tr>{mrows}</table>
<h2>۵. کاربری زمین</h2>
<table><tr><th>کاربری</th><th>تعداد قطعه</th><th>مساحت (کیلومترمربع)</th></tr>{lrows}</table>
<h2>۶. شبکه معابر</h2>
<p>طول کل معابر داخل مرز: {deep['road_km']:,} کیلومتر ({deep['named_road_km']:,} کیلومتر نام‌دار).</p>
<table><tr><th>نوع معبر</th><th>طول (کیلومتر)</th></tr>{xrows}</table>
<h2>۷. خیابان‌های اصلی</h2>
<table><tr><th>#</th><th>نام خیابان</th><th>طول (کیلومتر)</th><th></th></tr>{srows}</table>
<h2>۸. حمل‌ونقل عمومی</h2>
<p>{deep['transit_stops']} ایستگاه (از جمله {deep['transit_metro']} ایستگاه مترو) و
{deep['transit_routes']} خط اتوبوس/مترو که از منطقه می‌گذرند.</p>
<table><tr><th>خط</th><th>مبدأ ← مقصد</th><th>بهره‌بردار</th><th>طول (km)</th><th>ایستگاه ثبت‌شده</th></tr>{trows}</table>
<h2>۹. تجهیزات شهری</h2>
<table><tr><th>نوع</th><th>تعداد</th></tr>{frows}</table>
<h2>۱۰. ساختمان‌ها و آدرس‌ها</h2>
<p>{deep['buildings']:,} ساختمان با مساحت {deep['building_area_m2'] / 1e6:.2f} کیلومترمربع
({deep['named_buildings']:,} ساختمان نام‌دار) و {deep['addresses']:,} نقطه آدرس
({deep['addresses_with_street']:,} با نام خیابان) استخراج شد.</p>
<h2>۱۱. کیفیت داده</h2>
<table>
<tr><th>شاخص</th><th>تعداد رکورد</th></tr>
<tr><td>مکان دارای شماره تلفن</td><td>{clean.get('with_phone', stats['with_phone']):,}</td></tr>
<tr><td>مکان دارای وبگاه</td><td>{clean.get('with_web', stats['with_web']):,}</td></tr>
<tr><td>مکان دارای ساعت کاری</td><td>{clean.get('with_hours', stats['with_hours']):,}</td></tr>
<tr><td>مکان دارای آدرس</td><td>{clean.get('with_addr', stats['with_addr']):,}</td></tr>
<tr><td>مکان بدون نام</td><td>{clean.get('unnamed_kept', 0):,}</td></tr>
<tr><td>کلید برچسب یکتا در داده</td><td>{deep['tag_keys']:,}</td></tr>
</table>
<h2>۱۲. پاک‌سازی و اعتبارسنجی مکان‌ها</h2>
<p>از {clean.get('input', deep['pois']):,} رکورد خام، {clean.get('excluded', 0):,} رکورد حذف شد و
{len(rows):,} مکان ماند. سکوهای ایستگاه در لایه حمل‌ونقل هستند، پوشش زمین بدون نام عارضه است نه مکان،
و مرز محله در لایه محله‌ها دوباره تکرار شده بود. {len(clean.get('duplicates', []))} مورد تکراری گره/چندضلعی
(همان نام و همان نوع در فاصله کمتر از ۱۰۰ متر) حذف شد.</p>
<table><tr><th>دلیل حذف</th><th>تعداد</th></tr>{reason_rows}</table>
<p>برچسب‌های نادرست اصلاح شد: «محل عبادت christian» به «محل عبادت» با ستون دین جداگانه،
«shelte» به پناهگاه و «صناعتی» به «صنعتی» تبدیل شد.</p>
<table><tr><th>اصلاح برچسب</th><th>تعداد</th></tr>{fix_rows}</table>
<h2>۱۳. پوشش ساختمان و آدرس</h2>
<p>{coverage.get('building_footprints_kept', 0):,} ساختمان با مساحت
{coverage.get('raw_area_m2', 0) / 1e6:.2f} کیلومترمربع، یعنی
{coverage.get('footprint_share_pct', 0)} درصد از مساحت منطقه و
{coverage.get('buildings_per_km2', 0)} ساختمان در هر کیلومترمربع. این عدد برای بافت شهری تهران کم است.</p>
<p>مرز برش مقصر نیست: فقط {coverage.get('building_ways_recovered_by_clipping', 0)} ساختمان با مرکز خارج از مرز
از طریق برش نجات یافت و {coverage.get('building_ways_outside_district', 0)} عارضه بیرون ماند.
کمبود از خود OpenStreetMap است. {coverage.get('addresses', 0)} نقطه آدرس هم بسیار کم است.</p>
<p>برای پر کردن این دو لایه، داده باز شهرداری تهران در data.tehran.ir (لایه‌های GIS مناطق) و
مجموعه ساختمان‌های Open Buildings مایکروسافت و گوگل گزینه قانونی هستند؛ هیچ‌کدام هنوز دانلود نشده‌اند.</p>
<table><tr><th>محله</th><th>ساختمان</th><th>سهم بنا (٪)</th><th>ساختمان در km²</th><th>آدرس</th></tr>{cov_rows}</table>
<h2>۱۴. دسترسی ۱۵ دقیقه‌ای محله‌ها</h2>
<p>برای هر محله فاصله مرکز محله تا نزدیک‌ترین مدرسه، داروخانه، ایستگاه، پارک، نانوایی و بانک
محاسبه شد. ستون «۱۵ دقیقه» سهم مساحت محله است که در شعاع ۱٬۲۰۰ متری (پیاده، خط مستقیم)
یک عارضه از آن دسته دارد. این عدد مسیر واقعی پیاده‌روی را حساب نمی‌کند.</p>
<table><tr><th>دسته</th><th>تعداد در منطقه</th><th>در هر ۱٬۰۰۰ نفر</th></tr>{dist_rows}</table>
<p>جمعیت از جدول رسمی شهرداری تهران (داده‌نما، data.tehran.ir، نزدیک ۱۳۹۵) گرفته شد:
۲۱ محله با {population14.get('population_table_total', 0):,} نفر. مساحت این ۲۱ محله
{population14.get('official_area_km2', 0)} کیلومترمربع است و {population14.get('osm_area_km2', 0)} کیلومترمربع منطقه ما را کامل پوشش نمی‌دهد.</p>
<p>برای همین مرز OSM با مرز رسمی یکی نیست. توزیع با سه وزن آزمون شد: مساحت، مساحت بنا و سطح زیربنا.
ساختمان‌های OSM فقط ۴٫۵ درصد منطقه را پوشش می‌دهند، پس وزن بنا نتیجه را تا
{wc.get('max_percent_difference_area_vs_floor', 0)} درصد جابه‌جا می‌کند و برای محله‌هایی که ساختمان ثبت نشده صفر می‌دهد.
نتیجه: وزن مساحت ماند. {wc.get('cells_over_3000_people_difference', 0)} واحد بیش از ۳٬۰۰۰ نفر اختلاف داشتند و
وزن بنا قابل اعتماد نبود.</p>
<p>محله‌هایی که کمتر از ۲۰ درصدشان داخل مرز رسمی است جمعیت نمی‌گیرند: این زمین در جدول شهرداری نیست.
تنها مورد، {html.escape('، '.join(population14.get('uncovered_osm_mahalle', [])))} است.
بیشتر قصر فیروزه ۲ بیرون مرز ۲۱ محله رسمی است و جدول شهرداری برای آن جمعیت جدا ندارد.
پس عدد ۵۷ حذف شد و جای آن خالی ماند؛ این عدد نمی‌توانست درست باشد.</p>
<p>آهنگ در OSM دو محله رسمی را یکجا دارد: شهدای گمنام ۱۰۰٪ و حسین‌آباد دولاب ۱۰۰٪.
جمع ۵۴٬۳۳۹ نفر برای این دو محله درست است، ولی یک واحد OSM است.</p>
<table><tr><th>محله OSM</th><th>جمعیت</th><th>تراکم</th><th>پوشش رسمی</th><th>محله رسمی و سهم</th></tr>{pop_rows}</table>
<p>جدول معتبر سرانه، روی ۲۱ محله رسمی است. نیازی به توزیع ندارد و خطای مرز ندارد.</p>
<table><tr><th>محله رسمی</th><th>جمعیت</th><th>تراکم</th><th>مدرسه</th><th>مدرسه در ۱٬۰۰۰</th>
<th>سلامت در ۱٬۰۰۰</th><th>فضای سبز در ۱٬۰۰۰</th><th>حمل‌ونقل در ۱٬۰۰۰</th></tr>{off_rows}</table>
<p>جمعیت سرشماری ۱۳۹۵ منطقه ۵۱۵٬۷۹۵ نفر است. عدد جدول شهرداری ۴۸۹٬۱۰۱ نفر است،
یعنی {population14.get('census_ratio_pct', 0)} درصد سرشماری. این اختلاف طبیعی است: برآورد شهرداری پایین‌تر است.</p>
<table><tr><th>محله</th><th>مساحت (km²)</th>{acc_head}</tr>{acc_rows}</table>
<h2>۱۵. کریدورهای تجاری</h2>
<p>{corr14['commercial_places']} مکان تجاری داریم: {corr14['retail']} خرید و {corr14['food']} خوراک.
از این تعداد، {corr14['corridor_shops']} مورد ({corr14['corridor_share_pct']}٪) در فاصله ۴۵ متری یک معبر نام‌دار اصلی است.
{corr14['corridors']} کریدور با حداقل ۱۰ مغازه پیدا شد. کریدور = خوشه مغازه در امتداد یک خیابان.</p>
<table><tr><th>#</th><th>خیابان</th><th>طول (km)</th><th>مغازه</th><th>در هر km</th><th>محله</th><th>انواع اصلی</th></tr>{corr_rows}</table>
<p>خوشه‌های متراکم که از یک خیابان بیرون می‌زنند (سلول ۲۵۰ متری با حداقل
{corr14.get('hotspot_min_shops', 6)} مغازه):</p>
<table><tr><th>محله</th><th>مغازه</th><th>انواع اصلی</th><th>مختصات</th></tr>{hot_rows}</table>
<h2>۱۶. تراکم ساختمان و کاربری زمین</h2>
<p>لایه ساختمان کامل شد: OSM به‌همراه Microsoft GlobalMLBuildingFootprints.
حاصل {dens14['buildings']} ساختمان برای ۲۱ محله رسمی است: {dens14['footprint_km2']} کیلومترمربع بنا،
یعنی {dens14['footprint_pct']}٪ مساحت منطقه. سطح زیربنا بین {dens14['far_range'][0]} و
{dens14['far_est']} ضریب سطح اشغال (FAR) است، چون طبقه فقط برای {dens14['levels_known_pct']}٪ بناها
ثبت شده. کران پایین ۲ طبقه و کران بالا {dens14['assumed_levels_for_missing']} طبقه (میانه بناهای تگ‌دار) فرض می‌کند.
زیربنای هر نفر هم بازه {dens14['floor_per_person_m2_range'][0]} تا
{dens14['floor_per_person_m2_range'][1]} مترمربع است.</p>
<table><tr><th>محله</th><th>ساختمان</th><th>در هر km²</th><th>پوشش بنا (٪)</th>
<th>FAR</th><th>طبقه ثبت‌شده</th><th>زیربنا به ازای نفر (m²)</th><th>مسکونی (km²)</th></tr>{dens_html}</table>
<h2>۱۷. شبکه پیاده و گلوگاه‌ها</h2>
<p>گراف پیاده از {walk14['walkable_ways']} معبر ساخته شد: {walk14['graph_nodes']} گره و
{walk14['graph_edges']} یال. بین‌بری (betweenness) با {walk14['betweenness_sources']} مبدأ نمونه
حساب شد. {walk14['bottleneck_segments']} قطعه در ۵ درصد بالای بین‌بری است؛ اینها گلوگاه پیاده‌اند.</p>
<p>خیابان‌هایی که بیشترین بار پیاده را می‌برند:</p>
<table><tr><th>#</th><th>خیابان</th><th>نمره گلوگاه</th></tr>{wstreet_html}</table>
<table><tr><th>محله</th><th>قطعه</th><th>گلوگاه</th><th>گلوگاه در km²</th><th>میانگین بین‌بری</th></tr>{walk_html}</table>
<h2>۱۸. فضای سبز به ازای جمعیت</h2>
<p>مساحت فضای سبز {green14['green_km2']} کیلومترمربع است، {green14['green_share_pct']}٪ منطقه.
سرانه {green14['green_m2_per_person']} مترمربع برای هر نفر است. استاندارد رایج ۸ تا ۱۲ مترمربع است.
{len(green14['mahalle_below_standard'])} محله زیر ۸ مترمربع هستند.
{green14['people_within_300m_pct']}٪ جمعیت تا ۳۰۰ متری (۵ دقیقه پیاده) یک فضای سبز زندگی می‌کند.
{green14.get('green_park_points', 0)} پارک فقط به‌صورت نقطه در OSM ثبت شده؛ نقطه‌ها در سنجش فاصله حساب شدند
ولی مساحت ندارند. تصویر ماهواره‌ای ESA WorldCover 2021 می‌گوید
{green14.get('satellite_check', {}).get('green_km2', '')} کیلومترمربع از منطقه پوشش گیاهی دارد
({green14.get('satellite_check', {}).get('green_share_pct', '')}٪). این عدد درخت خیابان و باغ خصوصی را هم می‌شمارد،
پس کران بالاست. عدد OSM {green14['green_share_pct']}٪ است، یعنی چندضلعی‌های پارک بخش بزرگ پوشش گیاهی را می‌پوشانند
و شکاف اصلی «فضای سبز عمومی» نیست، کمبود سرانه است.</p>
<table><tr><th>محله</th><th>سبز (km²)</th><th>سهم (٪)</th><th>m² برای هر نفر</th>
<th>پوشش گیاهی ماهواره (٪)</th><th>جمعیت تا ۳۰۰ متر</th><th>استاندارد ۸</th></tr>{green_html}</table>
<h2>۱۹. محدودیت‌ها</h2>
<div class="note">
<p><b>این داده از گوگل مپ نیست.</b> استخراج انبوه از Google Maps با شرایط استفاده گوگل مغایر است.
داده رسمی گوگل فقط با Places API و پرداخت هزینه به دست می‌آید. اسکریپت
<code>20_google_places14.py</code> برای همین کار آماده است؛ فقط کلید API لازم دارد.</p>
<p>پوشش OpenStreetMap در تهران کامل نیست. برای نمونه درخت و نیمکت خیلی کم ثبت شده و
شماره تلفن فقط برای {stats['with_phone']:,} مکان وجود دارد. Google در این بخش‌ها کامل‌تر است.</p>
<p>جمعیت محله‌ها از جدول شهرداری توزیع شده است، نه از شمارش بلوک به بلوک. جدول ۲۱ محله رسمی
دقیق‌تر است. توزیع روی ۲۵ محله OSM فقط برای هماهنگی با نقشه است.</p>
</div>
<h2>۲۰. فایل‌های خروجی</h2>
<table>
<tr><th>فایل</th><th>محتوا</th></tr>
<tr><td>region14_pois.xlsx</td><td>کاربرگ اکسل با شیت خلاصه، هر گروه و همه لایه‌ها</td></tr>
<tr><td>region14_pois.csv</td><td>مکان‌های پاک‌شده با محله، ناحیه و نزدیک‌ترین ایستگاه</td></tr>
<tr><td>region14_places_all.csv</td><td>همه رکوردهای خام با وضعیت و دلیل حذف</td></tr>
<tr><td>region14_places_excluded.csv</td><td>رکوردهای حذف‌شده با دلیل</td></tr>
<tr><td>region14_coverage_mahalle.csv</td><td>ساختمان و آدرس هر محله</td></tr>
<tr><td>region14_access.csv</td><td>دسترسی ۱۵ دقیقه‌ای هر محله</td></tr>
<tr><td>region14_streets.csv</td><td>قطعات خیابان نام‌دار</td></tr>
<tr><td>region14_roads.csv / .geojson</td><td>کل شبکه معابر با برش مرزی</td></tr>
<tr><td>region14_buildings_all.csv</td><td>همه ساختمان‌ها با مساحت و طبقات</td></tr>
<tr><td>region14_buildings.geojson</td><td>قطعه‌های ساختمان برای GIS</td></tr>
<tr><td>region14_addresses.csv</td><td>نقاط آدرس</td></tr>
<tr><td>region14_landuse.csv / .geojson</td><td>کاربری زمین با مساحت</td></tr>
<tr><td>region14_transit_routes.csv / .geojson</td><td>خطوط اتوبوس و مترو</td></tr>
<tr><td>region14_transit_stops.csv</td><td>ایستگاه‌های حمل‌ونقل</td></tr>
<tr><td>region14_furniture.csv</td><td>تجهیزات شهری</td></tr>
<tr><td>region14_corridors.csv</td><td>کریدورهای تجاری با تعداد مغازه و تراکم</td></tr>
<tr><td>region14_corridor_hotspots.csv</td><td>خوشه‌های متراکم تجاری در سلول ۲۵۰ متری</td></tr>
<tr><td>region14_density.csv</td><td>تراکم ساختمان، FAR و کاربری هر محله رسمی</td></tr>
<tr><td>region14_walk_edges.csv</td><td>قطعات پیاده با نمره بین‌بری</td></tr>
<tr><td>region14_walk_mahalle.csv</td><td>گلوگاه‌های پیاده هر محله</td></tr>
<tr><td>region14_green.csv</td><td>فضای سبز و سرانه هر محله</td></tr>
<tr><td>region14_population_official.csv</td><td>جمعیت ۲۱ محله رسمی</td></tr>
<tr><td>region14_access_official.csv</td><td>سرانه خدمات روی ۲۱ محله رسمی</td></tr>
<tr><td>region14_mahalleh.geojson</td><td>مرز محله‌ها و ناحیه‌ها</td></tr>
<tr><td>region14_tags_dictionary.csv</td><td>فرهنگ کلیدها و مقدارهای OSM</td></tr>
<tr><td>region14_pois.geojson</td><td>لایه نقطه‌ای مکان‌ها</td></tr>
<tr><td>region14_streets.geojson</td><td>لایه خطی خیابان‌ها</td></tr>
<tr><td>region14_map.html</td><td>نقشه تعاملی با فیلتر گروه، محله، خطوط و نقشه حرارتی</td></tr>
</table>
</body></html>"""
open(os.path.join(OUT, "region14_report.html"), "w", encoding="utf-8").write(report)
print("map + report + xlsx written", flush=True)
