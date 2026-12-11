"""Pass C: relations (multipolygons such as parks, malls, campuses)."""
import json
import pickle
import osmium

PBF = "data/iran.osm.pbf"
B = json.load(open("data/bbox.json"))
M = 0.002
MINLON, MINLAT, MAXLON, MAXLAT = B["minlon"] - M, B["minlat"] - M, B["maxlon"] + M, B["maxlat"] + M
coords = pickle.load(open("data/node_coords.pkl", "rb"))

KEYS = {"amenity", "shop", "tourism", "leisure", "office", "healthcare", "historic",
        "craft", "sport", "public_transport", "railway", "aeroway", "emergency",
        "military", "power", "man_made", "religion", "landuse", "natural",
        "place", "highway", "building", "waterway", "club", "company"}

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
print("tagged relations:", len(rels), "member ways:", len(need))

waypts = {}
class WH(osmium.SimpleHandler):
    def way(self, w):
        if w.id in need:
            pts = [coords[n.ref] for n in w.nodes if n.ref in coords]
            if len(pts) >= 2:
                waypts[w.id] = pts

WH().apply_file(PBF, locations=False)

out = open("data/raw_relations.jsonl", "w")
n = 0
for rid, (t, ws) in rels.items():
    pts = [p for w in ws if w in waypts for p in waypts[w]]
    if not pts:
        continue
    pts = [p for p in pts if MINLON <= p[0] <= MAXLON and MINLAT <= p[1] <= MAXLAT]
    if not pts:
        continue
    rec = dict(t)
    rec.update({"__osm": "relation/%d" % rid,
                "__lon": round(sum(p[0] for p in pts) / len(pts), 7),
                "__lat": round(sum(p[1] for p in pts) / len(pts), 7)})
    out.write(json.dumps(rec, ensure_ascii=False) + "\n")
    n += 1
out.close()
print("relations written:", n)
