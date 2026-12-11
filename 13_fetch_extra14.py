"""Fetch full relation data for District 14 (boundaries + transit routes) from the OSM API.

The tile download in 10_fetch14.py is clipped per tile, so boundary and route
relations are incomplete. This script lists every needed relation id from the
tiles, then downloads relation/{id}/full once and caches it in data14/relations/.
"""
import os
import time
import urllib.request
import xml.etree.ElementTree as ET

UA = "tehran-mapdata-research/1.0 (open data extraction; contact: local)"
BASE = os.path.dirname(os.path.abspath(__file__))
D14 = os.path.join(BASE, "data14")
TILES = os.path.join(D14, "tiles")
REL_DIR = os.path.join(D14, "relations")
os.makedirs(REL_DIR, exist_ok=True)

ADMIN_LEVELS = {"10", "11"}          # ناحیه و محله
ROUTE_TYPES = {"route", "route_master"}
ROUTE_VALUES = {"bus", "subway", "tram", "trolleybus", "train", "light_rail", "ferry"}


def get(url, timeout=180, tries=4):
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read()
        except Exception as e:  # noqa: BLE001
            last = e
            if getattr(e, "code", None) in (400, 404):
                raise
            time.sleep(3 * (i + 1))
    raise last


def scan():
    wanted = {}
    for fn in sorted(os.listdir(TILES)):
        if not fn.endswith(".osm"):
            continue
        for _ev, el in ET.iterparse(os.path.join(TILES, fn), events=("end",)):
            if el.tag != "relation":
                continue
            t = {c.get("k"): c.get("v") for c in el.findall("tag")}
            rid = el.get("id")
            why = None
            if t.get("boundary") == "administrative" and t.get("admin_level") in ADMIN_LEVELS:
                why = "admin"
            elif t.get("type") in ROUTE_TYPES and t.get("route") in ROUTE_VALUES:
                why = "route"
            elif t.get("type") == "public_transport":
                why = "stop_area"
            if why:
                wanted.setdefault(rid, why)
            el.clear()
    return wanted


def main():
    wanted = scan()
    print("relations to fetch:", len(wanted), flush=True)
    done = cache = fail = 0
    for i, (rid, why) in enumerate(sorted(wanted.items()), 1):
        out = os.path.join(REL_DIR, why + "_" + rid + ".osm")
        if os.path.exists(out) and os.path.getsize(out) > 200:
            cache += 1
            continue
        try:
            b = get("https://api.openstreetmap.org/api/0.6/relation/%s/full" % rid)
        except Exception as e:  # noqa: BLE001
            fail += 1
            print("FAIL", rid, e, flush=True)
            continue
        open(out, "wb").write(b)
        done += 1
        if done % 20 == 0:
            print("fetched", done, "/", len(wanted), flush=True)
        time.sleep(0.7)
    print("fetched", done, "cached", cache, "failed", fail, flush=True)


if __name__ == "__main__":
    main()
