"""Pass A: collect node coordinates in bbox + POI nodes."""
import json
import pickle
import osmium

PBF = "data/iran.osm.pbf"
B = json.load(open("data/bbox.json"))
M = 0.002
MINLON, MINLAT, MAXLON, MAXLAT = B["minlon"] - M, B["minlat"] - M, B["maxlon"] + M, B["maxlat"] + M

KEYS = {"amenity", "shop", "tourism", "leisure", "office", "healthcare", "historic",
        "craft", "sport", "public_transport", "railway", "aeroway", "emergency",
        "military", "power", "man_made", "religion", "landuse", "natural",
        "place", "highway", "barrier", "building", "waterway", "club", "company"}

coords = {}
out = open("data/raw_nodes.jsonl", "w")

class H(osmium.SimpleHandler):
    def node(self, n):
        lon, lat = n.location.lon, n.location.lat
        if not (MINLON <= lon <= MAXLON and MINLAT <= lat <= MAXLAT):
            return
        coords[n.id] = (round(lon, 7), round(lat, 7))
        t = {k: v for k, v in n.tags}
        if t and (t.get("name") or KEYS & set(t)):
            t.update({"__osm": "node/%d" % n.id, "__lon": lon, "__lat": lat})
            out.write(json.dumps(t, ensure_ascii=False) + "\n")

H().apply_file(PBF, locations=False)
out.close()
pickle.dump(coords, open("data/node_coords.pkl", "wb"), protocol=4)
print("bbox nodes:", len(coords))
