"""Extract bus and metro lines inside District 15 and save the stops.

Route relations are read from the PBF. Their member ways are stitched in
order, cut at the district border and saved as lines. Stops come from the
tagged nodes. Outputs:
  data/15_transit_lines.jsonl
  data/15_transit_stops.jsonl
  out/clean/tehran15_transit_lines.csv
  out/clean/tehran15_transit_lines.geojson
"""
import csv
import json
import math
import os
import pickle

import osmium
from shapely import wkt
from shapely.geometry import LineString, Point, Polygon, MultiPolygon, mapping
from shapely.ops import unary_union

PBF = "data/iran.osm.pbf"
boundary = wkt.loads(open("data/boundary_15.wkt").read())
coords = pickle.load(open("data/15_coords.pkl", "rb"))
MINX, MINY, MAXX, MAXY = boundary.bounds
MARGIN = 0.004

MODES = {"bus", "trolleybus", "tram", "subway", "light_rail", "train"}


def hav(a, b):
    R = 6371008.8
    lon1, lat1 = a
    lon2, lat2 = b
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))


def line_len(pts):
    return sum(hav(pts[i], pts[i + 1]) for i in range(len(pts) - 1))


def stitch(ways):
    """Join way coordinate lists by shared endpoints, in either direction."""
    rest = [list(w) for w in ways if len(w) >= 2]
    out = []
    while rest:
        chain = rest.pop(0)
        changed = True
        while changed and rest:
            changed = False
            for i, w in enumerate(rest):
                if w[0] == chain[-1]:
                    chain = chain + w[1:]
                elif w[-1] == chain[-1]:
                    chain = chain + list(reversed(w))[1:]
                elif w[-1] == chain[0]:
                    chain = w[:-1] + chain
                elif w[0] == chain[0]:
                    chain = list(reversed(w))[:-1] + chain
                else:
                    continue
                rest.pop(i)
                changed = True
                break
        out.append(chain)
    return out


# ---------- route relations and their member ways ----------
rels = {}


class RH(osmium.SimpleHandler):
    def relation(self, r):
        t = {k: v for k, v in r.tags}
        if t.get("route") not in MODES or t.get("type") != "route":
            return
        ways = [m.ref for m in r.members if m.type == "w"]
        if ways:
            rels[r.id] = {"tags": t, "ways": ways}


RH().apply_file(PBF, locations=False)
print("route relations:", len(rels), flush=True)
need = {w for r in rels.values() for w in r["ways"]}
waypts = {}


class WH(osmium.SimpleHandler):
    def way(self, w):
        if w.id not in need:
            return
        pts = [coords[n.ref] for n in w.nodes if n.ref in coords]
        if len(pts) >= 2:
            waypts[w.id] = pts


WH().apply_file(PBF, locations=False)

# neighborhood polygons for the per-line hood list
hood_polys = []
hoods_path = "out/clean/tehran15_neighborhoods.geojson"
if os.path.exists(hoods_path):
    for f in json.load(open(hoods_path, encoding="utf-8"))["features"]:
        if f["properties"].get("place") == "quarter":
            continue
        g = f["geometry"]
        if g["type"] == "Polygon":
            hood_polys.append((f["properties"]["name"], Polygon(g["coordinates"][0])))
        elif g["type"] == "MultiPolygon":
            for poly in g["coordinates"]:
                hood_polys.append((f["properties"]["name"], Polygon(poly[0])))

lines = []
for rid, r in rels.items():
    parts = []
    for chain in stitch([waypts[w] for w in r["ways"] if w in waypts]):
        try:
            g = LineString(chain).intersection(boundary)
        except Exception:
            continue
        if g.is_empty:
            continue
        for part in getattr(g, "geoms", [g]):
            if part.geom_type == "LineString" and len(part.coords) >= 2:
                parts.append(part)
    if not parts:
        continue
    hoods = []
    for part in parts:
        cs = list(part.coords)
        for i in range(len(cs) - 1):
            mx = (cs[i][0] + cs[i + 1][0]) / 2
            my = (cs[i][1] + cs[i + 1][1]) / 2
            for nm, hp in hood_polys:
                if hp.contains(Point(mx, my)):
                    if nm not in hoods:
                        hoods.append(nm)
                    break
    length = round(sum(line_len(list(p.coords)) for p in parts))
    t = r["tags"]
    lines.append({
        "__osm": "relation/%d" % rid,
        "__coords": [list(p.coords) for p in parts],
        "__length_m": length,
        "__hoods": hoods,
        "route": t["route"],
        "ref": t.get("ref") or "",
        "name": t.get("name") or "",
        "from": t.get("from") or "",
        "to": t.get("to") or "",
        "operator": t.get("operator") or "",
        "network": t.get("network") or "",
        "colour": t.get("colour") or "",
    })

with open("data/15_transit_lines.jsonl", "w", encoding="utf-8") as f:
    for rec in lines:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")

# ---------- stops from tagged nodes ----------
MINX2, MINY2 = MINX - MARGIN, MINY - MARGIN
MAXX2, MAXY2 = MAXX + MARGIN, MAXY + MARGIN
stops = []
for line in open("data/15_nodes.jsonl", encoding="utf-8"):
    d = json.loads(line)
    lon, lat = d.get("__lon"), d.get("__lat")
    if lon is None or not (MINX2 <= lon <= MAXX2 and MINY2 <= lat <= MAXY2):
        continue
    if not boundary.contains(Point(lon, lat)):
        continue
    mode = kind = None
    if d.get("railway") == "subway_entrance":
        mode, kind = "metro", "entrance"
    elif d.get("railway") == "station" and (d.get("station") == "subway" or d.get("subway") == "yes"):
        mode, kind = "metro", "station"
    elif (d.get("highway") in ("bus_stop", "bus_station")
          or d.get("amenity") == "bus_station"
          or (d.get("public_transport") in ("platform", "stop_position")
              and str(d.get("bus")) in ("yes", "true"))):
        mode, kind = "bus", "stop"
    if not mode:
        continue
    stops.append({"__osm": d["__osm"], "__lat": round(lat, 7), "__lon": round(lon, 7),
                  "mode": mode, "kind": kind, "name": d.get("name") or ""})

with open("data/15_transit_stops.jsonl", "w", encoding="utf-8") as f:
    for rec in stops:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")

os.makedirs("out/clean", exist_ok=True)
with open("out/clean/tehran15_transit_lines.csv", "w", newline="", encoding="utf-8-sig") as f:
    w = csv.writer(f)
    w.writerow(["osm_id", "route", "ref", "name", "from", "to", "operator",
                "length_m", "hoods"])
    for r in lines:
        w.writerow([r["__osm"], r["route"], r["ref"], r["name"], r["from"], r["to"],
                    r["operator"], r["__length_m"], "، ".join(r["__hoods"])])

feats = []
for r in lines:
    g = ({"type": "LineString", "coordinates": r["__coords"][0]}
         if len(r["__coords"]) == 1 else
         {"type": "MultiLineString", "coordinates": r["__coords"]})
    props = {k: v for k, v in r.items() if not k.startswith("__")}
    props["osm_id"] = r["__osm"]
    props["length_m"] = r["__length_m"]
    props["hoods"] = "، ".join(r["__hoods"])
    feats.append({"type": "Feature", "geometry": g, "properties": props})
json.dump({"type": "FeatureCollection", "features": feats},
          open("out/clean/tehran15_transit_lines.geojson", "w", encoding="utf-8"),
          ensure_ascii=False)

print("bus lines:", sum(1 for r in lines if r["route"] in ("bus", "trolleybus", "tram")),
      "metro lines:", sum(1 for r in lines if r["route"] in ("subway", "light_rail")),
      "stops:", len(stops), flush=True)
print("DONE")
