"""Build District 14 Tehran datasets from the cached OSM tiles.

Output (out/):
  region14_pois.csv / .geojson      all places, one row each
  region14_streets.csv / .geojson   street segments with length
  region14_areas.geojson            district + neighbourhood boundaries
  stats.json                        counts for the report
"""
import csv
import json
import math
import os
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict

from shapely.geometry import Point, Polygon, LineString, mapping, shape

import taxonomy

BASE = os.path.dirname(os.path.abspath(__file__))
D14 = os.path.join(BASE, "data14")
TILES = os.path.join(D14, "tiles")
OUT = os.path.join(BASE, "out14")
os.makedirs(OUT, exist_ok=True)

KEYS = {"amenity", "shop", "tourism", "leisure", "office", "healthcare", "historic",
        "craft", "sport", "public_transport", "railway", "aeroway", "emergency",
        "military", "power", "man_made", "religion", "landuse", "natural",
        "place", "highway", "barrier", "building", "waterway", "club", "company"}
# streets have their own file: keep named road geometry out of the place list
POI_KEYS = KEYS - {"highway", "barrier"}

bd = json.load(open(os.path.join(D14, "boundary_14.geojson")))
poly = shape(bd["geometry"])
MINX, MINY, MAXX, MAXY = poly.bounds

nodes, ways, rels = {}, {}, {}
files = sorted(os.listdir(TILES))
for fn in files:
    if not fn.endswith(".osm"):
        continue
    for ev, el in ET.iterparse(os.path.join(TILES, fn), events=("end",)):
        if el.tag == "node":
            t = {c.get("k"): c.get("v") for c in el.findall("tag")}
            nodes[el.get("id")] = (float(el.get("lon")), float(el.get("lat")), t)
            el.clear()
        elif el.tag == "way":
            nds = [n.get("ref") for n in el.findall("nd")]
            t = {c.get("k"): c.get("v") for c in el.findall("tag")}
            ways[el.get("id")] = (nds, t)
            el.clear()
        elif el.tag == "relation":
            mem = [(m.get("type"), m.get("ref"), m.get("role")) for m in el.findall("member")]
            t = {c.get("k"): c.get("v") for c in el.findall("tag")}
            rels[el.get("id")] = (mem, t)
            el.clear()
print("tiles", len(files), "nodes", len(nodes), "ways", len(ways), "rels", len(rels), flush=True)


def inside(lon, lat, m=0.0):
    return (MINX - m <= lon <= MAXX + m) and (MINY - m <= lat <= MAXY + m)


def hav(a, b):
    R = 6371008.8
    p1, p2 = math.radians(a[1]), math.radians(b[1])
    dp = p2 - p1
    dl = math.radians(b[0] - a[0])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))


# ---------------------------------------------------------------- place records
recs = []
for nid, (lon, lat, t) in nodes.items():
    if not t or not inside(lon, lat):
        continue
    if not (t.get("name") or POI_KEYS & set(t)):
        continue
    recs.append({"tags": t, "lon": lon, "lat": lat, "osm": "node/" + nid, "kind": "node"})

street_segs = []
for wid, (nds, t) in ways.items():
    pts = [nodes[r][:2] for r in nds if r in nodes]
    if len(pts) < 2:
        continue
    if not any(inside(p[0], p[1], 0.002) for p in pts):
        continue
    if t.get("highway") and t.get("name"):
        length = sum(hav(pts[i], pts[i + 1]) for i in range(len(pts) - 1))
        street_segs.append({"tags": t, "coords": pts, "length": length,
                            "osm": "way/" + wid, "kind": "way"})
    if not t or not (POI_KEYS & set(t)):
        continue
    lon = sum(p[0] for p in pts) / len(pts)
    lat = sum(p[1] for p in pts) / len(pts)
    area = None
    if len(pts) >= 4 and pts[0] == pts[-1]:
        try:
            g = Polygon(pts)
            if not g.is_valid:
                g = g.buffer(0)
            if not g.is_empty:
                c = g.representative_point()
                if inside(c.x, c.y, 0.002):
                    lon, lat = c.x, c.y
                area = g.area * 111320 * 111320 * math.cos(math.radians(c.y))
        except Exception:  # noqa: BLE001
            pass
    if not inside(lon, lat):
        continue
    rec = {"tags": t, "lon": lon, "lat": lat, "osm": "way/" + wid, "kind": "way"}
    if area:
        rec["area_m2"] = round(area)
    recs.append(rec)

for rid, (mem, t) in rels.items():
    if not t or not (t.get("name") or KEYS & set(t)):
        continue
    if t.get("boundary") == "administrative":
        continue
    pts = []
    for typ, ref, _role in mem:
        if typ == "way" and ref in ways:
            pts += [nodes[r][:2] for r in ways[ref][0] if r in nodes]
        elif typ == "node" and ref in nodes:
            pts.append(nodes[ref][:2])
    if not pts:
        continue
    lon = sum(p[0] for p in pts) / len(pts)
    lat = sum(p[1] for p in pts) / len(pts)
    if not inside(lon, lat):
        continue
    recs.append({"tags": t, "lon": lon, "lat": lat, "osm": "relation/" + rid, "kind": "relation"})

print("raw records:", len(recs), "street segments:", len(street_segs), flush=True)

# ---------------------------------------------------------------- filter + rows
inb = []
for r in recs:
    p = Point(r["lon"], r["lat"])
    if poly.contains(p) or poly.touches(p):
        inb.append(r)
print("inside boundary:", len(inb), flush=True)

EXTRA_KEYS = ["name:en", "name:fa", "alt_name", "old_name", "addr:street", "addr:housenumber",
              "addr:city", "addr:district", "addr:subdistrict", "addr:postcode", "addr:place",
              "phone", "mobile", "contact:phone", "website", "contact:website", "contact:email",
              "email", "opening_hours", "operator", "brand", "brand:fa", "cuisine", "capacity",
              "wheelchair", "religion", "denomination", "healthcare:speciality", "beds",
              "description", "wikipedia", "wikidata", "internet_access", "payment:cash",
              "payment:cards", "smoking", "outdoor_seating", "takeaway", "delivery"]

rows = []
for r in inb:
    t = r["tags"]
    group, sub = taxonomy.classify(t)
    name = taxonomy.gname(t)
    row = {"osm_id": r["osm"], "name": name, "name_en": t.get("name:en", ""),
           "group": group, "category": taxonomy.lab(sub), "category_raw": sub or "",
           "lat": round(r["lat"], 7), "lon": round(r["lon"], 7),
           "has_name": "بله" if name else "خیر"}
    for k in EXTRA_KEYS:
        row[k] = t.get(k, "")
    row["area_m2"] = r.get("area_m2", "")
    used = set(EXTRA_KEYS) | {"__osm", "__lon", "__lat", "__area_m2", "name"}
    row["other_tags"] = "; ".join(f"{k}={v}" for k, v in sorted(t.items()) if k not in used)
    rows.append(row)

# unnamed building footprints are not places: keep them in their own layer
bld = [r for r in rows if r["group"] == "ساختمان و عارضه" and not r["name"]]
rows = [r for r in rows if not (r["group"] == "ساختمان و عارضه" and not r["name"])]

rank = {"relation": 3, "way": 2, "node": 1}
dedup = {}
for r in rows:
    key = ((r["name"], r["category_raw"], round(r["lat"], 3), round(r["lon"], 3))
           if r["name"] else (r["osm_id"],))
    prev = dedup.get(key)
    if prev is None:
        dedup[key] = r
    elif (len(r["other_tags"]), rank.get(r["osm_id"].split("/")[0], 0)) > \
         (len(prev["other_tags"]), rank.get(prev["osm_id"].split("/")[0], 0)):
        dedup[key] = r
rows = sorted(dedup.values(), key=lambda r: (r["group"], r["category"], r["name"]))
bkeys = {}
for r in bld:
    bkeys[(r["osm_id"],)] = r
bld = sorted(bkeys.values(), key=lambda r: -(r["area_m2"] or 0))
with open(os.path.join(OUT, "region14_buildings.csv"), "w", newline="", encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=["osm_id", "category", "lat", "lon", "area_m2"],
                       extrasaction="ignore")
    w.writeheader()
    for r in bld:
        w.writerow(r)
print("unnamed buildings:", len(bld), flush=True)
print("records after dedupe:", len(rows), flush=True)

# ---------------------------------------------------------------- streets
streets = []
for s in street_segs:
    pts = s["coords"]
    if not any(poly.contains(Point(p)) for p in pts):
        continue
    inside_n = sum(1 for p in pts if poly.contains(Point(p)))
    ln = s["length"] * inside_n / len(pts)
    if ln < 5:
        continue
    mid = pts[len(pts) // 2]
    t = s["tags"]
    streets.append({"name": t.get("name", ""), "name_en": t.get("name:en", ""),
                    "type": taxonomy.lab(t.get("highway", "")), "highway": t.get("highway", ""),
                    "length_m": round(ln), "lanes": t.get("lanes", ""),
                    "surface": t.get("surface", ""), "oneway": t.get("oneway", ""),
                    "maxspeed": t.get("maxspeed", ""), "bridge": t.get("bridge", ""),
                    "tunnel": t.get("tunnel", ""), "osm_id": s["osm"],
                    "lat": round(mid[1], 7), "lon": round(mid[0], 7), "coords": pts})
streets.sort(key=lambda s: -s["length_m"])
print("street segments inside:", len(streets), flush=True)

gcount = Counter(r["group"] for r in rows)
ccount = Counter((r["group"], r["category"]) for r in rows)
slen = defaultdict(int)
for s in streets:
    slen[s["name"]] += s["length_m"]

# ---------------------------------------------------------------- writes
TOP = ["name", "name_en", "group", "category", "category_raw", "lat", "lon", "has_name",
       "addr:street", "addr:housenumber", "addr:postcode", "phone", "mobile",
       "contact:phone", "website", "contact:website", "email", "contact:email",
       "opening_hours", "operator", "brand", "cuisine", "capacity", "wheelchair",
       "religion", "denomination", "healthcare:speciality", "beds", "description",
       "wikipedia", "wikidata", "internet_access", "outdoor_seating", "takeaway",
       "delivery", "area_m2", "osm_id", "other_tags"]

with open(os.path.join(OUT, "region14_pois.csv"), "w", newline="", encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=TOP, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow(r)

with open(os.path.join(OUT, "region14_streets.csv"), "w", newline="", encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=["name", "name_en", "type", "highway", "length_m", "lanes",
                                      "surface", "oneway", "maxspeed", "bridge", "tunnel",
                                      "lat", "lon", "osm_id"], extrasaction="ignore")
    w.writeheader()
    for s in streets:
        w.writerow(s)

feats = [{"type": "Feature",
          "geometry": {"type": "Point", "coordinates": [r["lon"], r["lat"]]},
          "properties": {k: r.get(k, "") for k in ("name", "name_en", "group", "category",
                                                   "category_raw", "phone", "website",
                                                   "opening_hours", "osm_id")}}
         for r in rows]
feats.append({"type": "Feature", "geometry": mapping(poly),
              "properties": {"name": "منطقه ۱۴ تهران", "kind": "boundary"}})
json.dump({"type": "FeatureCollection", "features": feats},
          open(os.path.join(OUT, "region14_pois.geojson"), "w"), ensure_ascii=False)

json.dump({"type": "FeatureCollection",
           "features": [{"type": "Feature", "geometry": mapping(LineString(s["coords"])),
                         "properties": {"name": s["name"], "type": s["type"],
                                        "length_m": s["length_m"], "osm_id": s["osm_id"]}}
                        for s in streets]},
          open(os.path.join(OUT, "region14_streets.geojson"), "w"), ensure_ascii=False)

stats = {
    "total": len(rows),
    "named": sum(1 for r in rows if r["name"]),
    "groups": dict(gcount.most_common()),
    "cats": [{"group": g, "cat": c, "n": n} for (g, c), n in ccount.most_common()],
    "streets": len(streets),
    "street_names": len(slen),
    "top_streets": sorted(slen.items(), key=lambda x: -x[1])[:25],
    "with_phone": sum(1 for r in rows if r.get("phone") or r.get("contact:phone") or r.get("mobile")),
    "with_web": sum(1 for r in rows if r.get("website") or r.get("contact:website")),
    "with_hours": sum(1 for r in rows if r.get("opening_hours")),
    "with_addr": sum(1 for r in rows if r.get("addr:street")),
    "buildings": len(bld),
    "boundary_km2": round(poly.area * 111.32 * 111.32 * math.cos(math.radians(35.66)), 2),
}
json.dump(stats, open(os.path.join(OUT, "stats.json"), "w"), ensure_ascii=False, indent=1)
print(json.dumps({k: v for k, v in stats.items() if k not in ("cats", "top_streets")},
                 ensure_ascii=False, indent=1))
