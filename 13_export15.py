"""Export District 15: Excel workbook, interactive map, Persian HTML report, ZIP bundle."""
import csv
import json
import os
import zipfile
from collections import Counter, defaultdict
from datetime import date

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

rows = list(csv.DictReader(open("out/tehran15_pois.csv", encoding="utf-8-sig")))
streets = list(csv.DictReader(open("out/tehran15_streets.csv", encoding="utf-8-sig")))
street_names = list(csv.DictReader(open("out/tehran15_street_names.csv",
                                        encoding="utf-8-sig")))
buildings = list(csv.DictReader(open("out/tehran15_buildings.csv",
                                        encoding="utf-8-sig")))
transit_lines = []
if os.path.exists("out/clean/tehran15_transit_lines.csv"):
    transit_lines = list(csv.DictReader(open("out/clean/tehran15_transit_lines.csv",
                                             encoding="utf-8-sig")))
stats = json.load(open("out/tehran15_stats.json"))
boundary = json.load(open("data/boundary_15.geojson"))
hoods = json.load(open("out/tehran15_neighborhoods.geojson"))
street_geo = json.load(open("out/tehran15_streets.geojson"))

HDR = {
    "name": "نام", "name_en": "نام لاتین", "group": "گروه", "category": "نوع",
    "category_raw": "کد نوع", "neighborhood": "محله", "lat": "عرض جغرافیایی",
    "lon": "طول جغرافیایی", "has_name": "دارای نام", "addr:street": "خیابان",
    "addr:housenumber": "پلاک", "addr:postcode": "کد پستی", "phone": "تلفن",
    "mobile": "موبایل", "website": "وبگاه", "email": "ایمیل", "opening_hours": "ساعت کاری",
    "operator": "بهره‌بردار", "brand": "برند", "cuisine": "نوع آشپزی", "capacity": "ظرفیت",
    "wheelchair": "دسترسی ویلچر", "religion": "دین", "denomination": "شاخه",
    "healthcare:speciality": "تخصص", "beds": "تعداد تخت", "description": "توضیح",
    "wikipedia": "ویکی‌پدیا", "wikidata": "ویکی‌داده", "area_m2": "مساحت (مترمربع)",
    "osm_id": "شناسه OSM", "google_maps_link": "پیوند گوگل مپ",
    "osm_link": "پیوند OSM", "other_tags": "سایر برچسب‌ها",
    "type": "نوع معبر", "highway": "کد معبر", "length_m": "طول (متر)",
    "length_km": "طول (کیلومتر)", "segments": "تعداد قطعه",
    "oneway_segments": "قطعه یک‌طرفه", "main_type": "نوع غالب",
    "lanes": "تعداد خط", "surface": "روسازی", "oneway": "یک‌طرفه",
    "maxspeed": "سرعت مجاز", "bridge": "پل", "tunnel": "تونل",
    "building": "کد ساختمان", "levels": "تعداد طبقه",
    "route": "حالت", "ref": "شماره خط", "from": "مبدأ", "to": "مقصد",
    "hoods": "محله‌های مسیر",
}

COLS = ["name", "name_en", "group", "category", "category_raw", "neighborhood", "lat", "lon",
        "addr:street", "addr:housenumber", "phone", "mobile", "website", "email",
        "opening_hours", "operator", "brand", "cuisine", "wheelchair", "area_m2",
        "description", "wikipedia", "wikidata", "osm_id", "google_maps_link", "other_tags"]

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
        ws.column_dimensions[get_column_letter(i)].width = (
            30 if c in ("name", "other_tags", "description", "google_maps_link") else 16)
    for r_i, rec in enumerate(data, 2):
        for c_i, c in enumerate(cols, 1):
            v = rec.get(c, "")
            if c in ("lat", "lon", "area_m2", "length_m", "length_km") and v not in ("", None):
                try:
                    v = float(v)
                except ValueError:
                    pass
            ws.cell(row=r_i, column=c_i, value=v)
    if data:
        ws.auto_filter.ref = f"A1:{get_column_letter(len(cols))}{len(data) + 1}"
    return ws


wb = Workbook()
wb.remove(wb.active)

ws = wb.create_sheet("خلاصه")
ws.sheet_view.rightToLeft = True
for col, w in (("A", 46), ("B", 24), ("C", 20)):
    ws.column_dimensions[col].width = w
ws["A1"] = "داده‌های منطقه ۱۵ شهرداری تهران"
ws["A1"].font = Font(bold=True, size=16, color="1F4E78")
ws.merge_cells("A1:C1")

meta = [
    ("مرز اداری در OSM", stats["osm_boundary"]),
    ("مساحت محدوده (کیلومترمربع)", stats["area_km2"]),
    ("محدوده جغرافیایی (WGS84)", "%s تا %s شرقی، %s تا %s شمالی" % tuple(stats["bbox"])),
    ("تاریخ استخراج", date.today().isoformat()),
    ("منبع داده", "OpenStreetMap — استخراج رسمی ایران (Geofabrik)"),
    ("مجوز داده", "ODbL 1.0 — استفاده آزاد با ذکر منبع"),
    ("تعداد رکورد نقطه‌ای و سطحی", stats["total"]),
    ("رکوردهای دارای نام", stats["named"]),
    ("قطعه خیابان", stats["streets"]),
    ("نام خیابان یکتا", stats["street_names"]),
    ("طول کل معابر (کیلومتر)", stats["street_km"]),
    ("ساختمان", stats["buildings"]),
    ("محله شناسایی‌شده", len(stats["neighborhoods"])),
    ("رکورد دارای تلفن", stats["with_phone"]),
    ("رکورد دارای وبگاه", stats["with_web"]),
    ("رکورد دارای ساعت کاری", stats["with_hours"]),
    ("رکورد دارای آدرس", stats["with_addr"]),
]
r0 = 3
ws.cell(row=r0, column=1, value="مشخصات کلی").font = Font(bold=True, size=12)
for i, (k, v) in enumerate(meta, r0 + 1):
    ws.cell(row=i, column=1, value=k).font = Font(bold=True)
    ws.cell(row=i, column=2, value=str(v))

start = r0 + len(meta) + 3
ws.cell(row=start, column=1, value="تعداد رکورد به تفکیک گروه").font = Font(bold=True, size=12)
for j, h in enumerate(("گروه", "تعداد"), 1):
    c = ws.cell(row=start + 1, column=j, value=h)
    c.fill = HEAD_FILL
    c.font = HEAD_FONT
for i, (g, n) in enumerate(stats["groups"].items(), start + 2):
    ws.cell(row=i, column=1, value=g)
    ws.cell(row=i, column=2, value=n)

start2 = start + len(stats["groups"]) + 5
ws.cell(row=start2, column=1, value="پرتکرارترین انواع").font = Font(bold=True, size=12)
for j, h in enumerate(("گروه", "نوع", "تعداد"), 1):
    c = ws.cell(row=start2 + 1, column=j, value=h)
    c.fill = HEAD_FILL
    c.font = HEAD_FONT
for i, c in enumerate(stats["cats"][:35], start2 + 2):
    ws.cell(row=i, column=1, value=c["group"])
    ws.cell(row=i, column=2, value=c["cat"])
    ws.cell(row=i, column=3, value=c["n"])

start3 = start2 + 38
ws.cell(row=start3, column=1, value="محله‌ها").font = Font(bold=True, size=12)
for j, h in enumerate(("محله", "نوع", "رکورد"), 1):
    c = ws.cell(row=start3 + 1, column=j, value=h)
    c.fill = HEAD_FILL
    c.font = HEAD_FONT
for i, h in enumerate(stats["neighborhoods"], start3 + 2):
    ws.cell(row=i, column=1, value=h["name"])
    ws.cell(row=i, column=2, value=h["place"])
    ws.cell(row=i, column=3, value=h["records"])

by_group = defaultdict(list)
for r in rows:
    by_group[r["group"]].append(r)
for g in stats["groups"]:
    data = by_group.get(g, [])
    if data:
        sheet(wb, g, COLS, data)
sheet(wb, "همه رکوردها", COLS, rows)
sheet(wb, "خیابان‌ها", ["name", "name_en", "type", "highway", "length_m", "lanes", "surface",
                        "oneway", "maxspeed", "bridge", "tunnel", "lat", "lon", "osm_id"],
      streets)
sheet(wb, "نام خیابان‌ها", ["name", "length_km", "segments", "oneway_segments",
                            "main_type", "highway"], street_names)
sheet(wb, "ساختمان‌ها", ["name", "type", "building", "levels", "addr:street",
                         "addr:housenumber", "area_m2", "lat", "lon", "osm_id"], buildings)
if transit_lines:
    sheet(wb, "خطوط حمل‌ونقل", ["osm_id", "route", "ref", "name", "from", "to",
                             "operator", "length_m", "hoods"], transit_lines)
wb.save("out/tehran15_data.xlsx")
print("xlsx sheets:", len(wb.sheetnames))

# ------------------------------------------------------------------ map
pts = [[float(r["lat"]), float(r["lon"]), r["name"] or "(بدون نام)", r["category"],
        r["group"], r["neighborhood"], r["phone"] or r["mobile"], r["website"],
        r["opening_hours"], r["osm_id"], r["google_maps_link"]] for r in rows]
groups = list(stats["groups"])
colors = ["#e6194b", "#3cb44b", "#ffe119", "#4363d8", "#f58231", "#911eb4", "#46f0f0",
          "#f032e6", "#bcf60c", "#fabebe", "#008080", "#e6beff", "#9a6324", "#fffac8",
          "#800000", "#aaffc3", "#808000", "#ffd8b1", "#000075", "#808080"]
cmap = {g: colors[i % len(colors)] for i, g in enumerate(groups)}

# --- transit layers: bus and metro lines with their stops ---
COL_BUS, COL_METRO = "#00796b", "#6a1b9a"
tx_feats, tx_refs = [], set()
if os.path.exists("data/15_transit_lines.jsonl"):
    for line in open("data/15_transit_lines.jsonl"):
        t = json.loads(line)
        parts = [p for p in (t.get("__coords") or []) if len(p) >= 2]
        if not parts:
            continue
        mode = "metro" if (t.get("route") or "").lower() in (
            "subway", "train", "light_rail", "monorail") else "bus"
        if t.get("ref"):
            tx_refs.add((mode, t["ref"]))
        geom = ({"type": "LineString", "coordinates": parts[0]} if len(parts) == 1 else
                {"type": "MultiLineString", "coordinates": parts})
        tx_feats.append({"type": "Feature", "geometry": geom, "properties": {
            "mode": mode, "ref": t.get("ref") or "", "name": t.get("name") or "",
            "from": t.get("from") or "", "to": t.get("to") or "",
            "hoods": t.get("__hoods") or [], "length_m": t.get("__length_m") or 0}})
transit = {"type": "FeatureCollection", "features": tx_feats}
stop_feats = []
if os.path.exists("data/15_transit_stops.jsonl"):
    for line in open("data/15_transit_stops.jsonl"):
        s = json.loads(line)
        stop_feats.append({"type": "Feature",
                           "geometry": {"type": "Point", "coordinates": [float(s["__lon"]),
                                                                       float(s["__lat"])]},
                           "properties": {"mode": s.get("mode") or "bus",
                                          "kind": s.get("kind") or "stop",
                                          "name": s.get("name") or "",
                                          "osm_id": s.get("__osm") or ""}})
stops = {"type": "FeatureCollection", "features": stop_feats}
print("transit lines:", len(tx_feats), "refs:", len(tx_refs), "stops:", len(stop_feats))

map_html = """<!DOCTYPE html>
<html lang="fa" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>نقشه داده‌های منطقه ۱۵ تهران</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<link rel="stylesheet" href="https://unpkg.com/leaflet.markercluster@1.5.3/dist/MarkerCluster.css">
<link rel="stylesheet" href="https://unpkg.com/leaflet.markercluster@1.5.3/dist/MarkerCluster.Default.css">
<style>
body{margin:0;font-family:Tahoma,sans-serif;background:#f5f6f8}
#head{padding:10px 16px;background:#1f4e78;color:#fff}
#head b{font-size:17px}
#bar{padding:8px 16px;background:#fff;border-bottom:1px solid #ddd;font-size:12px;max-height:120px;overflow:auto}
#bar label{display:inline-block;margin:2px 0 2px 12px;white-space:nowrap;cursor:pointer}
#map{height:calc(100vh - 172px)}
.dot{display:inline-block;width:11px;height:11px;border-radius:50%;margin-left:5px}
.legend{background:#fff;padding:6px 9px;font-size:11px;line-height:1.7;border-radius:4px;box-shadow:0 1px 4px rgba(0,0,0,.3)}
.legend .sw{display:inline-block;width:12px;height:12px;margin-left:5px;vertical-align:-1px;border:1px solid #bbb}
.pop{font-size:12px;line-height:1.8}
.pop b{font-size:13px}
.pop a{color:#1f4e78}
</style></head><body>
<div id="head"><b>داده‌های منطقه ۱۵ شهرداری تهران</b> &nbsp;|&nbsp; __N__ رکورد &nbsp;|&nbsp;
__TR__ خط حمل‌ونقل عمومی &nbsp;|&nbsp; منبع: OpenStreetMap (ODbL)</div>
<div id="bar"></div><div id="map"></div>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script src="https://unpkg.com/leaflet.markercluster@1.5.3/dist/leaflet.markercluster.js"></script>
<script>
var DATA=__DATA__, COL=__COL__, BD=__BD__, HOOD=__HOOD__, ROADS=__ROADS__;
var TX=__TX__, STOPS=__STOPS__, C_BUS='__CBUS__', C_METRO='__CMETRO__';
var map=L.map('map').setView([35.635,51.47],13);
L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}',
  {maxZoom:19,attribution:'Tiles &copy; Esri'}).addTo(map);
L.geoJSON(BD,{style:{color:'#c0392b',weight:3,fill:false,dashArray:'8 5'}}).addTo(map);
L.geoJSON(HOOD,{style:{color:'#1f4e78',weight:1,fillOpacity:.04,dashArray:'3 3'},
  onEachFeature:function(f,l){if(f.properties.name)l.bindTooltip(f.properties.name,{sticky:true});}}).addTo(map);
var roadLayer=L.geoJSON(ROADS,{style:function(f){var t=f.properties.highway;
  var w=t=='motorway'||t=='trunk'?3:(t=='primary'?2.4:(t=='secondary'?1.8:1));
  var c=t=='motorway'||t=='trunk'?'#d35400':(t=='primary'?'#e67e22':'#95a5a6');
  return{color:c,weight:w,opacity:.55};},
  onEachFeature:function(f,l){if(f.properties.name)l.bindTooltip(f.properties.name,{sticky:true});}}).addTo(map);
function txTip(p){return (p.mode=='metro'?'مترو خط ':'اتوبوس خط ')+p.ref+(p.name?' — '+p.name:'');}
function txPop(p){return '<div class="pop"><b>'+txTip(p)+'</b>'+
  (p.from||p.to?'<br>'+p.from+' ← '+p.to:'')+
  '<br>طول داخل منطقه: '+Math.round(p.length_m)+' متر'+
  (p.hoods&&p.hoods.length?'<br>محله‌ها: '+p.hoods.join('، '):'')+'</div>';}
var busLines=L.geoJSON(TX,{filter:function(f){return f.properties.mode!='metro';},
  style:{color:C_BUS,weight:2,opacity:.7},
  onEachFeature:function(f,l){l.bindTooltip(txTip(f.properties),{sticky:true});
    l.bindPopup(txPop(f.properties));}}).addTo(map);
var metroLines=L.geoJSON(TX,{filter:function(f){return f.properties.mode=='metro';},
  style:{color:C_METRO,weight:5,opacity:.9},
  onEachFeature:function(f,l){l.bindTooltip(txTip(f.properties),{sticky:true});
    l.bindPopup(txPop(f.properties));}}).addTo(map);
var busStops=L.geoJSON(STOPS,{filter:function(f){return f.properties.mode!='metro';},
  pointToLayer:function(f,ll){return L.circleMarker(ll,{radius:3.5,color:C_BUS,weight:1,
    fillColor:'#ffffff',fillOpacity:.95});},
  onEachFeature:function(f,l){l.bindTooltip('ایستگاه اتوبوس'+
    (f.properties.name?' — '+f.properties.name:''),{sticky:true});}}).addTo(map);
var metroStops=L.geoJSON(STOPS,{filter:function(f){return f.properties.mode=='metro';},
  pointToLayer:function(f,ll){var st=f.properties.kind=='station';
    return L.circleMarker(ll,{radius:st?6:4,color:C_METRO,weight:2,
      fillColor:st?C_METRO:'#ffffff',fillOpacity:.95});},
  onEachFeature:function(f,l){l.bindTooltip('مترو'+(f.properties.name?' — '+f.properties.name:''),
    {sticky:true});}}).addTo(map);
var txLegend=L.control({position:'topright'});
txLegend.onAdd=function(){var d=L.DomUtil.create('div','legend');
  d.innerHTML='<b>حمل‌ونقل عمومی</b><br>'+
   '<span class="sw" style="background:'+C_BUS+';height:3px"></span>خط اتوبوس<br>'+
   '<span class="sw" style="background:'+C_METRO+';height:4px"></span>خط مترو<br>'+
   '<span class="sw" style="background:#fff;border:2px solid '+C_BUS+'"></span>ایستگاه اتوبوس<br>'+
   '<span class="sw" style="background:'+C_METRO+'"></span>ایستگاه مترو';return d;};
txLegend.addTo(map);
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
var sep=document.createElement('span');
sep.style.cssText='display:inline-block;border-right:1px solid #ddd;margin:0 6px 0 14px;height:14px';
bar.appendChild(sep);
function txBox(label,layer,dot){var l=document.createElement('label');
  l.innerHTML='<input type="checkbox" checked><span class="dot" style="'+dot+'"></span>'+label;
  l.querySelector('input').onchange=function(e){if(e.target.checked){layer.addTo(map);
    }else{map.removeLayer(layer);}};
  bar.appendChild(l);}
txBox('خطوط اتوبوس',busLines,'background:'+C_BUS);
txBox('خط مترو',metroLines,'background:'+C_METRO);
txBox('ایستگاه‌های اتوبوس',busStops,'background:#fff;border:2px solid '+C_BUS+';box-sizing:border-box');
txBox('ایستگاه و ورودی مترو',metroStops,'background:'+C_METRO);
DATA.forEach(function(d,i){
  var m=L.circleMarker([d[0],d[1]],{radius:5,color:COL[d[4]],weight:1,fillColor:COL[d[4]],fillOpacity:.85});
  var h='<div class="pop"><b>'+(d[2]||'(بدون نام)')+'</b><br>'+d[3]+' — '+d[4]+
    (d[5]?'<br>محله: '+d[5]:'')+(d[6]?'<br>تلفن: '+d[6]:'')+
    (d[7]?'<br>وبگاه: '+d[7]:'')+(d[8]?'<br>ساعت کاری: '+d[8]:'')+
    (d[9]?'<br><a href="'+d[10]+'" target="_blank">جست‌وجو در گوگل مپ</a>':'')+'</div>';
  m.bindPopup(h); markers[i]=m; m._g=d[4];
});
function draw(){
  cluster.clearLayers();
  for(var i in markers){ if(active[markers[i]._g]) cluster.addLayer(markers[i]); }
}
draw();
map.fitBounds(L.geoJSON(BD).getBounds());
</script></body></html>"""
map_html = (map_html.replace("__DATA__", json.dumps(pts, ensure_ascii=False))
            .replace("__COL__", json.dumps(cmap, ensure_ascii=False))
            .replace("__BD__", json.dumps(boundary, ensure_ascii=False))
            .replace("__HOOD__", json.dumps(hoods, ensure_ascii=False))
            .replace("__ROADS__", json.dumps(street_geo, ensure_ascii=False))
            .replace("__TX__", json.dumps(transit, ensure_ascii=False))
            .replace("__STOPS__", json.dumps(stops, ensure_ascii=False))
            .replace("__CBUS__", COL_BUS).replace("__CMETRO__", COL_METRO)
            .replace("__N__", format(len(pts), ","))
            .replace("__TR__", str(len(tx_refs))))
open("out/tehran15_map.html", "w", encoding="utf-8").write(map_html)
print("map size MB:", round(len(map_html) / 1e6, 2))

# ------------------------------------------------------------------ report
def bar_css(n, mx):
    return (f'<div style="background:#1f4e78;height:13px;width:'
            f'{max(2, round(n / mx * 100))}%;border-radius:3px"></div>')


gmax = max(stats["groups"].values())
grows = "".join(f"<tr><td>{g}</td><td>{n:,}</td><td style='width:40%'>{bar_css(n, gmax)}</td></tr>"
                for g, n in stats["groups"].items())
cmax = stats["cats"][0]["n"]
crows = "".join(f"<tr><td>{c['group']}</td><td>{c['cat']}</td><td>{c['n']:,}</td>"
                f"<td style='width:30%'>{bar_css(c['n'], cmax)}</td></tr>"
                for c in stats["cats"][:45])
smax = stats["top_streets"][0][1] if stats["top_streets"] else 1
srows = "".join(f"<tr><td>{i}</td><td>{n}</td><td>{round(l / 1000, 2)}</td>"
                f"<td style='width:30%'>{bar_css(l, smax)}</td></tr>"
                for i, (n, l) in enumerate(stats["top_streets"], 1))
hrows = "".join(f"<tr><td>{h['name']}</td><td>{h['place']}</td><td>{h['records']:,}</td></tr>"
                for h in stats["neighborhoods"])

report = f"""<!DOCTYPE html><html lang="fa" dir="rtl"><head><meta charset="utf-8">
<title>گزارش داده‌های منطقه ۱۵ تهران</title>
<style>
body{{font-family:Tahoma,sans-serif;max-width:1000px;margin:0 auto;padding:24px;line-height:1.9;color:#222}}
h1{{color:#1f4e78;border-bottom:3px solid #1f4e78;padding-bottom:8px}}
h2{{color:#1f4e78;margin-top:34px}}
table{{width:100%;border-collapse:collapse;font-size:13px;margin:12px 0}}
th{{background:#1f4e78;color:#fff;padding:7px;text-align:right}}
td{{padding:6px 7px;border-bottom:1px solid #e3e3e3}}
tr:nth-child(even){{background:#f7f9fc}}
.kpi{{display:flex;flex-wrap:wrap;gap:12px;margin:18px 0}}
.kpi div{{background:#eef3f9;border-right:4px solid #1f4e78;padding:10px 14px;border-radius:4px;min-width:140px}}
.kpi b{{display:block;font-size:22px;color:#1f4e78}}
.note{{background:#fff8e1;border-right:4px solid #f0ad4e;padding:12px 16px;border-radius:4px;margin:12px 0}}
.warn{{background:#fdecea;border-right:4px solid #c0392b;padding:12px 16px;border-radius:4px;margin:12px 0}}
code{{background:#eef1f5;padding:1px 5px;border-radius:3px;direction:ltr;display:inline-block}}
</style></head><body>
<h1>استخراج داده‌های منطقه ۱۵ شهرداری تهران</h1>
<p>تاریخ تهیه: {date.today().isoformat()} — منبع: OpenStreetMap (مجوز ODbL)</p>
<div class="kpi">
<div><b>{stats['total']:,}</b>رکورد نقطه‌ای و سطحی</div>
<div><b>{stats['named']:,}</b>رکورد دارای نام</div>
<div><b>{stats['streets']:,}</b>قطعه خیابان</div>
<div><b>{stats['street_names']:,}</b>نام خیابان یکتا</div>
<div><b>{stats['street_km']}</b>کیلومتر معبر</div>
<div><b>{stats['buildings']:,}</b>ساختمان</div>
<div><b>{stats['area_km2']}</b>کیلومترمربع</div>
</div>

<h2>۱. محدوده و روش کار</h2>
<p>مرز منطقه ۱۵ از رابطه اداری <code>relation/6729032</code> در OpenStreetMap گرفته شد
(نام: منطقه ۱۵ شهر تهران، سطح اداری ۹). محدوده: طول جغرافیایی {stats['bbox'][0]} تا {stats['bbox'][2]}
و عرض جغرافیایی {stats['bbox'][1]} تا {stats['bbox'][3]}؛ مساحت {stats['area_km2']} کیلومترمربع.</p>
<p>داده از استخراج رسمی ایران در Geofabrik (فایل <code>iran-latest.osm.pbf</code>) خوانده شد.
هر گره، راه و رابطه‌ای که برچسب دارد و داخل این چندضلعی است نگه داشته شد. سپس رکوردها پاک‌سازی،
یکسان‌سازی نام، دسته‌بندی و تکراری‌زدایی شدند. محله هر رکورد از چندضلعی‌های
<code>place=neighbourhood</code> و <code>place=quarter</code> به‌دست آمد.</p>

<h2>۲. تعداد رکورد به تفکیک گروه</h2>
<table><tr><th>گروه</th><th>تعداد</th><th>سهم</th></tr>{grows}</table>

<h2>۳. پرتکرارترین انواع</h2>
<table><tr><th>گروه</th><th>نوع</th><th>تعداد</th><th>نمودار</th></tr>{crows}</table>

<h2>۴. خیابان‌های اصلی (مجموع طول قطعه‌ها)</h2>
<table><tr><th>#</th><th>نام خیابان</th><th>طول (کیلومتر)</th><th></th></tr>{srows}</table>

<h2>۵. محله‌ها</h2>
<table><tr><th>محله</th><th>نوع</th><th>رکورد داخل محله</th></tr>{hrows}</table>

<h2>۶. کیفیت داده</h2>
<table>
<tr><th>شاخص</th><th>تعداد</th></tr>
<tr><td>دارای شماره تلفن</td><td>{stats['with_phone']:,}</td></tr>
<tr><td>دارای وبگاه</td><td>{stats['with_web']:,}</td></tr>
<tr><td>دارای ساعت کاری</td><td>{stats['with_hours']:,}</td></tr>
<tr><td>دارای آدرس</td><td>{stats['with_addr']:,}</td></tr>
</table>

<h2>۷. درباره «داده گوگل مپ»</h2>
<div class="warn">
<p><b>این مجموعه از گوگل مپ استخراج نشده است.</b> گوگل در شرایط استفاده خود، کپی و ذخیره انبوه
داده نقشه را ممنوع می‌کند. تنها راه قانونی، Google Places API است که کلید و صورت‌حساب می‌خواهد و
محدودیت سهمیه دارد. برای همین داده از OpenStreetMap گرفته شد که آزاد، قابل ذخیره و قابل استفاده تجاری
با ذکر منبع است.</p>
</div>
<p>برای هر رکورد یک ستون <code>google_maps_link</code> هست که همان نقطه را در گوگل مپ باز می‌کند.
اگر کلید Google Places API بدهید، می‌توان نام، تلفن، ساعت کاری و امتیاز گوگل را هم کنار همین رکوردها
اضافه کرد.</p>

<h2>۸. محدودیت‌ها</h2>
<ul>
<li>پوشش OpenStreetMap در تهران کامل نیست. برای نمونه فقط {stats['with_phone']:,} رکورد از
{stats['total']:,} رکورد تلفن دارد و تنها {stats['buildings']:,} ساختمان ثبت شده است.</li>
<li>مرز اداری ممکن است با مرز رسمی شهرداری چند متر اختلاف داشته باشد.</li>
<li>داده تاریخ {date.today().isoformat()} است و با ویرایش‌های بعدی OSM تغییر می‌کند.</li>
</ul>

<h2>۹. فایل‌های خروجی</h2>
<table>
<tr><th>فایل</th><th>محتوا</th></tr>
<tr><td>tehran15_data.xlsx</td><td>کاربرگ اکسل: خلاصه، یک شیت برای هر گروه، همه رکوردها، خیابان‌ها، نام خیابان‌ها، ساختمان‌ها</td></tr>
<tr><td>tehran15_pois.csv</td><td>همه رکوردهای نقطه‌ای و سطحی با ۳۴ ستون</td></tr>
<tr><td>tehran15_streets.csv</td><td>قطعه‌های خیابان با طول، خط، روسازی، سرعت</td></tr>
<tr><td>tehran15_street_names.csv</td><td>خلاصه هر نام خیابان با طول کل</td></tr>
<tr><td>tehran15_buildings.csv</td><td>ساختمان‌ها با مساحت و طبقه</td></tr>
<tr><td>tehran15_pois.geojson</td><td>لایه مکانی نقاط برای GIS</td></tr>
<tr><td>tehran15_streets.geojson</td><td>لایه خطی معابر</td></tr>
<tr><td>tehran15_neighborhoods.geojson</td><td>چندضلعی محله‌ها</td></tr>
<tr><td>tehran15_map.html</td><td>نقشه تعاملی با فیلتر گروه، معابر و محله‌ها</td></tr>
<tr><td>tehran15_bundle.zip</td><td>همه فایل‌های بالا در یک بسته</td></tr>
</table>
</body></html>"""
open("out/tehran15_report.html", "w", encoding="utf-8").write(report)

# ------------------------------------------------------------------ bundle
files = ["tehran15_pois.csv", "tehran15_streets.csv", "tehran15_street_names.csv",
         "tehran15_buildings.csv", "tehran15_pois.geojson", "tehran15_streets.geojson",
         "tehran15_neighborhoods.geojson", "tehran15_map.html", "tehran15_report.html",
         "tehran15_data.xlsx", "tehran15_stats.json"]
with zipfile.ZipFile("out/tehran15_bundle.zip", "w", zipfile.ZIP_DEFLATED) as z:
    for f in files:
        z.write(os.path.join("out", f), f)
    # cleaned dataset lives in out/clean/ and goes into the bundle under clean/
    if os.path.isdir("out/clean"):
        for f in sorted(os.listdir("out/clean")):
            if os.path.isfile(os.path.join("out", "clean", f)):
                z.write(os.path.join("out", "clean", f), "clean/" + f)
print("bundle:", round(os.path.getsize("out/tehran15_bundle.zip") / 1e6, 2), "MB")
print("DONE")
