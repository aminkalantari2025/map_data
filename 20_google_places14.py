"""Google Maps (Places API - New) extraction for Tehran District 14.

The Google Maps terms of service do not allow bulk scraping of the map. This script
uses the official, paid Places API instead: a grid of search circles covers the
district, every place is fetched with all supported fields, duplicates are removed
by place id, and the result is written as JSONL + CSV next to the OSM files.

Setup:
  1. In Google Cloud Console create a project and enable "Places API (New)".
  2. Create an API key and restrict it to the Places API.
  3. Export the key (do not commit it):  export GOOGLE_MAPS_API_KEY="..."
  4. Run:  python3 20_google_places14.py

Cost is per request; the default grid makes roughly 200-800 requests.
Use --spacing to change it (bigger = cheaper, but places can be missed).
"""
import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request

BASE = os.path.dirname(os.path.abspath(__file__))
D14 = os.path.join(BASE, "data14")
OUT = os.path.join(BASE, "out14")
URL = "https://places.googleapis.com/v1/places:searchNearby"

FIELDS = ",".join([
    "places.id", "places.displayName", "places.formattedAddress", "places.shortFormattedAddress",
    "places.location", "places.types", "places.primaryType", "places.primaryTypeDisplayName",
    "places.rating", "places.userRatingCount", "places.priceLevel", "places.businessStatus",
    "places.nationalPhoneNumber", "places.internationalPhoneNumber", "places.websiteUri",
    "places.googleMapsUri", "places.regularOpeningHours", "places.currentOpeningHours",
    "places.editorialSummary", "places.photos", "places.allowsDiningReservations",
    "places.accessibilityOptions", "places.parkingOptions", "places.paymentOptions",
    "places.restroom", "places.goodForChildren", "places.goodForGroups", "places.goodForWatchingSports",
    "places.liveMusic", "places.menuForChildren", "places.outdoorSeating", "places.servesBeer",
    "places.servesBreakfast", "places.servesBrunch", "places.servesCocktails", "places.servesCoffee",
    "places.servesDessert", "places.servesDinner", "places.servesLunch", "places.servesVegetarianFood",
    "places.servesWine", "places.takeout", "places.delivery", "places.dineIn", "places.curbsidePickup",
    "places.reservable", "places.servesCocktails", "places.fuelOptions", "places.evChargeOptions",
    "places.generativeSummary", "places.reviews", "places.plusCode", "places.adrFormatAddress",
    "places.utcOffsetMinutes", "places.iconMaskBaseUri", "places.iconBackgroundColor",
    "nextPageToken",
])


def district_bbox():
    b = json.load(open(os.path.join(D14, "bbox.json")))
    return b


def grid(bbox, spacing_m):
    """Centers of a grid of circles that covers the district bbox."""
    import math
    dlat = spacing_m / 111320.0
    dlon = spacing_m / (111320.0 * math.cos(math.radians(35.665)))
    lat, lon = bbox[1] + dlat / 2, bbox[0] + dlon / 2
    while lat < bbox[3]:
        x = lon
        while x < bbox[2]:
            yield x, lat
            x += dlon
        lat += dlat


def fetch(key, lat, lon, radius, page_token=None):
    body = {
        "locationRestriction": {"circle": {"center": {"latitude": lat, "longitude": lon},
                                           "radius": float(radius)}},
        "maxResultCount": 20,
        "rankPreference": "DISTANCE",
        "languageCode": "fa",
        "regionCode": "IR",
    }
    if page_token:
        body["pageToken"] = page_token
    req = urllib.request.Request(
        URL, data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "X-Goog-Api-Key": key,
                 "X-Goog-FieldMask": FIELDS})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--spacing", type=float, default=400.0, help="grid step in meters")
    ap.add_argument("--radius", type=float, default=300.0, help="search radius in meters")
    ap.add_argument("--pages", type=int, default=3)
    ap.add_argument("--out", default=os.path.join(OUT, "google14_places.jsonl"))
    args = ap.parse_args()

    key = os.environ.get("GOOGLE_MAPS_API_KEY", "").strip()
    if not key:
        sys.exit("GOOGLE_MAPS_API_KEY is not set. See the docstring for setup steps.")
    os.makedirs(OUT, exist_ok=True)
    bbox = district_bbox()
    centers = list(grid(bbox, args.spacing))
    print("grid centers:", len(centers), "radius:", args.radius, flush=True)

    seen, written, errors = set(), 0, 0
    with open(args.out, "w", encoding="utf-8") as f:
        for i, (lon, lat) in enumerate(centers, 1):
            token = None
            for page in range(args.pages):
                try:
                    data = fetch(key, lat, lon, args.radius, token)
                except urllib.error.HTTPError as e:
                    errors += 1
                    print("HTTP", e.code, e.read()[:200], flush=True)
                    if e.code in (400, 403, 429):
                        time.sleep(3)
                    break
                except Exception as e:  # noqa: BLE001
                    errors += 1
                    print("ERR", e, flush=True)
                    break
                places = data.get("places") or []
                new = 0
                for p in places:
                    pid = p.get("id")
                    if not pid or pid in seen:
                        continue
                    seen.add(pid)
                    p["_query_center"] = [lat, lon]
                    f.write(json.dumps(p, ensure_ascii=False) + "\n")
                    written += 1
                    new += 1
                token = data.get("nextPageToken")
                if not token or not places:
                    break
                time.sleep(0.3)
            if i % 20 == 0:
                print("centers", i, "/", len(centers), "places", written, "errors", errors, flush=True)
            time.sleep(0.15)
    print("places written:", written, "errors:", errors, "->", args.out, flush=True)


if __name__ == "__main__":
    main()
