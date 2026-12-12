"""Pedestrian network centrality: find walking bottlenecks in District 14.

Builds a junction graph from walkable OSM ways, then computes betweenness
centrality. A segment with high betweenness lies on many shortest walks, so it
carries through traffic and is a bottleneck.

Output:
  out14/region14_walk_edges.csv     every junction-to-junction walk segment
  out14/region14_walk_mahalle.csv   centrality per official mahalle
  out14/walk14.json                 graph size, top bottleneck streets
"""
import csv
import json
import math
import os
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict

import networkx as nx
from shapely.geometry import Point, shape

BASE = os.path.dirname(os.path.abspath(__file__))
D14 = os.path.join(BASE, "data14")
OUT = os.path.join(BASE, "out14")
TILES = os.path.join(D14, "tiles")
M_LAT = 111320.0
M_LON = 111320.0 * math.cos(math.radians(35.665))
K_SOURCES = 600

WALK = {"footway", "path", "pedestrian", "steps", "living_street", "residential",
        "service", "unclassified", "tertiary", "tertiary_link", "secondary",
        "secondary_link", "primary", "primary_link"}

bd = shape(json.load(open(os.path.join(D14, "boundary_14.geojson")))["geometry"])
MINX, MINY, MAXX, MAXY = bd.bounds
off = []
for f in json.load(open(os.path.join(D14, "official_mahalle14.geojson")))["features"]:
    p = f["properties"]
    g = shape(f["geometry"]).intersection(bd)
    if not g.is_empty:
        off.append({"name": p["name"], "population": p["population"] or 0, "geom": g})

nodes, ways = {}, {}
for fn in sorted(os.listdir(TILES)):
    if not fn.endswith(".osm"):
        continue
    for _ev, el in ET.iterparse(os.path.join(TILES, fn), events=("end",)):
        if el.tag == "node":
            nodes[el.get("id")] = (float(el.get("lon")), float(el.get("lat")))
            el.clear()
        elif el.tag == "way":
            ways[el.get("id")] = ([n.get("ref") for n in el.findall("nd")],
                                  {c.get("k"): c.get("v") for c in el.findall("tag")})
            el.clear()
print("nodes", len(nodes), "ways", len(ways), flush=True)

walk = []
use = Counter()
for wid, (nds, t) in ways.items():
    if t.get("highway") not in WALK:
        continue
    pts = [r for r in nds if r in nodes]
    if len(pts) < 2:
        continue
    walk.append((wid, t.get("name", ""), t["highway"], pts))
    for r in pts:
        use[r] += 1
print("walkable ways", len(walk), flush=True)


def xy(nid):
    lon, lat = nodes[nid]
    return (lon * M_LON, lat * M_LAT)


def inside_bbox(x, y):
    return (MINX - 0.002) * M_LON <= x <= (MAXX + 0.002) * M_LON and \
           (MINY - 0.002) * M_LAT <= y <= (MAXY + 0.002) * M_LAT


edges = []
for wid, name, hw, pts in walk:
    chain = []
    acc = 0.0
    for i, nid in enumerate(pts):
        chain.append(nid)
        if i > 0:
            (x1, y1), (x2, y2) = xy(pts[i - 1]), xy(nid)
            acc += math.hypot(x2 - x1, y2 - y1)
        junction = (use[nid] >= 2) or i == 0 or i == len(pts) - 1
        if junction and len(chain) >= 2:
            a, b = chain[0], chain[-1]
            if a != b and acc > 0 and inside_bbox(*xy(a)) and inside_bbox(*xy(b)):
                edges.append((a, b, acc, wid, name, hw))
            chain = [nid]
            acc = 0.0

G = nx.Graph()
for a, b, w, _wid, _n, _h in edges:
    if G.has_edge(a, b) and G[a][b]["weight"] <= w:
        continue
    G.add_edge(a, b, weight=w)
comp = max(nx.connected_components(G), key=len)
G = G.subgraph(comp).copy()
for n in G.nodes:
    G.nodes[n]["x"], G.nodes[n]["y"] = xy(n)
print("graph nodes", G.number_of_nodes(), "edges", G.number_of_edges(),
      "components", 1, flush=True)

k = min(K_SOURCES, G.number_of_nodes())
bc = nx.betweenness_centrality(G, k=k, weight="weight", seed=1, normalized=True)

seg = defaultdict(lambda: {"len": 0.0, "bc": [], "name": "", "hw": "", "mid": (0, 0)})
for a, b, data in G.edges(data=True):
    key = tuple(sorted((a, b)))
    s = seg[key]
    s["len"] += data["weight"]
    s["bc"].append(bc[a])
    s["bc"].append(bc[b])
    s["mid"] = ((G.nodes[a]["x"] + G.nodes[b]["x"]) / 2,
                (G.nodes[a]["y"] + G.nodes[b]["y"]) / 2)
for wid, name, hw, pts in walk:
    for i in range(len(pts) - 1):
        key = tuple(sorted((pts[i], pts[i + 1])))
        if key in seg:
            seg[key]["name"] = name
            seg[key]["hw"] = hw

rows = []
for (a, b), s in seg.items():
    if s["len"] <= 0:
        continue
    x, y = s["mid"]
    if not (bd.contains(Point(x / M_LON, y / M_LAT))):
        continue
    rows.append({"street": s["name"], "highway": s["hw"],
                 "length_m": round(s["len"], 1),
                 "betweenness": round(sum(s["bc"]) / len(s["bc"]), 8),
                 "lat": round(y / M_LAT, 6), "lon": round(x / M_LON, 6)})
rows.sort(key=lambda r: -r["betweenness"])
top_cut = rows[len(rows) // 20]["betweenness"] if len(rows) > 20 else 0
for r in rows:
    r["bottleneck"] = "بله" if r["betweenness"] >= top_cut else ""
with open(os.path.join(OUT, "region14_walk_edges.csv"), "w", newline="",
          encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
    w.writeheader()
    w.writerows(rows)

mrows = []
for o in off:
    g = o["geom"]
    mine = [r for r in rows if g.contains(Point(r["lon"], r["lat"]))]
    if not mine:
        mrows.append({"mahalle": o["name"], "segments": 0, "mean_betweenness": 0,
                      "bottleneck_segments": 0})
        continue
    mrows.append({
        "mahalle": o["name"], "population": o["population"],
        "segments": len(mine),
        "segments_per_km2": round(len(mine) / (g.area * M_LAT * M_LON / 1e6)),
        "mean_betweenness": round(sum(r["betweenness"] for r in mine) / len(mine), 8),
        "max_betweenness": round(max(r["betweenness"] for r in mine), 8),
        "bottleneck_segments": sum(1 for r in mine if r["bottleneck"]),
        "bottleneck_per_km2": round(sum(1 for r in mine if r["bottleneck"]) /
                                    (g.area * M_LAT * M_LON / 1e6), 1),
    })
mrows.sort(key=lambda r: -r["bottleneck_segments"])
with open(os.path.join(OUT, "region14_walk_mahalle.csv"), "w", newline="",
          encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=list(mrows[0].keys()))
    w.writeheader()
    w.writerows(mrows)

by_street = Counter()
for r in rows:
    if r["street"]:
        by_street[r["street"]] += r["betweenness"] * r["length_m"]
top = [{"street": k, "score": round(v, 1)} for k, v in by_street.most_common(10)]
summary = {
    "walkable_ways": len(walk),
    "graph_nodes": G.number_of_nodes(),
    "graph_edges": G.number_of_edges(),
    "segments": len(rows),
    "betweenness_sources": k,
    "weight": "طول مسیر (متر)",
    "bottleneck_cut": round(top_cut, 8),
    "bottleneck_segments": sum(1 for r in rows if r["bottleneck"]),
    "top_bottleneck_streets": top,
    "worst_mahalle": mrows[:5],
    "note": "بین‌بری روی شبکه عابر پیاده؛ معبرهای ماشین‌رو سنگین حذف شد.",
}
json.dump(summary, open(os.path.join(OUT, "walk14.json"), "w"),
          ensure_ascii=False, indent=1)
print("segments", len(rows), "bottlenecks", summary["bottleneck_segments"])
for t in top[:8]:
    print(t)
