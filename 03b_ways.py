"""Pass B: ways (POIs, buildings, streets) using cached node coords."""
import json
import math
import pickle
import osmium
from shapely.geometry import Polygon

PBF = "data/iran.osm.pbf"
B = json.load(open("data/bbox.json"))
M = 0.002
MINLON, MINLAT, MAXLON, MAXLAT = B["minlon"] - M, B["minlat"] - M, B["maxlon"] + M, B["maxlat"] + M
coords = pickle.load(open("data/node_coords.pkl", "rb"))

KEYS = {"amenity", "shop", "tourism", "leisure", "office", "healthcare", "historic",
        "craft", "sport", "public_transport", "railway", "aeroway", "emergency",
        "military", "power", "man_made", "religion", "landuse", "natural",
        "place", "highway", "barrier", "building", "waterway", "club", "company"}

poi = open("data/raw_ways.jsonl", "w")
roads = open("data/raw_roads.jsonl", "w")
cnt = {"poi": 0, "road": 0}

def hav(a, b):
    R = 6371008.8
    lon1, lat1 = a
    lon2, lat2 = b
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))

class H(osmium.SimpleHandler):
    def way(self, w):
        nds = [n.ref for n in w.nodes]
        pts = [coords[n] for n in nds if n in coords]
        if len(pts) < 2:
            return
        if not any(MINLON <= p[0] <= MAXLON and MINLAT <= p[1] <= MAXLAT for p in pts):
            return
        t = {k: v for k, v in w.tags}
        if t.get("highway") and t.get("name"):
            length = sum(hav(pts[i], pts[i + 1]) for i in range(len(pts) - 1))
            rec = dict(t)
            rec.update({"__osm": "way/%d" % w.id, "__length_m": round(length),
                        "__coords": pts if len(pts) <= 400 else pts[:400]})
            roads.write(json.dumps(rec, ensure_ascii=False) + "\n")
            cnt["road"] += 1
        if not t or not (t.get("name") or KEYS & set(t)):
            return
        if len(pts) >= 4 and pts[0] == pts[-1]:
            try:
                g = Polygon(pts)
                if not g.is_valid:
                    g = g.buffer(0)
                c = g.representative_point()
                area = g.area * 111320 * 111320 * math.cos(math.radians(c.y))
            except Exception:
                c = Polygon(pts).centroid
                area = None
        else:
            sx = sum(p[0] for p in pts) / len(pts)
            sy = sum(p[1] for p in pts) / len(pts)
            c = type("P", (), {"x": sx, "y": sy})()
            area = None
        rec = dict(t)
        rec.update({"__osm": "way/%d" % w.id, "__lon": round(c.x, 7), "__lat": round(c.y, 7)})
        if area:
            rec["__area_m2"] = round(area)
        poi.write(json.dumps(rec, ensure_ascii=False) + "\n")
        cnt["poi"] += 1

H().apply_file(PBF, locations=False)
poi.close()
roads.close()
print(cnt)
