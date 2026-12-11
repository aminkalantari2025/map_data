"""Deep layer build for District 14: neighbourhoods, transit routes, buildings,
addresses, land use, roads, street furniture and a full tag dictionary.

Run after 11_build14.py and 13_fetch_extra14.py. It enriches region14_pois.csv
(محله/ناحیه, nearest transit) and writes the extra layers to out14/.
"""
import csv
import glob
import json
import math
import os
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict

from shapely.geometry import LineString, Point, Polygon, mapping, shape
from shapely.ops import linemerge, polygonize, unary_union

import taxonomy

BASE = os.path.dirname(os.path.abspath(__file__))
D14 = os.path.join(BASE, "data14")
TILES = os.path.join(D14, "tiles")
RELS = os.path.join(D14, "relations")
OUT = os.path.join(BASE, "out14")

bd = json.load(open(os.path.join(D14, "boundary_14.geojson")))
poly = shape(bd["geometry"])
MINX, MINY, MAXX, MAXY = poly.bounds
LAT0 = 35.665
M_LAT = 111320.0
M_LON = 111320.0 * math.cos(math.radians(LAT0))


def hav(a, b):
    R = 6371008.8
    p1, p2 = math.radians(a[1]), math.radians(b[1])
    dp = p2 - p1
    dl = math.radians(b[0] - a[0])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))


def area_m2(g):
    return g.area * M_LAT * M_LON


def load_tiles():
    nodes, ways, rels = {}, {}, {}
    for fn in sorted(os.listdir(TILES)):
        if not fn.endswith(".osm"):
            continue
        for _ev, el in ET.iterparse(os.path.join(TILES, fn), events=("end",)):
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
    return nodes, ways, rels


print("loading tiles ...", flush=True)
nodes, ways, rels = load_tiles()
print("nodes", len(nodes), "ways", len(ways), "rels", len(rels), flush=True)


def way_pts(nds):
    return [nodes[r][:2] for r in nds if r in nodes]


def inside(lon, lat, margin=0.0015):
    return MINX - margin <= lon <= MAXX + margin and MINY - margin <= lat <= MAXY + margin


# ----------------------------------------------------------- boundaries
def relation_geometry(mem, ways, nodes):
    """Build polygons from the outer/inner ways of a boundary relation."""
    outer, inner = [], []
    for typ, ref, role in mem:
        if typ != "way" or ref not in ways:
            continue
        pts = way_pts(ways[ref][0])
        if len(pts) < 2:
            continue
        ln = LineString(pts)
        (inner if role == "inner" else outer).append(ln)
    polys = list(polygonize(unary_union(outer))) if outer else []
    if not polys:
        return None
    g = unary_union(polys)
    if inner:
        try:
            g = g.difference(unary_union(list(polygonize(unary_union(inner))) or inner))
        except Exception:  # noqa: BLE001
            pass
    return g


boundaries = defaultdict(list)
for fn in sorted(glob.glob(os.path.join(RELS, "admin_*.osm"))):
    root = ET.parse(fn).getroot()
    for rel in root.findall("relation"):
        t = {c.get("k"): c.get("v") for c in rel.findall("tag")}
        if t.get("boundary") != "administrative" or t.get("admin_level") not in ("10", "11"):
            continue
        mem = [(m.get("type"), m.get("ref"), m.get("role")) for m in rel.findall("member")]
        g = relation_geometry(mem, ways, nodes)
        if g is None or g.is_empty or not g.intersects(poly):
            continue
        clip = g.intersection(poly.buffer(0.002))
        if clip.is_empty or area_m2(clip) < 20000:
            continue
        if area_m2(clip) / area_m2(g) < 0.2:
            continue
        boundaries[(t.get("admin_level"), t.get("name") or "?")].append((area_m2(clip), g, rel.get("id")))

admin_features, admin_index = [], []
for (lvl, name), cands in sorted(boundaries.items()):
    cands.sort(key=lambda c: -c[0])
    a, g, rid = cands[0]
    level_name = "ناحیه" if lvl == "10" else "محله"
    admin_features.append({"type": "Feature", "geometry": mapping(g),
                           "properties": {"name": name, "level": lvl, "level_fa": level_name,
                                          "area_km2": round(a / 1e6, 3), "osm_id": "relation/" + rid}})
    admin_index.append({"name": name, "level": lvl, "geom": g, "area_km2": round(a / 1e6, 3)})
print("admin areas:", len(admin_index),
      "nahiye:", sum(1 for a in admin_index if a["level"] == "10"),
      "mahalle:", sum(1 for a in admin_index if a["level"] == "11"), flush=True)


def locate(lon, lat):
    p = Point(lon, lat)
    hit = {"nahiye": "", "mahalle": ""}
    for a in admin_index:
        if a["geom"].contains(p) or a["geom"].touches(p):
            if a["level"] == "10" and not hit["nahiye"]:
                hit["nahiye"] = a["name"]
            elif a["level"] == "11" and not hit["mahalle"]:
                hit["mahalle"] = a["name"]
    if not hit["mahalle"]:
        best, bd_ = None, 1e9
        for a in admin_index:
            if a["level"] != "11":
                continue
            d = a["geom"].distance(p)
            if d < bd_:
                best, bd_ = a["name"], d
        if best and bd_ * M_LAT < 400:
            hit["mahalle"] = best + " (مجاور)"
    return hit


# ----------------------------------------------------------- transit stops & routes
stops = []
for nid, (lon, lat, t) in nodes.items():
    if not inside(lon, lat):
        continue
    if t.get("highway") == "bus_stop" or t.get("public_transport") == "platform" \
            or t.get("railway") in ("station", "tram_stop") or t.get("station") in ("subway", "light_rail"):
        if t.get("public_transport") == "stop_position":
            continue
        stops.append({"osm_id": "node/" + nid, "name": t.get("name", ""), "lat": lat, "lon": lon,
                      "kind": "مترو" if t.get("station") in ("subway", "light_rail") or t.get("railway") == "station"
                              else "اتوبوس",
                      "operator": t.get("operator", ""), "ref": t.get("ref", ""),
                      "shelter": t.get("shelter", "")})

route_rows, route_feats = [], []
seen_routes = set()
for fn in sorted(glob.glob(os.path.join(RELS, "route_*.osm"))):
    root = ET.parse(fn).getroot()
    local_ways = {}
    for w in root.findall("way"):
        nds = [n.get("ref") for n in w.findall("nd")]
        local_ways[w.get("id")] = nds
    for rel in root.findall("relation"):
        t = {c.get("k"): c.get("v") for c in rel.findall("tag")}
        if t.get("type") != "route" or t.get("route") not in ("bus", "subway", "tram", "trolleybus", "light_rail"):
            continue
        rid = rel.get("id")
        if rid in seen_routes:
            continue
        mem = rel.findall("member")
        lines, stop_refs = [], []
        for m in mem:
            if m.get("type") == "way":
                pts = [nodes[r][:2] for r in local_ways.get(m.get("ref"), []) if r in nodes]
                if len(pts) >= 2:
                    lines.append(LineString(pts))
            elif m.get("type") == "node" and m.get("role") in ("stop", "platform", ""):
                if m.get("ref") in nodes:
                    stop_refs.append(nodes[m.get("ref")][:2])
        if not lines:
            continue
        if not any(inside(x, y, 0.003) for ln in lines for x, y in ln.coords):
            continue
        seen_routes.add(rid)
        try:
            merged = linemerge(lines)
        except Exception:  # noqa: BLE001
            merged = lines[0]
        length = sum(hav(c[i], c[i + 1]) for c in ([merged.coords] if merged.geom_type == "LineString"
                                                   else [g.coords for g in merged.geoms])
                     for i in range(len(c) - 1))
        in_stops = [s for s in stops if s["name"] and
                    any(hav((s["lon"], s["lat"]), p) < 400 for p in stop_refs)]
        row = {"name": t.get("name", ""), "ref": t.get("ref", ""), "route": t.get("route", ""),
               "from": t.get("from", ""), "to": t.get("to", ""), "operator": t.get("operator", ""),
               "network": t.get("network", ""), "length_km": round(length / 1000, 2),
               "stops_declared": len(stop_refs), "stops_in_region": len(in_stops),
               "osm_id": "relation/" + rid}
        route_rows.append(row)
        route_feats.append({"type": "Feature", "geometry": mapping(merged),
                            "properties": {k: row[k] for k in ("name", "ref", "route", "from", "to",
                                                               "operator", "length_km", "osm_id")}})
route_rows.sort(key=lambda r: (r["route"], r["ref"], r["name"]))
print("transit stops:", len(stops), "routes:", len(route_rows), flush=True)

# ----------------------------------------------------------- buildings, addresses, land use
buildings, addresses, landuse, roads, furniture = [], [], [], [], []
named_ways_for_poi = {}

for wid, (nds, t) in ways.items():
    pts = way_pts(nds)
    if len(pts) < 2:
        continue
    if not any(inside(p[0], p[1]) for p in pts):
        continue
    g = None
    if len(pts) >= 4 and pts[0] == pts[-1]:
        g = Polygon(pts)
        if not g.is_valid:
            g = g.buffer(0)
        if g.is_empty:
            g = None
    if g is not None and g.geom_type != "Polygon":
        g = Polygon(g.geoms[0].exterior) if g.geom_type == "MultiPolygon" else None
    centroid = g.representative_point() if g is not None else Point(
        sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
    if not inside(centroid.x, centroid.y):
        continue
    inside_poly = g is not None and (poly.contains(centroid) or poly.intersects(g))
    if g is not None and not inside_poly:
        continue

    clipped_b = None
    if g is not None:
        try:
            clipped_b = g.intersection(poly)
            if clipped_b.is_empty:
                clipped_b = None
        except Exception:  # noqa: BLE001
            clipped_b = None

    if "building" in t:
        b = {"osm_id": "way/" + wid, "name": t.get("name", ""), "building": t.get("building", ""),
             "levels": t.get("building:levels", ""), "height": t.get("height", ""),
             "area_m2": round(area_m2(clipped_b)) if clipped_b is not None else "",
             "addr:street": t.get("addr:street", ""), "addr:housenumber": t.get("addr:housenumber", ""),
             "amenity": t.get("amenity", ""), "shop": t.get("shop", ""),
             "lat": round(centroid.y, 7), "lon": round(centroid.x, 7)}
        if t.get("addr:housenumber"):
            addresses.append({"osm_id": "way/" + wid, "street": t.get("addr:street", ""),
                              "housenumber": t.get("addr:housenumber", ""),
                              "postcode": t.get("addr:postcode", ""), "city": t.get("addr:city", ""),
                              "place": t.get("addr:place", ""), "name": t.get("name", ""),
                              "lat": round(centroid.y, 7), "lon": round(centroid.x, 7)})
        buildings.append(b)
        if clipped_b is not None:
            buildings[-1]["_geom"] = clipped_b

    land = t.get("landuse") or t.get("natural") or (t.get("leisure") if t.get("leisure") in
            {"park", "garden", "playground", "pitch", "sports_centre", "stadium", "swimming_pool",
             "nature_reserve", "dog_park", "water_park", "golf_course"} else None)
    if land and clipped_b is not None:
        landuse.append({"osm_id": "way/" + wid, "type": land, "name": t.get("name", ""),
                        "area_m2": round(area_m2(clipped_b)), "landuse": t.get("landuse", ""),
                        "natural": t.get("natural", ""), "leisure": t.get("leisure", ""),
                        "access": t.get("access", ""), "lat": round(centroid.y, 7),
                        "lon": round(centroid.x, 7), "_geom": clipped_b})

    hw = t.get("highway")
    if hw and hw not in ("bus_stop", "street_lamp", "traffic_signals", "crossing", "platform",
                         "elevator", "steps"):
        try:
            cut = LineString(pts).intersection(poly)
        except Exception:  # noqa: BLE001
            cut = None
        if cut is None or cut.is_empty:
            continue
        parts = [cut] if cut.geom_type == "LineString" else list(getattr(cut, "geoms", []))
        length = 0.0
        for part in parts:
            if part.geom_type == "LineString" and len(part.coords) >= 2:
                c = list(part.coords)
                length += sum(hav(c[i], c[i + 1]) for i in range(len(c) - 1))
        if length < 5:
            continue
        roads.append({"osm_id": "way/" + wid, "name": t.get("name", ""),
                      "name_en": t.get("name:en", ""), "highway": hw,
                      "type": taxonomy.lab(hw),
                      "length_m": round(length, 1), "lanes": t.get("lanes", ""),
                      "surface": t.get("surface", ""), "width": t.get("width", ""),
                      "maxspeed": t.get("maxspeed", ""), "oneway": t.get("oneway", ""),
                      "sidewalk": t.get("sidewalk", ""), "lit": t.get("lit", ""),
                      "bridge": t.get("bridge", ""), "tunnel": t.get("tunnel", ""),
                      "access": t.get("access", ""), "smoothness": t.get("smoothness", ""),
                      "coords": [list(p) for p in (cut.geoms[0].coords if cut.geom_type != "LineString"
                                                   and len(getattr(cut, "geoms", [])) else cut.coords)]})

# ----------------------------------------------------------- street furniture (nodes)
FURN = {
    ("natural", "tree"): ("درخت", "trees"),
    ("amenity", "bench"): ("نیمکت", "benches"),
    ("amenity", "waste_basket"): ("سطل زباله", "waste"),
    ("amenity", "drinking_water"): ("آب آشامیدنی", "water"),
    ("amenity", "fountain"): ("فواره", "fountain"),
    ("amenity", "shelter"): ("پناهگاه", "shelter"),
    ("amenity", "bicycle_parking"): ("پارک دوچرخه", "bike"),
    ("amenity", "recycling"): ("بازیافت", "recycle"),
    ("highway", "street_lamp"): ("چراغ خیابان", "lamp"),
    ("highway", "traffic_signals"): ("چراغ راهنمایی", "signal"),
    ("highway", "crossing"): ("گذرگاه عابر", "crossing"),
    ("barrier", "gate"): ("درب / گیت", "gate"),
    ("barrier", "bollard"): ("موانع", "bollard"),
    ("man_made", "surveillance"): ("دوربین", "camera"),
    ("man_made", "water_tower"): ("برج آب", "water_tower"),
    ("power", "tower"): ("دکل برق", "pylon"),
    ("power", "substation"): ("پست برق", "substation"),
    ("emergency", "fire_hydrant"): ("شیر آتش‌نشانی", "hydrant"),
}
fcount = Counter()
for nid, (lon, lat, t) in nodes.items():
    if not t or not inside(lon, lat):
        continue
    for (k, v), (fa, code) in FURN.items():
        if t.get(k) == v:
            furniture.append({"osm_id": "node/" + nid, "kind": fa, "code": code,
                              "name": t.get("name", ""), "lat": round(lat, 7),
                              "lon": round(lon, 7),
                              "extra": t.get("species", "") or t.get("height", "") or t.get("operator", "")})
            fcount[fa] += 1
            break
    if t.get("amenity") == "bench":
        pass

for nid, (lon, lat, t) in nodes.items():
    if t.get("addr:housenumber") and inside(lon, lat):
        addresses.append({"osm_id": "node/" + nid, "street": t.get("addr:street", ""),
                          "housenumber": t.get("addr:housenumber", ""),
                          "postcode": t.get("addr:postcode", ""), "city": t.get("addr:city", ""),
                          "place": t.get("addr:place", ""), "name": t.get("name", ""),
                          "lat": round(lat, 7), "lon": round(lon, 7)})

print("buildings", len(buildings), "addresses", len(addresses), "landuse", len(landuse),
      "roads", len(roads), "furniture", len(furniture), flush=True)


# ----------------------------------------------------------- tag dictionary
kcount, vcount = Counter(), defaultdict(Counter)
for _nid, (_lon, _lat, t) in nodes.items():
    for k, v in t.items():
        kcount[k] += 1
        vcount[k][v] += 1
for _wid, (_nds, t) in ways.items():
    for k, v in t.items():
        kcount[k] += 1
        vcount[k][v] += 1

# ----------------------------------------------------------- enrich POIs
pois = list(csv.DictReader(open(os.path.join(OUT, "region14_pois.csv"), encoding="utf-8-sig")))
stop_pts = [(s["lon"], s["lat"], s["name"], s["kind"]) for s in stops if s["name"]]
for r in pois:
    lon, lat = float(r["lon"]), float(r["lat"])
    loc = locate(lon, lat)
    r["nahiye"] = loc["nahiye"]
    r["mahalle"] = loc["mahalle"]
    best, bkind, bdist = "", "", None
    for slon, slat, snm, skind in stop_pts:
        d = hav((lon, lat), (slon, slat))
        if bdist is None or d < bdist:
            best, bkind, bdist = snm, skind, d
    r["nearest_stop"] = best
    r["nearest_stop_kind"] = bkind
    r["nearest_stop_m"] = round(bdist) if bdist is not None else ""

EXTRA = ["nahiye", "mahalle", "nearest_stop", "nearest_stop_kind", "nearest_stop_m"]
old = [k for k in pois[0].keys() if k not in EXTRA]
with open(os.path.join(OUT, "region14_pois.csv"), "w", newline="", encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=old + EXTRA, extrasaction="ignore")
    w.writeheader()
    w.writerows(pois)
print("POIs enriched:", len(pois), flush=True)

# ----------------------------------------------------------- writes
def write_csv(name, rows, drop=()):
    rows = [{k: v for k, v in r.items() if k not in drop and not k.startswith("_")} for r in rows]
    if not rows:
        return
    with open(os.path.join(OUT, name), "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0].keys()), extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    print("wrote", name, len(rows), flush=True)


def write_geojson(name, rows, geom_key="_geom"):
    feats = []
    for r in rows:
        g = r.get(geom_key)
        if g is None:
            continue
        props = {k: v for k, v in r.items() if k != geom_key and not isinstance(v, (list, dict))}
        props = {k: (round(v, 6) if isinstance(v, float) else v) for k, v in props.items()}
        feats.append({"type": "Feature", "geometry": mapping(g), "properties": props})
    json.dump({"type": "FeatureCollection", "features": feats},
              open(os.path.join(OUT, name), "w"), ensure_ascii=False)
    print("wrote", name, len(feats), flush=True)


write_csv("region14_buildings_all.csv", sorted(buildings, key=lambda b: -(b.get("area_m2") or 0)))
write_csv("region14_addresses.csv", addresses)
write_csv("region14_landuse.csv", sorted(landuse, key=lambda l: -l["area_m2"]))
write_csv("region14_roads.csv", sorted(roads, key=lambda r: -r["length_m"]), drop=("coords",))
write_csv("region14_furniture.csv", furniture)
write_csv("region14_transit_routes.csv", route_rows)
write_csv("region14_transit_stops.csv", sorted(stops, key=lambda s: (s["kind"], s["name"])))

json.dump({"type": "FeatureCollection", "features": admin_features},
          open(os.path.join(OUT, "region14_mahalleh.geojson"), "w"), ensure_ascii=False)
print("wrote region14_mahalleh.geojson", len(admin_features), flush=True)

# transit routes as lines
feats = []
for r, f in zip(route_rows, route_feats):
    feats.append(f)
json.dump({"type": "FeatureCollection", "features": feats},
          open(os.path.join(OUT, "region14_transit_routes.geojson"), "w"), ensure_ascii=False)

write_geojson("region14_buildings.geojson", buildings)
write_geojson("region14_landuse.geojson", landuse)

# roads geojson (with coords)
feats = []
for r in roads:
    if len(r["coords"]) >= 2:
        props = {k: v for k, v in r.items() if k != "coords"}
        feats.append({"type": "Feature", "geometry": mapping(LineString(r["coords"])),
                      "properties": props})
json.dump({"type": "FeatureCollection", "features": feats},
          open(os.path.join(OUT, "region14_roads.geojson"), "w"), ensure_ascii=False)

with open(os.path.join(OUT, "region14_tags_dictionary.csv"), "w", newline="", encoding="utf-8-sig") as f:
    w = csv.writer(f)
    w.writerow(["key", "count", "top_values"])
    for k, n in kcount.most_common():
        w.writerow([k, n, "; ".join(f"{v} ({c})" for v, c in vcount[k].most_common(6))])

# ----------------------------------------------------------- stats
road_km = sum(r["length_m"] for r in roads) / 1000
named_road_km = sum(r["length_m"] for r in roads if r["name"]) / 1000
lu = defaultdict(lambda: [0, 0])
for l in landuse:
    lu[l["type"]][0] += 1
    lu[l["type"]][1] += l["area_m2"]
mahalle_count = Counter()
for r in pois:
    if r["mahalle"]:
        mahalle_count[r["mahalle"]] += 1
stats = {
    "pois": len(pois),
    "pois_named": sum(1 for r in pois if r["has_name"] == "بله"),
    "pois_with_mahalle": sum(1 for r in pois if r["mahalle"]),
    "pois_with_nahiye": sum(1 for r in pois if r["nahiye"]),
    "nahiye": sum(1 for a in admin_index if a["level"] == "10"),
    "mahalle": sum(1 for a in admin_index if a["level"] == "11"),
    "buildings": len(buildings),
    "named_buildings": sum(1 for b in buildings if b["name"]),
    "building_area_m2": sum(b["area_m2"] for b in buildings if b["area_m2"]),
    "addresses": len(addresses),
    "addresses_with_street": sum(1 for a in addresses if a["street"]),
    "landuse_polygons": len(landuse),
    "landuse_area_m2": sum(l["area_m2"] for l in landuse),
    "green_area_m2": sum(l["area_m2"] for l in landuse if l["type"] in ("park", "garden", "grass",
                                                                       "forest", "wood", "scrub",
                                                                       "meadow", "recreation_ground")),
    "landuse_breakdown": [{"type": k, "count": v[0], "area_m2": v[1]}
                          for k, v in sorted(lu.items(), key=lambda kv: -kv[1][1])],
    "roads": len(roads),
    "road_km": round(road_km, 1),
    "named_road_km": round(named_road_km, 1),
    "road_km_by_type": {},
    "furniture": dict(fcount.most_common()),
    "trees": fcount.get("درخت", 0),
    "transit_stops": len(stops),
    "transit_metro": sum(1 for s in stops if s["kind"] == "مترو"),
    "transit_routes": len(route_rows),
    "transit_operators": dict(Counter(r["operator"] for r in route_rows if r["operator"]).most_common()),
    "pois_per_mahalle": dict(mahalle_count.most_common()),
    "tag_keys": len(kcount),
}
by_type = defaultdict(float)
for r in roads:
    by_type[r["highway"]] += r["length_m"] / 1000
stats["road_km_by_type"] = {k: round(v, 1) for k, v in
                            sorted(by_type.items(), key=lambda kv: -kv[1])[:15]}
json.dump(stats, open(os.path.join(OUT, "stats_deep.json"), "w"), ensure_ascii=False, indent=1)
print(json.dumps({k: v for k, v in stats.items()
                  if k not in ("landuse_breakdown", "pois_per_mahalle", "transit_operators")},
                 ensure_ascii=False, indent=1))
