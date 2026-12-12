"""Find Tehran District 15 (منطقه ۱۵) administrative relation and build its polygon."""
import json
import os
import osmium
from shapely import wkt
from shapely.geometry import LineString, mapping, Polygon, MultiPolygon
from shapely.ops import polygonize, unary_union

PBF = "data/iran.osm.pbf"

cands = {}


class RH(osmium.SimpleHandler):
    def relation(self, r):
        t = dict(r.tags)
        name = (t.get("name") or "") + " " + (t.get("name:en") or "")
        if t.get("boundary") == "administrative" and t.get("admin_level") in ("9", "10"):
            if "۱۵" in name or "15" in name:
                cands[r.id] = (t, [m.ref for m in r.members if m.type == "w"])


RH().apply_file(PBF, locations=False)
print("candidates:", len(cands))
for rid, (t, w) in cands.items():
    print(rid, "|", t.get("admin_level"), "|", t.get("name"), "|", t.get("name:en"),
          "| ways:", len(w), "| ref:", t.get("ref"))

# choose the Tehran municipality district 15 relation
pick = None
for rid, (t, w) in cands.items():
    name = t.get("name") or ""
    if "تهران" in name and ("۱۵" in name or "15" in name) and t.get("name:en"):
        pick = rid
        break
if pick is None:
    raise SystemExit("district 15 relation not found")

t, wids = cands[pick]
print("PICKED:", pick, t.get("name"), t.get("name:en"))

coords = {}
need = set(wids)

MINLON, MINLAT, MAXLON, MAXLAT = 51.25, 35.55, 51.55, 35.85


class NH(osmium.SimpleHandler):
    def node(self, n):
        lon, lat = n.location.lon, n.location.lat
        if MINLON <= lon <= MAXLON and MINLAT <= lat <= MAXLAT:
            coords[n.id] = (lon, lat)


NH().apply_file(PBF, locations=False)
print("coord cache:", len(coords))

coords_way = {}


class WH(osmium.SimpleHandler):
    def way(self, w):
        if w.id in need:
            coords_way[w.id] = [(n.ref, *coords[n.ref]) for n in w.nodes if n.ref in coords]

WH().apply_file(PBF, locations=False)

lines = []
for w in wids:
    pts = [(lon, lat) for _, lon, lat in coords_way.get(w, [])]
    if len(pts) >= 2:
        lines.append(LineString(pts))
print("rings from ways:", len(lines))
polys = list(polygonize(unary_union(lines)))
print("polygons:", len(polys))
if not polys:
    raise SystemExit("could not close boundary")
poly = unary_union(polys).buffer(0)
if isinstance(poly, MultiPolygon):
    poly = max(poly.geoms, key=lambda g: g.area)

os.makedirs("data", exist_ok=True)
open("data/boundary_15.wkt", "w").write(poly.wkt)
json.dump({"type": "Feature", "properties": {"osm_id": "relation/%d" % pick,
                                             "name": t.get("name"), "name_en": t.get("name:en")},
           "geometry": mapping(poly)},
          open("data/boundary_15.geojson", "w"), ensure_ascii=False)
minx, miny, maxx, maxy = poly.bounds
json.dump({"minlon": minx, "minlat": miny, "maxlon": maxx, "maxlat": maxy},
          open("data/bbox15.json", "w"))
area = poly.area * 111.32 ** 2 * 0.81
print("bbox:", [round(v, 5) for v in poly.bounds], "area_km2:", round(area, 2),
      "vertices:", len(poly.exterior.coords))
