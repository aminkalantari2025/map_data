"""Rebuild data/15_green_areas.jsonl.

Ways come from data/15_ways.jsonl (closed tagged polygons).
Multipolygon relations come from the PBF: their member ways are stitched
into outer and inner rings before the area is measured, so a park that is
split into several pieces gets one correct area with the holes removed.
"""
import json
import math
import pickle

import osmium
from shapely import wkt
from shapely.geometry import LineString, Point
from shapely.ops import polygonize, unary_union

PBF = "data/iran.osm.pbf"
poly = wkt.loads(open("data/boundary_15.wkt").read())
coords = pickle.load(open("data/15_coords.pkl", "rb"))

LEISURE = {"park", "garden", "recreation_ground"}
LANDUSE = {"grass", "forest", "meadow", "allotments", "village_green", "recreation_ground"}
NATURAL = {"wood", "scrub", "grassland", "heath"}


def is_green(t):
    return (t.get("leisure") in LEISURE or t.get("landuse") in LANDUSE
            or t.get("natural") in NATURAL)


def area_m2(g):
    c = g.representative_point()
    return g.area * 111320.0 * 111320.0 * math.cos(math.radians(c.y))


def stitch_rings(lines):
    """Join member ways and return the closed rings they form."""
    if not lines:
        return []
    rings = list(polygonize(unary_union(lines)))
    if rings:
        return rings
    # endpoint snapping fallback: close small gaps between ring pieces
    segs = {}
    for ln in lines:
        cs = list(ln.coords)
        segs.setdefault((round(cs[0][0], 6), round(cs[0][1], 6)), []).append(
            (round(cs[-1][0], 6), round(cs[-1][1], 6)))
        segs.setdefault((round(cs[-1][0], 6), round(cs[-1][1], 6)), []).append(
            (round(cs[0][0], 6), round(cs[0][1], 6)))
    seen = set()
    out = []
    for start in segs:
        if start in seen:
            continue
        path = [start]
        cur = start
        seen.add(cur)
        while cur in segs and segs[cur]:
            nxt = segs[cur].pop()
            if nxt in seen:
                if nxt == start and len(path) >= 3:
                    out.append(LineString(path + [start]))
                break
            seen.add(nxt)
            path.append(nxt)
            cur = nxt
    return list(polygonize(unary_union(out))) if out else []


# ---------- relations: tags and member ways ----------
rels = {}


class RH(osmium.SimpleHandler):
    def relation(self, r):
        t = {k: v for k, v in r.tags}
        if not is_green(t):
            return
        members = [(m.ref, (m.role or "outer")) for m in r.members if m.type == "w"]
        if members:
            rels[r.id] = {"tags": t, "members": members}


RH().apply_file(PBF, locations=False)
need = {ref for r in rels.values() for ref, _ in r["members"]}
print("green relations:", len(rels), "member ways:", len(need), flush=True)

waypts = {}


class WH(osmium.SimpleHandler):
    def way(self, w):
        if w.id not in need:
            return
        pts = [coords[n.ref] for n in w.nodes if n.ref in coords]
        if len(pts) >= 2:
            waypts[w.id] = pts


WH().apply_file(PBF, locations=False)

rel_rows = []
member_way_ids = set()
no_ring = 0
for rid, r in rels.items():
    outer, inner = [], []
    for ref, role in r["members"]:
        member_way_ids.add("way/%d" % ref)
        pts = waypts.get(ref)
        if not pts:
            continue
        (inner if role == "inner" else outer).append(LineString(pts))
    opolys = stitch_rings(outer)
    ipolys = stitch_rings(inner)
    if not opolys:
        no_ring += 1
        continue
    parts = []
    for op in opolys:
        holes = [ip for ip in ipolys if op.contains(ip.representative_point())]
        g = op.difference(unary_union(holes)) if holes else op
        if g.is_empty:
            continue
        parts.append(g)
    if not parts:
        continue
    geom = unary_union(parts)  # nested outer rings count only once
    parts = [geom] if geom.geom_type == "Polygon" else list(geom.geoms)
    big = max(parts, key=lambda g: g.area)
    c = big.representative_point()
    if not poly.contains(Point(c.x, c.y)):
        if not any(poly.contains(Point(g.representative_point().x,
                                       g.representative_point().y)) for g in parts):
            continue
    rec = dict(r["tags"])
    rec.update({"__osm": "relation/%d" % rid, "__lon": round(c.x, 7),
                "__lat": round(c.y, 7),
                "__area_m2": round(sum(area_m2(g) for g in parts))})
    rec["__parts"] = len(parts)
    rel_rows.append(rec)
    print("relation/%d %-22s parts=%d holes=%d area=%.0f m2" %
          (rid, (r["tags"].get("name") or "")[:22], len(parts), len(ipolys), rec["__area_m2"]),
          flush=True)

# ---------- closed green ways ----------
way_rows = []
for line in open("data/15_ways.jsonl", encoding="utf-8"):
    d = json.loads(line)
    if not is_green(d) or d.get("__area_m2") is None:
        continue
    if d["__osm"] in member_way_ids:
        continue  # counted through its multipolygon relation
    rec = {k: v for k, v in d.items() if k not in ("__coords",)}
    way_rows.append(rec)

with open("data/15_green_areas.jsonl", "w", encoding="utf-8") as f:
    for rec in rel_rows + way_rows:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")

tot = sum(r["__area_m2"] for r in rel_rows + way_rows)
print("relations without a closed ring (outside region or broken):", no_ring, flush=True)
print("ways:", len(way_rows), "relations:", len(rel_rows),
      "total km2:", round(tot / 1e6, 3), flush=True)
