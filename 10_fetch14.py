"""Fetch OSM data for Tehran District 14 (relation 6729033) from the OSM API.

Step 1: get the boundary polygon from Nominatim.
Step 2: download the district bounding box in tiles (api.openstreetmap.org/api/0.6/map).
Tiles are cached in data14/tiles/, so the script can be re-run safely.
"""
import json
import math
import os
import time
import urllib.parse
import urllib.request

UA = "tehran-mapdata-research/1.0 (open data extraction; contact: local)"
BASE = os.path.dirname(os.path.abspath(__file__))
D14 = os.path.join(BASE, "data14")
TILES = os.path.join(D14, "tiles")
os.makedirs(TILES, exist_ok=True)
REL = 6729033
TILE = 0.015          # degrees per tile side
SLEEP = 1.0


def get(url, timeout=180, tries=4):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            last = e
            code = getattr(e, "code", None)
            if code in (400, 404):
                raise
            time.sleep(3 * (i + 1))
    raise last


def boundary():
    path = os.path.join(D14, "boundary_14.geojson")
    if os.path.exists(path):
        return json.load(open(path))
    q = urllib.parse.urlencode({"q": "منطقه ۱۴ شهر تهران", "format": "jsonv2",
                                "polygon_geojson": 1, "limit": 5})
    data = json.loads(get("https://nominatim.openstreetmap.org/search?" + q, timeout=60))
    hit = None
    for d in data:
        if d.get("osm_type") == "relation" and d.get("osm_id") == REL:
            hit = d
            break
    if hit is None:
        raise SystemExit("boundary relation %d not found" % REL)
    gj = {"type": "Feature",
          "properties": {"osm_id": "relation/%d" % REL, "name": hit["display_name"]},
          "geometry": hit["geojson"]}
    json.dump(gj, open(path, "w"), ensure_ascii=False)
    return gj


def main():
    bd = boundary()
    ring = bd["geometry"]["coordinates"][0]
    lons = [p[0] for p in ring]
    lats = [p[1] for p in ring]
    bbox = [min(lons), min(lats), max(lons), max(lats)]
    json.dump(bbox, open(os.path.join(D14, "bbox.json"), "w"))
    print("bbox", [round(v, 5) for v in bbox], flush=True)

    nx = math.ceil((bbox[2] - bbox[0]) / TILE)
    ny = math.ceil((bbox[3] - bbox[1]) / TILE)
    print("tiles", nx, "x", ny, "=", nx * ny, flush=True)
    done = skipped = 0
    for iy in range(ny):
        for ix in range(nx):
            x0 = bbox[0] + ix * TILE
            y0 = bbox[1] + iy * TILE
            x1 = min(x0 + TILE, bbox[2])
            y1 = min(y0 + TILE, bbox[3])
            out = os.path.join(TILES, "%02d_%02d.osm" % (iy, ix))
            if os.path.exists(out) and os.path.getsize(out) > 400:
                skipped += 1
                continue
            url = "https://api.openstreetmap.org/api/0.6/map?bbox=%f,%f,%f,%f" % (x0, y0, x1, y1)
            try:
                b = get(url)
            except Exception as e:  # noqa: BLE001
                print("FAIL", out, e, flush=True)
                continue
            open(out, "wb").write(b)
            done += 1
            print("tile", out, len(b) // 1024, "KB", flush=True)
            time.sleep(SLEEP)
    print("downloaded", done, "cached", skipped, flush=True)


if __name__ == "__main__":
    main()
