"""Interactive map for District 15 built from the cleaned data in out/clean/.

Reads cleaned POIs (fixed coordinates), cleaned street attributes, cleaned
neighbourhoods and the boundary. Road geometry is unchanged geometry from OSM,
but the names come from the cleaned street table. Writes:
    out/clean/tehran15_streets.geojson
    out/clean/tehran15_heat_grid.geojson
    out/clean/tehran15_map.html
"""
import csv
import json
import os
import re
from collections import Counter

OUT = "out/clean"
CTRL = re.compile("[\u200b\u200e\u200f\u202a-\u202e\ufeff\u00ad]")
TRIM = re.compile(r"^[\s\-–—،,.:;؟!]+|[\s\-–—،,.:;؟!]+$")
PREFIX = re.compile(r"^(خیابان|بلوار|کوچه|میدان|بزرگراه|اتوبان|بن‌بست)\s+")


def clean_text(s):
    if s is None:
        return ""
    s = CTRL.sub("", str(s))
    s = s.replace("\u064a", "ی").replace("\u0649", "ی")
    s = s.replace("\u0643", "ک").replace("\u06a9", "ک").replace("\u0640", "")
    s = s.replace("ۀ", "ه").replace("ﻩ", "ه")
    s = re.sub(r"[ \t\u00a0]+", " ", s)
    s = TRIM.sub("", s)
    return re.sub(r"\s*([،,;])\s*(?=[،,;])", "", s)


def street_type(n):
    m = re.match(r"^(خیابان|بلوار|کوچه|میدان|بزرگراه|اتوبان|بن‌بست)\s+", clean_text(n))
    t = m.group(1) if m else ""
    return "بزرگراه" if t == "اتوبان" else t


def name_key(s):
    k = clean_text(s).replace("\u200c", " ").replace("-", " ")
    k = PREFIX.sub("", k)
    return re.sub(r"\s+", " ", k).strip()


def street_key(n):
    return street_type(n) + "|" + name_key(n)


pois = list(csv.DictReader(open(f"{OUT}/tehran15_pois.csv", encoding="utf-8-sig")))
streets = list(csv.DictReader(open(f"{OUT}/tehran15_streets.csv", encoding="utf-8-sig")))
hoods = json.load(open(f"{OUT}/tehran15_neighborhoods.geojson"))
boundary = json.load(open("data/boundary_15.geojson"))
print("pois:", len(pois), "streets:", len(streets), flush=True)

# cleaned attributes per street segment, keyed by OSM id
attr = {r["osm_id"]: r for r in streets}

# roads geojson: geometry from OSM, attributes and names from the cleaned table
feats = []
for line in open("data/15_roads.jsonl"):
    t = json.loads(line)
    pts = t.get("__coords") or []
    a = attr.get(t.get("__osm"))
    if len(pts) < 2 or a is None:
        continue
    nm = a["name"]
    feat = {
        "type": "Feature",
        "geometry": {"type": "LineString", "coordinates": [[float(x), float(y)] for x, y in pts]},
        "properties": {
            "name": nm,
            "type": a.get("type") or street_type(nm) if nm else "",
            "highway": a.get("highway") or "",
            "lanes": a.get("lanes") or "",
            "surface": a.get("surface") or "",
            "oneway": a.get("oneway") or "",
            "osm_id": a["osm_id"],
        },
    }
    feats.append(feat)
roads = {"type": "FeatureCollection", "features": feats}
json.dump(roads, open(f"{OUT}/tehran15_streets.geojson", "w", encoding="utf-8"),
          ensure_ascii=False)
print("roads:", len(feats), flush=True)

pts = []
for r in pois:
    try:
        lat, lon = float(r["lat"]), float(r["lon"])
    except (KeyError, ValueError):
        continue
    phone = r.get("phone_all") or " | ".join(x for x in (r.get("phone"), r.get("mobile")) if x)
    pts.append([lat, lon, r.get("name") or "(بدون نام)", r.get("category") or "",
                r.get("group") or "", r.get("neighborhood") or "", phone,
                r.get("website") or "", r.get("opening_hours") or "", r.get("osm_id") or "",
                r.get("google_maps_link") or "", r.get("quality_score") or "",
                "اصلاح‌شده" if (r.get("coord_source") or "").upper() != "OSM" else "",
                r.get("addr:street") or ""])

groups = [g for g, _ in Counter(p[4] for p in pts).most_common()]
colors = ["#e6194b", "#3cb44b", "#ffe119", "#4363d8", "#f58231", "#911eb4", "#46f0f0",
          "#f032e6", "#bcf60c", "#fabebe", "#008080", "#e6beff", "#9a6324", "#fffac8",
          "#800000", "#aaffc3", "#808000", "#ffd8b1", "#000075", "#808080"]
cmap = {g: colors[i % len(colors)] for i, g in enumerate(groups)}
fixed = sum(1 for p in pts if p[12])


# --- heat layer: service density per cell, clipped to the district boundary ---
def _in_ring(x, y, ring):
    ins = False
    j = len(ring) - 1
    for i in range(len(ring)):
        xi, yi = ring[i][0], ring[i][1]
        xj, yj = ring[j][0], ring[j][1]
        if (yi > y) != (yj > y) and x < (xj - xi) * (y - yi) / (yj - yi) + xi:
            ins = not ins
        j = i
    return ins


def _in_poly(x, y, rings):
    if not _in_ring(x, y, rings[0]):
        return False
    return not any(_in_ring(x, y, h) for h in rings[1:])


BOUND_RINGS = boundary["geometry"]["coordinates"]
HOOD_POLYS = []
for f in hoods["features"]:
    g = f["geometry"]
    polys = [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]
    for rings in polys:
        HOOD_POLYS.append((f["properties"].get("name") or "", rings))

STEP = 0.0025  # about 250 m per cell
cells = Counter()
for p in pts:
    cells[(int(p[0] // STEP), int(p[1] // STEP))] += 1
ring0 = BOUND_RINGS[0]
gx0 = int(min(c[0] for c in ring0) // STEP)
gx1 = int(max(c[0] for c in ring0) // STEP)
gy0 = int(min(c[1] for c in ring0) // STEP)
gy1 = int(max(c[1] for c in ring0) // STEP)
grid_feats = []
max_cnt = 0
for ix in range(gx0, gx1 + 1):
    for iy in range(gy0, gy1 + 1):
        x0, y0 = ix * STEP, iy * STEP
        cx, cy = x0 + STEP / 2, y0 + STEP / 2
        if not _in_poly(cx, cy, BOUND_RINGS):
            continue
        n = cells.get((iy, ix), 0)
        max_cnt = max(max_cnt, n)
        hood = next((nm for nm, r in HOOD_POLYS if _in_poly(cx, cy, r)), "")
        grid_feats.append({
            "type": "Feature",
            "geometry": {"type": "Polygon", "coordinates": [[[x0, y0], [x0 + STEP, y0],
                                                               [x0 + STEP, y0 + STEP],
                                                               [x0, y0 + STEP], [x0, y0]]]},
            "properties": {"cell_id": f"R{iy}C{ix}", "row": iy, "col": ix,
                           "center_lon": round(cx, 6), "center_lat": round(cy, 6),
                           "count": n, "hood": hood},
        })
grid = {"type": "FeatureCollection", "features": grid_feats}
with open(f"{OUT}/tehran15_heat_grid.geojson", "w", encoding="utf-8") as gf:
    json.dump(grid, gf, ensure_ascii=False)
print("grid cells:", len(grid_feats), "busiest cell:", max_cnt, flush=True)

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
print("transit lines:", len(tx_feats), "refs:", len(tx_refs), "stops:", len(stop_feats),
      flush=True)

html = """<!DOCTYPE html>
<html lang="fa" dir="rtl"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>نقشه داده‌های پاک‌شده منطقه ۱۵ تهران</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css">
<link rel="stylesheet" href="https://unpkg.com/leaflet.markercluster@1.5.3/dist/MarkerCluster.css">
<link rel="stylesheet" href="https://unpkg.com/leaflet.markercluster@1.5.3/dist/MarkerCluster.Default.css">
<style>
body{margin:0;font-family:Tahoma,sans-serif;background:#f5f6f8}
#head{padding:10px 16px;background:#1f4e78;color:#fff}
#head b{font-size:17px}
#bar{padding:8px 16px;background:#fff;border-bottom:1px solid #ddd;font-size:12px;max-height:118px;overflow:auto}
#bar label{display:inline-block;margin:2px 0 2px 12px;white-space:nowrap;cursor:pointer}
#bar .sep{display:inline-block;border-right:1px solid #ddd;margin:0 6px 0 14px;height:14px}
#map{height:calc(100vh - 172px)}
.dot{display:inline-block;width:11px;height:11px;border-radius:50%;margin-left:5px}
.pop{font-size:12px;line-height:1.85}
.pop b{font-size:13px}
.pop a{color:#1f4e78}
.tag{display:inline-block;background:#e8f2e8;color:#1f6b1f;border-radius:3px;padding:0 5px;font-size:11px}
.legend{background:#fff;padding:6px 9px;font-size:11px;line-height:1.7;border-radius:4px;box-shadow:0 1px 4px rgba(0,0,0,.3)}
.legend .sw{display:inline-block;width:12px;height:12px;margin-left:5px;vertical-align:-1px;border:1px solid #bbb}
</style></head><body>
<div id="head"><b>نقشه داده‌های پاک‌شده منطقه ۱۵ شهرداری تهران</b> &nbsp;|&nbsp; __N__ رکورد
&nbsp;|&nbsp; __F__ مختصات اصلاح‌شده &nbsp;|&nbsp; __TR__ خط حمل‌ونقل عمومی
&nbsp;|&nbsp; منبع: OpenStreetMap (ODbL)</div>
<div id="bar"></div><div id="map"></div>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script src="https://unpkg.com/leaflet.markercluster@1.5.3/dist/leaflet.markercluster.js"></script>
<script>
var DATA=__DATA__, COL=__COL__, BD=__BD__, HOOD=__HOOD__, ROADS=__ROADS__, GRID=__GRID__;
var TX=__TX__, STOPS=__STOPS__, C_BUS='__CBUS__', C_METRO='__CMETRO__';
var map=L.map('map').setView([35.635,51.47],13);
L.tileLayer('https://server.arcgisonline.com/ArcGIS/rest/services/World_Street_Map/MapServer/tile/{z}/{y}/{x}',
  {maxZoom:19,attribution:'Tiles &copy; Esri'}).addTo(map);
L.geoJSON(BD,{style:{color:'#c0392b',weight:3,fill:false,dashArray:'8 5'}}).addTo(map);
L.geoJSON(HOOD,{style:{color:'#1f4e78',weight:1,fillOpacity:.04,dashArray:'3 3'},
  onEachFeature:function(f,l){if(f.properties.name)l.bindTooltip(f.properties.name+' — '+f.properties.records+' رکورد',{sticky:true});}}).addTo(map);
function heatColor(n){if(n<=0)return '#f4f4f4';if(n<=2)return '#fee391';if(n<=5)return '#fec44f';
  if(n<=9)return '#fe9929';if(n<=15)return '#ec7014';return '#cc4c02';}
var heat=L.geoJSON(GRID,{style:function(f){var n=f.properties.count;
  return{color:'#ffffff',weight:.5,fillColor:heatColor(n),fillOpacity:n?0.65:0.22};},
  onEachFeature:function(f,l){l.bindTooltip('خدمات در این سلول: '+f.properties.count+
    (f.properties.hood?' — '+f.properties.hood:''),{sticky:true});}});
heat.addTo(map);
var legend=L.control({position:'bottomleft'});
legend.onAdd=function(){var d=L.DomUtil.create('div','legend');
  d.innerHTML='<b>تجمع امکانات و خدمات در هر سلول</b><br>'+
   '<span class="sw" style="background:#f4f4f4"></span>بدون خدمت<br>'+
   '<span class="sw" style="background:#fee391"></span>۱ تا ۲<br>'+
   '<span class="sw" style="background:#fec44f"></span>۳ تا ۵<br>'+
   '<span class="sw" style="background:#fe9929"></span>۶ تا ۹<br>'+
   '<span class="sw" style="background:#ec7014"></span>۱۰ تا ۱۵<br>'+
   '<span class="sw" style="background:#cc4c02"></span>۱۶ و بیشتر';return d;};
legend.addTo(map);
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
var TXL=[busLines,metroLines,busStops,metroStops];
var cluster=L.markerClusterGroup({chunkedLoading:true,maxClusterRadius:48});
map.addLayer(cluster);
var markers={}, active={};
var bar=document.getElementById('bar');
function box(label,cls){var l=document.createElement('label');
  l.innerHTML='<input type="checkbox" checked>'+cls;bar.appendChild(l);return l.querySelector('input');}
Object.keys(COL).forEach(function(g){
  active[g]=true;
  var i=box(g,'<span class="dot" style="background:'+COL[g]+'"></span>'+g);
  i.onchange=function(e){active[g]=e.target.checked;draw();};
});
var sep=document.createElement('span');sep.className='sep';bar.appendChild(sep);
var onlyFixed=box('fix','<span class="dot" style="background:#1f6b1f"></span>فقط مختصات اصلاح‌شده');
onlyFixed.onchange=draw;
var sep2=document.createElement('span');sep2.className='sep';bar.appendChild(sep2);
var heatBox=box('heat','<span class="dot" style="background:#ec7014"></span>لایه حرارتی خدمات (سلول‌ها)');
heatBox.onchange=function(){if(heatBox.checked){heat.addTo(map);roadLayer.bringToFront();
    TXL.forEach(function(l){l.bringToFront();});
  }else{map.removeLayer(heat);}};
var sep3=document.createElement('span');sep3.className='sep';bar.appendChild(sep3);
function txBox(label,layer,dot){var l=document.createElement('label');
  l.innerHTML='<input type="checkbox" checked><span class="dot" style="'+dot+'"></span>'+label;
  l.querySelector('input').onchange=function(e){if(e.target.checked){layer.addTo(map);
    }else{map.removeLayer(layer);}};
  bar.appendChild(l);}
txBox('خطوط اتوبوس',busLines,'background:'+C_BUS);
txBox('خط مترو',metroLines,'background:'+C_METRO);
txBox('ایستگاه‌های اتوبوس',busStops,'background:#fff;border:2px solid '+C_BUS+';box-sizing:border-box');
txBox('ایستگاه و ورودی مترو',metroStops,'background:'+C_METRO);
var txLegend=L.control({position:'topright'});
txLegend.onAdd=function(){var d=L.DomUtil.create('div','legend');
  d.innerHTML='<b>حمل‌ونقل عمومی</b><br>'+
   '<span class="sw" style="background:'+C_BUS+';height:3px"></span>خط اتوبوس<br>'+
   '<span class="sw" style="background:'+C_METRO+';height:4px"></span>خط مترو<br>'+
   '<span class="sw" style="background:#fff;border:2px solid '+C_BUS+'"></span>ایستگاه اتوبوس<br>'+
   '<span class="sw" style="background:'+C_METRO+'"></span>ایستگاه مترو';return d;};
txLegend.addTo(map);
DATA.forEach(function(d,i){
  var m=L.circleMarker([d[0],d[1]],{radius:5,color:COL[d[4]],weight:1,fillColor:COL[d[4]],fillOpacity:.85});
  var h='<div class="pop"><b>'+(d[2]||'(بدون نام)')+'</b><br>'+d[3]+' — '+d[4]+
    (d[5]?'<br>محله: '+d[5]:'')+(d[13]?'<br>خیابان: '+d[13]:'')+
    (d[6]?'<br>تلفن: '+d[6]:'')+(d[7]?'<br>وبگاه: <a href="'+d[7]+'" target="_blank">'+d[7]+'</a>':'')+
    (d[8]?'<br>ساعت کاری: '+d[8]:'')+
    (d[11]?'<br>امتیاز کیفیت: '+d[11]:'')+
    (d[12]?'<br><span class="tag">مختصات اصلاح‌شده</span>':'')+
    (d[10]?'<br><a href="'+d[10]+'" target="_blank">جست‌وجو در گوگل مپ</a>':'')+'</div>';
  m.bindPopup(h); markers[i]=m; m._g=d[4]; m._fix=!!d[12];
});
function draw(){
  cluster.clearLayers();
  for(var i in markers){
    var m=markers[i];
    if(active[m._g] && (!onlyFixed.checked || m._fix)) cluster.addLayer(m);
  }
}
draw();
map.fitBounds(L.geoJSON(BD).getBounds());
</script></body></html>"""

html = (html.replace("__DATA__", json.dumps(pts, ensure_ascii=False))
        .replace("__COL__", json.dumps(cmap, ensure_ascii=False))
        .replace("__BD__", json.dumps(boundary, ensure_ascii=False))
        .replace("__HOOD__", json.dumps(hoods, ensure_ascii=False))
        .replace("__ROADS__", json.dumps(roads, ensure_ascii=False))
        .replace("__GRID__", json.dumps(grid, ensure_ascii=False))
        .replace("__TX__", json.dumps(transit, ensure_ascii=False))
        .replace("__STOPS__", json.dumps(stops, ensure_ascii=False))
        .replace("__CBUS__", COL_BUS).replace("__CMETRO__", COL_METRO)
        .replace("__N__", format(len(pts), ","))
        .replace("__F__", format(fixed, ","))
        .replace("__TR__", str(len(tx_refs))))
open(f"{OUT}/tehran15_map.html", "w", encoding="utf-8").write(html)
print("map MB:", round(len(html) / 1e6, 2), "named roads:",
      sum(1 for f in feats if f["properties"]["name"]), flush=True)
print("DONE")
