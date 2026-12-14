"""Google Maps enrichment for District 15 POIs through SerpApi.

Reads the cleaned POIs, searches Google Maps by category around clusters of
records that lack phone or opening hours, matches results by distance and
name, and writes out/clean/tehran15_places_enrichment.csv.

The clean POI file is not changed. The analysis script (17_analysis15.py)
fills empty phone and hours fields from this file at run time.

Key: environment variable SERPAPI_API_KEY. Never write it to a file.
Cost: one search credit per cluster, capped by BUDGET.
"""
import csv
import json
import math
import os
import re
import sys
import time
import urllib.parse
import urllib.request

OUT = "out/clean"
CACHE = "data/places_cache.jsonl"  # local cache, not in the repo or the bundle
RESULTS = f"{OUT}/tehran15_places_enrichment.csv"
BUDGET = int(os.environ.get("PLACES_BUDGET", "200"))
KEY = os.environ.get("SERPAPI_API_KEY", "")

CLUSTER_M = 1600          # one search covers this radius
MATCH_M = 120             # accepted match distance
GENERIC_M = 40            # a bare category name ("داروخانه") must be this close
DAY_FA = {"شنبه": "sa", "یکشنبه": "su", "یک‌شنبه": "su", "دوشنبه": "mo",
          "سه‌شنبه": "tu", "سه شنبه": "tu", "چهارشنبه": "we", "پنجشنبه": "th",
          "پنج‌شنبه": "th", "جمعه": "fr"}

# group -> category -> Google query
QUERIES = {
    "سلامت و درمان": {
        "داروخانه": "داروخانه", "درمانگاه": "درمانگاه", "آزمایشگاه": "آزمایشگاه",
        "بیمارستان": "بیمارستان", "پزشک": "مطب پزشک", "دندانپزشک": "دندانپزشکی",
        "فیزیوتراپی": "فیزیوتراپی", "مراقبت کودک": "مرکز مراقبت کودک",
    },
    "خوراک و نوشیدنی": {
        "رستوران": "رستوران", "فست‌فود": "فست فود", "کافه": "کافه",
        "بستنی‌فروشی": "بستنی فروشی", "نانوایی": "نانوایی",
    },
    "آموزش": {
        "مدرسه": "مدرسه", "کتابخانه": "کتابخانه", "دانشگاه": "دانشگاه",
        "کالج": "کالج", "آموزشگاه زبان": "آموزشگاه زبان",
        "آموزشگاه رانندگی": "آموزشگاه رانندگی",
    },
    "خدمات شهری و مالی": {
        "بانک": "بانک", "اداره پست": "اداره پست", "کافی‌نت": "کافی نت",
    },
}
PRIORITY = ["سلامت و درمان", "خوراک و نوشیدنی", "آموزش", "خدمات شهری و مالی"]


def norm(s):
    s = (s or "").replace("ي", "ی").replace("ك", "ک").replace("\u200c", "")
    return "".join(ch for ch in s if ch.isalnum())


def dist_m(a, b, c, d):
    return math.hypot((a - c) * 110540, (b - d) * 111320 * math.cos(math.radians(35.63)))


GENERIC_WORDS = {"داروخانه", "درمانگاه", "آزمایشگاه", "بیمارستان", "دکتر", "مطب",
                  "شبانه", "روزی", "شبانه‌روزی", "مرکز", "کلینیک", "پزشکی", "پاتوبیولوژی",
                  "رستوران", "کافه", "فست", "فود", "مدرسه", "بانک", "کتابخانه",
                  "دبیرستان", "دبستان", "هنرستان", "پسرانه", "دخترانه", "ابتدایی",
                  "متوسطه", "غیرانتفاعی", "دولتی"}


def core_name(s):
    return norm(" ".join(w for w in (s or "").split() if norm(w) not in
                        {norm(g) for g in GENERIC_WORDS}))


def similarity(a, b):
    a, b = core_name(a), core_name(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if a in b or b in a:
        return 0.85
    # share of the shorter name covered by the longer one, by character bigrams
    def grams(x):
        return {x[i:i + 2] for i in range(len(x) - 1)} or {x}
    ga, gb = grams(a), grams(b)
    return len(ga & gb) / min(len(ga), len(gb))


def key_of(s):
    return tuple(round(v, 5) for v in s)


def load_cache():
    if not os.path.exists(CACHE):
        return {}
    out = {}
    for line in open(CACHE, encoding="utf-8"):
        try:
            r = json.loads(line)
        except json.JSONDecodeError:
            continue
        out[(r["group"], r["category"], r.get("start", 0))] = r["results"]
    return out


DISTRICT_LL = "@35.635,51.47,14z"  # District 15 centre, city-wide results


def search(group, category, q, start, cache):
    ck = (group, category, start)
    if ck in cache:
        return cache[ck]
    params = {"engine": "google_maps", "type": "search", "q": q,
              "ll": DISTRICT_LL, "hl": "fa", "gl": "ir", "start": start,
              "api_key": KEY}
    url = "https://serpapi.com/search?" + urllib.parse.urlencode(params)
    for attempt in range(3):
        try:
            with urllib.request.urlopen(url, timeout=60) as f:
                d = json.load(f)
            break
        except Exception as e:  # network or 5xx: wait and retry
            if attempt == 2:
                raise
            time.sleep(3 + 3 * attempt)
    res = d.get("local_results") or []
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    with open(CACHE, "a", encoding="utf-8") as f:
        f.write(json.dumps({"group": group, "category": category, "start": start,
                            "query": q, "results": res}, ensure_ascii=False) + "\n")
    return res


FA_DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹", "0123456789")


def to_min(t):
    m = re.match(r"(\d{1,2})(?::(\d{2}))?", t)
    if not m:
        return None
    return int(m.group(1)) * 60 + int(m.group(2) or 0)


NIGHT_CATS = {"داروخانه", "درمانگاه", "بیمارستان", "مرکز درمانی"}


def hours_to_osm(hours, category=""):
    """Google Maps Persian hours (dict or list of dicts) -> OSM opening_hours."""
    if not hours:
        return ""
    if isinstance(hours, dict):
        hours = [hours]
    parts = []
    for item in hours:
        if not isinstance(item, dict):
            continue
        for day_fa, val in item.items():
            day = DAY_FA.get(day_fa.strip()) or DAY_FA.get(norm(day_fa))
            if not day:
                continue
            v = str(val).translate(FA_DIGITS).strip()
            if "بسته" in v or "تعطیل" in v:
                parts.append(f"{day} off")
                continue
            if ("۲۴ ساعته" in str(val) or "۲۴ ساعت" in str(val) or "24 ساعت" in v
                    or ("شبانه" in v and category in NIGHT_CATS)):
                parts.append(f"{day} 00:00-24:00")
                continue
            out, bad = [], False
            for rng in re.split(r"[،,و]", v):
                rng = rng.strip()
                mm = re.match(r"(\d{1,2})(?::(\d{2}))?\s*(?:تا|-|–)\s*(\d{1,2})(?::(\d{2}))?", rng)
                if not mm:
                    continue
                sh, sm, eh, em = mm.groups()
                s = int(sh) * 60 + int(sm or 0)
                e = int(eh) * 60 + int(em or 0)
                if e <= s:
                    bad = True
                    break
                out.append(f"{s // 60:02d}:{s % 60:02d}-{e // 60:02d}:{e % 60:02d}")
            if bad:
                continue  # an odd range: do not guess
            if out:
                parts.append(f"{day} " + ",".join(out))
    return "; ".join(parts)


def main():
    if not KEY:
        sys.exit("SERPAPI_API_KEY is not set. Save it in Settings -> Project secrets.")
    pois = list(csv.DictReader(open(f"{OUT}/tehran15_pois.csv", encoding="utf-8-sig")))
    cache = load_cache()
    spent = 0
    rows, used_credits = [], 0
    for group in PRIORITY:
        cat_map = QUERIES[group]
        todo = [r for r in pois
                if r["group"] == group and r["category"] in cat_map
                and (not r["phone"].strip() or not r["opening_hours"].strip())]
        for cat, q in cat_map.items():
            pts = [r for r in todo if r["category"] == cat]
            if not pts:
                continue
            hits = []
            for start in (0, 20):
                if spent >= BUDGET:
                    print(f"budget reached: {BUDGET} searches")
                    break
                ck = (group, cat, start)
                if ck not in cache:
                    cache[ck] = search(group, cat, q, start, cache)
                    spent += 1
                res = cache[ck]
                hits += res
                if len(res) < 20:
                    break
            for p in pts:
                if not core_name(p["name"]):
                    continue  # a bare category name: no safe match
                pl, pn = float(p["lat"]), float(p["lon"])
                best = None
                for h in hits:
                    gc = h.get("gps_coordinates") or {}
                    if "latitude" not in gc:
                        continue
                    dm = dist_m(pl, pn, gc["latitude"], gc["longitude"])
                    if dm > MATCH_M:
                        continue
                    sim = similarity(p["name"], h.get("title", ""))
                    if sim < 0.75:
                        continue
                    score = (sim, -dm)
                    if best is None or score > best[0]:
                        best = (score, h, dm, sim)
                if not best:
                    continue
                _, h, dm, sim = best
                osm_hours = hours_to_osm(h.get("operating_hours") or h.get("hours"), cat)
                rows.append({
                    "osm_id": p["osm_id"], "name_osm": p["name"],
                    "neighborhood": p["neighborhood"], "group": group,
                    "category": cat, "matched_title": h.get("title", ""),
                    "match_m": round(dm), "name_similarity": round(sim, 2),
                    "phone_google": h.get("phone") or "",
                    "website_google": h.get("website") or "",
                    "hours_google": osm_hours,
                    "open_state": h.get("open_state") or "",
                    "rating": h.get("rating") or "", "reviews": h.get("reviews") or "",
                    "address_google": h.get("address") or "",
                    "place_id": h.get("place_id") or "",
                    "source": "Google Maps via SerpApi"})
    # dedupe by osm_id, keep closest match
    best_by_id = {}
    for r in rows:
        old = best_by_id.get(r["osm_id"])
        if old is None or r["match_m"] < old["match_m"]:
            best_by_id[r["osm_id"]] = r
    rows = sorted(best_by_id.values(), key=lambda r: (r["group"], r["category"], r["name_osm"]))
    cols = ["osm_id", "name_osm", "neighborhood", "group", "category", "matched_title",
            "match_m", "name_similarity", "phone_google", "website_google", "hours_google",
            "open_state", "rating", "reviews", "address_google", "place_id", "source"]
    with open(RESULTS, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        w.writerows(rows)
    with_phone = sum(1 for r in rows if r["phone_google"])
    with_hours = sum(1 for r in rows if r["hours_google"])
    print(f"searches used: {spent} (budget {BUDGET})")
    print(f"matched POIs: {len(rows)} | with phone: {with_phone} | with hours: {with_hours}")
    print(f"written: {RESULTS}")


if __name__ == "__main__":
    main()
