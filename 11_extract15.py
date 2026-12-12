"""Extract every tagged element inside Tehran District 15 from the Iran OSM extract."""
import json
import math
import os
import pickle
import osmium
from shapely import wkt
from shapely.geometry import Point, Polygon

PBF = "data/iran.osm.pbf"
poly = wkt.loads(open("data/boundary_15.wkt").read())
MINX, MINY, MAXX, MAXY = poly.bounds
M = 0.004  # ~450 m margin so border-crossing ways are kept
LON0, LAT0, LON1, LAT1 = MINX - M, MINY - M, MAXX + M, MAXY + M

KEYS = {"amenity", "shop", "tourism", "leisure", "office", "healthcare", "historic",
        "craft", "sport", "public_transport", "railway", "aeroway", "emergency",
        "military", "power", "man_made", "religion", "landuse", "natural",
        "place", "highway", "barrier", "building", "waterway", "club", "company",
        "industrial", "advertising", "golf", "cemetery", "bridge", "tunnel"}

os.makedirs("data", exist_ok=True)


def inside(lon, lat):
    return poly.contains(Point(lon, lat))


coords = {}


class NH(osmium.SimpleHandler):
    def node(self, n):
        lon, lat = n.location.lon, n.location.lat
        if LON0 <= lon <= LON1 and LAT0 <= lat <= LAT1:
            coords[n.id] = (round(lon, 7), round(lat, 7))


NH().apply_file(PBF, locations=False)
print("cached node coords:", len(coords), flush=True)

nodes = open("data/15_nodes.jsonl", "w")


class N2(osmium.SimpleHandler):
    def node(self, n):
        lon, lat = n.location.lon, n.location.lat
        if not (LON0 <= lon <= LON1 and LAT0 <= lat <= LAT1):
            return
        if not inside(lon, lat):
            return
        t = {k: v for k, v in n.tags}
        if not t or not (t.get("name") or KEYS & set(t)):
            return
        t.update({"__osm": "node/%d" % n.id, "__lon": lon, "__lat": lat})
        nodes.write(json.dumps(t, ensure_ascii=False) + "\n")


N2().apply_file(PBF, locations=False)
nodes.close()
print("node records written", flush=True)

poi = open("data/15_ways.jsonl", "w")
roads = open("data/15_roads.jsonl", "w")
bld = open("data/15_buildings.jsonl", "w")
cnt = {"poi": 0, "road": 0, "bld": 0}


def hav(a, b):
    R = 6371008.8
    lon1, lat1 = a
    lon2, lat2 = b
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))


class WH(osmium.SimpleHandler):
    def way(self, w):
        pts = [coords[n.ref] for n in w.nodes if n.ref in coords]
        if len(pts) < 2:
            return
        if not any(LON0 <= p[0] <= LON1 and LAT0 <= p[1] <= LAT1 for p in pts):
            return
        t = {k: v for k, v in w.tags}
        if not t:
            return
        is_road = bool(t.get("highway")) and bool(t.get("name"))
        if is_road:
            length = sum(hav(pts[i], pts[i + 1]) for i in range(len(pts) - 1))
            rec = dict(t)
            rec.update({"__osm": "way/%d" % w.id, "__length_m": round(length),
                        "__coords": pts})
            roads.write(json.dumps(rec, ensure_ascii=False) + "\n")
            cnt["road"] += 1
        if not (t.get("name") or KEYS & set(t)):
            return
        closed = len(pts) >= 4 and pts[0] == pts[-1]
        area = None
        if closed:
            try:
                g = Polygon(pts)
                if not g.is_valid:
                    g = g.buffer(0)
                c = g.representative_point()
                area = g.area * 111320 * 111320 * math.cos(math.radians(c.y))
            except Exception:
                c = type("P", (), {"x": sum(p[0] for p in pts) / len(pts),
                                   "y": sum(p[1] for p in pts) / len(pts)})()
        else:
            c = type("P", (), {"x": sum(p[0] for p in pts) / len(pts),
                               "y": sum(p[1] for p in pts) / len(pts)})()
        if not inside(c.x, c.y):
            if not any(inside(p[0], p[1]) for p in pts):
                return
        rec = dict(t)
        rec.update({"__osm": "way/%d" % w.id, "__lon": round(c.x, 7), "__lat": round(c.y, 7)})
        if area:
            rec["__area_m2"] = round(area)
        if t.get("building") or t.get("building:part"):
            bld.write(json.dumps(rec, ensure_ascii=False) + "\n")
            cnt["bld"] += 1
        poi.write(json.dumps(rec, ensure_ascii=False) + "\n")
        cnt["poi"] += 1


WH().apply_file(PBF, locations=False)
poi.close()
roads.close()
bld.close()
print("ways:", cnt, flush=True)

rels = {}


class RH(osmium.SimpleHandler):
    def relation(self, r):
        t = {k: v for k, v in r.tags}
        if not t or not (t.get("name") or KEYS & set(t)):
            return
        ways = [m.ref for m in r.members if m.type == "w"]
        if not ways:
            return
        rels[r.id] = (t, ways)


RH().apply_file(PBF, locations=False)
need = {w for _, ws in rels.values() for w in ws}
waypts = {}


class WH2(osmium.SimpleHandler):
    def way(self, w):
        if w.id in need:
            pts = [coords[n.ref] for n in w.nodes if n.ref in coords]
            if len(pts) >= 2:
                waypts[w.id] = pts


WH2().apply_file(PBF, locations=False)

out = open("data/15_relations.jsonl", "w")
n = 0
for rid, (t, ws) in rels.items():
    pts = [p for w in ws if w in waypts for p in waypts[w]]
    if not pts:
        continue
    if not any(inside(p[0], p[1]) for p in pts):
        continue
    c = (sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))
    rec = dict(t)
    rec.update({"__osm": "relation/%d" % rid, "__lon": round(c[0], 7), "__lat": round(c[1], 7)})
    out.write(json.dumps(rec, ensure_ascii=False) + "\n")
    n += 1
out.close()
pickle.dump(coords, open("data/15_coords.pkl", "wb"), protocol=4)
print("relations:", n, flush=True)
print("DONE")
