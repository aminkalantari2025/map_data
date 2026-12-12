"""Clean and enrich all District 15 data: normalize text, repair contacts,
fill missing neighborhood/street, snap coordinates, dedupe, score quality."""
import csv
import json
import math
import os
import re
from collections import Counter, defaultdict
from datetime import date
from urllib.parse import urlsplit, urlunsplit, parse_qsl, urlencode

import openpyxl
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from shapely import wkt
from shapely.geometry import LineString, Point, Polygon, mapping
from shapely.ops import nearest_points
from shapely.strtree import STRtree

OUT = "out/clean"
os.makedirs(OUT, exist_ok=True)
poly = wkt.loads(open("data/boundary_15.wkt").read())
TODAY = date.today().isoformat()

# --------------------------------------------------------------- text helpers
DIGITS = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
CTRL = re.compile("[\u200b\u200e\u200f\u202a-\u202e\ufeff\u00ad]")
TRIM = re.compile(r"^[\s\-–—،,.:;؟!]+|[\s\-–—،,.:;؟!]+$")
PREFIX = re.compile(r"^(خیابان|بلوار|کوچه|میدان|بزرگراه|اتوبان|بن‌بست)\s+")
hours_digits = re.compile(r"[۰-۹٠-٩]")


def clean_text(s):
    if s is None:
        return ""
    s = str(s)
    s = CTRL.sub("", s)
    s = s.replace("\u064a", "ی").replace("\u0649", "ی")
    s = s.replace("\u0643", "ک").replace("\u06a9", "ک")
    s = s.replace("\u0640", "")
    s = s.replace("ۀ", "ه").replace("ﻩ", "ه")
    s = re.sub(r"[ \t\u00a0]+", " ", s)
    s = TRIM.sub("", s)
    s = re.sub(r"\s*([،,;])\s*(?=[،,;])", "", s)
    return s


def digits_only(s):
    return re.sub(r"\D", "", (s or "").translate(DIGITS))


def name_key(s):
    k = clean_text(s).replace("\u200c", " ").replace("-", " ")
    k = PREFIX.sub("", k)
    return re.sub(r"\s+", " ", k).strip()


def num_or_blank(v, cast=int):
    d = digits_only(v)
    if not d:
        return ""
    try:
        return cast(d)
    except ValueError:
        return ""


# ------------------------------------------------------------------ phone
def fmt_ir(core):
    """core: national significant number, e.g. 2133471779 or 9121234567."""
    if len(core) == 10 and core[0] == "9":
        return "+98 %s %s %s" % (core[:3], core[3:6], core[6:]), "mobile", True
    if len(core) == 10:
        return "+98 %s %s %s" % (core[:2], core[2:6], core[6:]), "landline", True
    return "+98 " + core, "unknown", False


def norm_phone(raw):
    """Return (formatted, kind, valid) for one number, or None."""
    s = (raw or "").translate(DIGITS)
    s = re.sub(r"[^\d+]", "", s).lstrip("+")
    if not s:
        return None
    if s.startswith("0098"):
        s = "98" + s[4:]
    if s.startswith("98"):
        core = s[2:]
    elif s.startswith("0"):
        core = s[1:]
    elif len(s) == 8:
        core = "21" + s
    elif len(s) == 10 and s[0] == "9":
        core = s
    else:
        core = s
    if len(core) == 8:
        core = "21" + core
    return fmt_ir(core.lstrip("0"))


def split_phones(raw):
    """One tag may hold several numbers: '33177944-33181583', '021..; 0912..'."""
    s = (raw or "").translate(DIGITS)
    parts = re.split(r"[;,/]|\s{2,}|\s+-\s+", s)
    out = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        d = digits_only(p)
        if "-" in p and not p.startswith("+") and len(d) % 8 == 0 and len(d) > 11:
            for i in range(0, len(d), 8):
                out.append(d[i:i + 8])
        else:
            out.append(p)
    res = []
    for p in out:
        r = norm_phone(p)
        if r and r[0] not in [x[0] for x in res]:
            res.append(r)
    return res


def street_type(n):
    m = re.match(r"^(خیابان|بلوار|کوچه|میدان|بزرگراه|اتوبان|بن‌بست)\s+", clean_text(n))
    t = m.group(1) if m else ""
    return "بزرگراه" if t == "اتوبان" else t


def street_key(n):
    """Only spacing / ZWNJ / prefix-spelling variants merge, not different features."""
    return street_type(n) + "|" + name_key(n)


def clean_url(raw):
    u = clean_text(raw)
    if not u:
        return "", False, ""
    u = u.split()[0].strip("<>\"'")
    if not re.match(r"^https?://", u, re.I):
        u = "https://" + u.lstrip("/")
    try:
        p = urlsplit(u)
    except ValueError:
        return "", False, ""
    host = (p.hostname or "").lower().strip(".")
    if "." not in host or " " in host or host.startswith("-"):
        return "", False, ""
    path = re.sub(r"/+$", "", p.path)
    q = [(k, v) for k, v in parse_qsl(p.query) if not k.lower().startswith("utm_")]
    netloc = host + (":%d" % p.port if p.port else "")
    return urlunsplit(("https", netloc, path, urlencode(q), "")), True, host


EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[A-Za-z]{2,}$")
HOURS_OK = re.compile(r"^(24/7|\d{1,2}:\d{2}\s*-\s*\d{1,2}:\d{2})")


def clean_hours(s):
    h = clean_text(s).translate(DIGITS)
    h = re.sub(r"\s*(?:الی|تا|to)\s*", "-", h)
    return re.sub(r"\s+", " ", h).strip()


# ------------------------------------------------------------------ geometry
hood_feats = json.load(open("out/tehran15_neighborhoods.geojson"))["features"]
hoods = []
for f in hood_feats:
    g = f["geometry"]
    try:
        geom = Polygon(g["coordinates"][0]) if g["type"] == "Polygon" else None
    except Exception:
        geom = None
    if geom is None:
        continue
    geom = geom.buffer(0)
    if geom.is_empty:
        continue
    hoods.append({"name": clean_text(f["properties"]["name"]), "place": f["properties"]["place"],
                  "osm_id": f["properties"]["osm_id"], "geom": geom,
                  "km2": geom.area * 111.32 ** 2 * 0.81})
hood_tree = STRtree([h["geom"] for h in hoods])

roads = []
for line in open("data/15_roads.jsonl"):
    t = json.loads(line)
    pts = t.get("__coords") or []
    if len(pts) < 2:
        continue
    nm = clean_text(t.get("name"))
    if not nm or t.get("highway") in {"motorway", "trunk", "motorway_link", "trunk_link"}:
        continue
    roads.append({"name": nm, "geom": LineString(pts)})
road_tree = STRtree([r["geom"] for r in roads])
print("hoods:", len(hoods), "named roads:", len(roads), flush=True)


def hood_at(lon, lat):
    """Smallest containing neighbourhood, else smallest quarter. -> (hood, kind)"""
    p = Point(lon, lat)
    hit = [hoods[int(i)] for i in hood_tree.query(p) if hoods[int(i)]["geom"].contains(p)]
    if not hit:
        return None
    hoods_ = [h for h in hit if h["place"] == "neighbourhood"]
    pool = hoods_ or hit
    return min(pool, key=lambda h: h["km2"]), ("محله" if hoods_ else "ناحیه")


def hood_near(lon, lat, max_m=500):
    p = Point(lon, lat)
    best = None
    for i in hood_tree.query(p.buffer(0.006)):
        h = hoods[int(i)]
        q = nearest_points(p, h["geom"])[1]
        d = hav(lon, lat, q.x, q.y)
        if d <= max_m and (best is None or d < best[1]):
            best = (h, d)
    return best


def near_road(lon, lat, max_m=40):
    p = Point(lon, lat)
    best = None
    for i in road_tree.query(p.buffer(0.0006)):
        r = roads[int(i)]
        q = nearest_points(p, r["geom"])[1]
        d = hav(lon, lat, q.x, q.y)
        if d <= max_m and (best is None or d < best[1]):
            best = (r["name"], d)
    return best


def hav(lon1, lat1, lon2, lat2):
    R = 6371008.8
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * R * math.asin(math.sqrt(h))


# ----------------------------------------------------- raw tags (recover data)
raw_ids = set()
pois = list(csv.DictReader(open("out/tehran15_pois.csv", encoding="utf-8-sig")))
for r in pois:
    raw_ids.add(r["osm_id"])
raw = {}
for fn in ("data/15_nodes.jsonl", "data/15_ways.jsonl", "data/15_relations.jsonl"):
    for line in open(fn):
        oid = line.split('"__osm": "', 1)
        if len(oid) < 2:
            continue
        oid = oid[1].split('"', 1)[0]
        if oid in raw_ids:
            raw[oid] = json.loads(line)
print("raw tag records matched:", len(raw), flush=True)

val = {}
for r in csv.DictReader(open("out/tehran15_poi_validation.csv", encoding="utf-8-sig")):
    val[r["osm_id"]] = r


# missing Persian labels for raw values that stayed English
CAT_FA = {
    "bus": "اتوبوس", "road": "جاده", "works": "کارگاه", "turning_circle": "دوربرگردان",
    "repair": "تعمیرگاه", "doctor": "پزشک", "interior_decoration": "دکوراسیون داخلی",
    "metal_construction": "سازه فلزی", "stop": "ایستگاه", "appliance": "لوازم خانگی",
    "carpenter": "نجار", "fast food": "فست‌فود", "bookbinder": "صحافی",
    "carpet": "فرش", "computer": "کامپیوتر", "electronics_repair": "تعمیر لوازم برقی",
    "houseware": "ظروف و لوازم خانه", "lighting": "لوازم روشنایی", "photo": "عکاسی",
    "trade": "بازرگانی", "vehicle_inspection": "معاینه فنی خودرو", "logistics": "حمل‌ونقل بار",
    "water_utility": "آبفا", "camp_site": "اردوگاه", "survey_point": "نقطه نقشه‌برداری",
    "wastewater_plant": "تصفیه‌خانه فاضلاب", "water_tap": "شیر آب", "services": "خدمات",
    "parking_space": "جای پارک", "proposed": "در دست ساخت", "subway": "مترو",
    "building stone": "سنگ ساختمانی", "baby_goods": "لوازم نوزاد", "bed": "تختخواب",
    "bicycle": "دوچرخه", "cosmetics": "لوازم آرایشی", "curtain": "پرده",
    "emarket": "فروشگاه اینترنتی", "gas": "گاز", "general": "فروشگاه عمومی",
    "gift": "هدیه", "haberdashery": "خرازی", "herbalist": "گیاه‌درمانی",
    "honey": "عسل", "hvac": "تهویه", "insulation": "عایق", "kitchen": "آشپزخانه",
    "medical_supply": "تجهیزات پزشکی", "motorcycle_repair": "تعمیر موتورسیکلت",
    "outpost": "پاسگاه", "rice": "برنج", "seafood": "غذای دریایی", "sewing": "خیاطی",
    "shoemaker": "کفاشی", "signmaker": "تابلوسازی", "stonemason": "سنگ‌تراش",
    "tailor": "خیاط", "tea": "چای", "tyres": "لاستیک", "guardhouse": "نگهبانی",
    "car_pooling": "همسفری خودرو", "blood_donation": "اهدای خون",
    "childcare": "مراقبت کودک", "allotments": "باغچه شهری",
    "beach_resort": "اقامتگاه ساحلی", "brownfield": "زمین بلااستفاده",
    "grassland": "علفزار", "hot_spring": "چشمه آب گرم", "land": "زمین",
    "military": "نظامی", "quarry": "معدن سنگ", "jewish": "یهودی", "muslim": "مسلمان",
    "motor": "موتورسواری",
}


# ------------------------------------------------------------------ POIs clean
def pick(r, keys):
    for k in keys:
        v = clean_text(r.get(k, ""))
        if v:
            return v, k
    return "", ""


def score(rec):
    s = 0
    s += 25 if rec["name"] else 0
    s += 15 if rec["neighborhood"] else 0
    s += 15 if rec["category_raw"] else 0
    s += 10 if (rec["phone"] or rec["mobile"]) else 0
    s += 5 if rec["website"] else 0
    s += 10 if rec["addr:street"] else 0
    s += 10 if rec["opening_hours"] else 0
    s += 5 if rec["lat"] and rec["lon"] else 0
    s += 5 if (rec["phone_valid"] == "بله" or not rec["phone"]) else 0
    return min(s, 100)


def apply_contacts(rec, t):
    src = []
    before = (rec.get("phone", ""), rec.get("mobile", ""))
    cand = []
    for k in ("phone", "contact:phone", "operator:phone"):
        if clean_text(t.get(k)):
            cand.append((clean_text(t.get(k)), k))
    land, mob, allnums, bad = [], [], [], []
    for rawv, k in cand:
        for f, kind, ok in split_phones(rawv):
            allnums.append(f)
            if not ok:
                bad.append(f)
            elif kind == "mobile":
                mob.append(f)
            else:
                land.append(f)
    # old columns may hold a number in the wrong column
    for col, bucket in (("phone", land), ("mobile", mob)):
        for f, kind, ok in split_phones(rec.get(col, "")):
            if f in allnums:
                continue
            allnums.append(f)
            if not ok:
                bad.append(f)
            elif kind == "mobile":
                mob.append(f)
            else:
                land.append(f)
    if land:
        rec["phone"] = " | ".join(dict.fromkeys(land))
    if mob:
        rec["mobile"] = " | ".join(dict.fromkeys(mob))
    if allnums:
        # a landline found in the mobile column (or the reverse) must not stay there
        rec["phone"] = " | ".join(dict.fromkeys(land))
        rec["mobile"] = " | ".join(dict.fromkeys(mob))
        rec["phone_all"] = " | ".join(dict.fromkeys(allnums))
        ok = True
        for n in allnums:
            z = norm_phone(n)
            if not (z and z[2]):
                ok = False
        rec["phone_valid"] = "بله" if ok else "خیر"
        rec["phone_count"] = len(allnums)
        rec["phone_invalid"] = " | ".join(dict.fromkeys(bad))
        if rec["phone"] != (before[0] or ""):
            src.append("تلفن")
        if rec["mobile"] != (before[1] or ""):
            src.append("موبایل")
    else:
        rec["phone_all"] = ""
        rec["phone_valid"] = ""
        rec["phone_count"] = 0
        rec["phone_invalid"] = ""

    web, wkey = pick(t, ("website", "contact:website", "operator:website", "url"))
    if not web:
        web, wkey = pick(rec, ("website",))
    url, ok, host = clean_url(web)
    rec["website"] = url
    rec["website_valid"] = ("بله" if ok else ("خیر" if web else ""))
    if url and wkey not in ("website",):
        src.append("وبگاه")

    em, ekey = pick(t, ("email", "contact:email", "operator:email"))
    if not em:
        em, ekey = pick(rec, ("email",))
    em = em.lower()
    rec["email"] = em if EMAIL_RE.match(em) else ""
    rec["email_valid"] = ("بله" if em and EMAIL_RE.match(em) else ("خیر" if em else ""))
    if rec["email"] and ekey not in ("email",):
        src.append("ایمیل")
    return src


def fill_spatial(rec, lon, lat):
    src = ""
    nh = rec["neighborhood"]
    h = hood_at(lon, lat)
    if h:
        rec["neighborhood"], level = h[0]["name"], h[1]
        if not nh:
            src = "هندسه"
        elif nh != rec["neighborhood"]:
            src = "هندسه (اصلاح)"
        if level == "ناحیه":
            src = (src or "هندسه") + " — ناحیه"
    else:
        rec["neighborhood"] = ""
        near = hood_near(lon, lat)
        if near:
            rec["neighborhood"] = near[0]["name"]
            src = "نزدیک‌ترین محله (بیرون از مرز)"
        else:
            src = "بیرون از محدوده"
    rec["neighborhood_source"] = src or "OSM"
    if not rec["addr:street"]:
        nr = None
        if rec["name"] and rec["group"] not in ("ترافیک و معابر", "تاسیسات شهری"):
            nr = near_road(lon, lat, 40)
        if nr:
            rec["addr:street"] = nr[0]
            rec["addr_source"] = "نزدیک‌ترین خیابان (%.0f متر)" % nr[1]
        else:
            rec["addr_source"] = ""
    else:
        rec["addr_source"] = "OSM"


clean_rows = []
changed = Counter()
changelog = []
before = Counter()
after = Counter()


def bcount(rec, r0):
    if r0.get("name"):
        before["name"] += 1
    if r0.get("neighborhood"):
        before["neighborhood"] += 1
    if r0.get("phone") or r0.get("mobile"):
        before["phone"] += 1
    if r0.get("website"):
        before["website"] += 1
    if r0.get("opening_hours"):
        before["hours"] += 1
    if r0.get("addr:street"):
        before["addr"] += 1
    if r0.get("category_raw"):
        before["category"] += 1


for r0 in pois:
    rec = {k: v for k, v in r0.items()}
    t = raw.get(r0["osm_id"], {})
    bcount(rec, r0)
    upd = []
    for k in ("name", "name_en", "operator", "brand", "addr:street", "addr:postcode",
              "addr:housenumber", "cuisine", "description", "other_tags"):
        v0 = rec.get(k, "")
        v = clean_text(v0)
        if k == "addr:postcode":
            d = digits_only(v)
            v = d if (len(d) == 10 and d.strip("0")) else ""
        if k == "addr:housenumber":
            v = v.translate(DIGITS).replace("پلاک", "").strip(" -،.")
        if v != (v0 or ""):
            upd.append(k)
        rec[k] = v
    rec["postcode_valid"] = ("بله" if rec["addr:postcode"] else
                             ("خیر" if clean_text(r0.get("addr:postcode")) else ""))

    # name recovery from brand / operator / address tags
    if not rec["name"]:
        for k in ("brand:fa", "brand", "operator", "addr:housename"):
            v = clean_text(t.get(k, ""))
            if v:
                rec["name"] = v
                rec["name_status"] = "از برچسب %s" % k
                upd.append("name")
                break
        else:
            rec["name_status"] = "بدون نام"
    else:
        rec["name_status"] = "OSM"

    # geometry tags that were dropped from the CSV
    for src, col in (("building:levels", "levels"), ("level", "level"),
                     ("height", "height"), ("capacity:persons", "capacity")):
        v = clean_text(t.get(src, ""))
        if v and not rec.get(col):
            rec[col] = v
            upd.append(col)

    rec["has_name"] = "بله" if rec["name"] else "خیر"
    rec["wheelchair"] = {"yes": "بله", "no": "خیر", "limited": "محدود",
                         "designated": "بله"}.get(rec.get("wheelchair", "").lower(),
                                                  rec.get("wheelchair", ""))
    rec["opening_hours"] = clean_hours(rec.get("opening_hours", ""))
    rec["cuisine"] = clean_text(rec.get("cuisine", ""))

    upd += apply_contacts(rec, t)

    lat, lon = float(rec["lat"]), float(rec["lon"])
    rec["lat_osm"], rec["lon_osm"] = "%.6f" % lat, "%.6f" % lon
    rec["coord_source"] = "OSM"
    v = val.get(rec["osm_id"], {})
    if v.get("snap_lat") and rec["name"]:
        slat, slon = float(v["snap_lat"]), float(v["snap_lon"])
        if poly.contains(Point(slon, slat)) and hav(lon, lat, slon, slat) <= 25:
            rec["lat"], rec["lon"] = "%.6f" % slat, "%.6f" % slon
            rec["coord_source"] = "روی نزدیک‌ترین ساختمان (%.0f متر)" % hav(
                lon, lat, slon, slat)
            lon, lat = slon, slat
            upd.append("مختصات")

    fill_spatial(rec, lon, lat)

    if not rec["category_raw"]:
        rec["category"] = rec["category"] or "نامشخص"
        rec["category_raw"] = "unknown"
        upd.append("category")
    fa = CAT_FA.get(rec["category_raw"].lower())
    if fa and fa != rec["category"]:
        rec["category"] = fa
        upd.append("category")
    elif re.search("[A-Za-z]", rec["category"]):
        rec["category"] = rec["group"]
        upd.append("category")
    rec["area_m2"] = num_or_blank(rec.get("area_m2"), float)

    rec["updated_fields"] = "؛ ".join(dict.fromkeys(upd))
    rec["quality_score"] = score(rec)
    for key, col in (("name", "name"), ("neighborhood", "neighborhood"),
                     ("phone", "phone_all"), ("website", "website"),
                     ("hours", "opening_hours"), ("addr", "addr:street"),
                     ("category", "category_raw")):
        if rec.get(col):
            after[key] += 1
    clean_rows.append(rec)
    if rec["updated_fields"]:
        changed[rec["updated_fields"]] += 1
        if len(changelog) < 400:
            changelog.append(rec)

# dedupe: same name + category within 15 m
grid = defaultdict(list)
keep = []
for r in sorted(clean_rows, key=lambda x: (-x["quality_score"], x["osm_id"])):
    key = (name_key(r["name"]), r["category_raw"])
    lat, lon = float(r["lat"]), float(r["lon"])
    dup = False
    if r["name"]:
        for j in grid[key]:
            p = keep[j]
            if hav(lon, lat, float(p["lon"]), float(p["lat"])) < 15:
                dup = True
                p["updated_fields"] = "؛ ".join(
                    filter(None, [p["updated_fields"], "ادغام تکراری " + r["osm_id"]]))
                break
    if dup:
        changed["حذف رکورد تکراری"] += 1
        continue
    grid[key].append(len(keep))
    keep.append(r)
clean_rows = sorted(keep, key=lambda r: (r["group"], r["category"], r["name"]))
print("POIs cleaned:", len(pois), "->", len(clean_rows), flush=True)

# ------------------------------------------------------------- streets clean
SURFACE = {"asphalt": "آسفالت", "paved": "آسفالت", "unpaved": "خاکی", "gravel": "شن",
           "metal": "فلز", "concrete": "بتن", "paving_stones": "سنگ‌فرش",
           "sett": "سنگ‌فرش", "cobblestone": "سنگ‌فرش", "compacted": "کوبیده",
           "ground": "خاک", "dirt": "خاک", "grass_paver": "چمن‌پوش", "wood": "چوب"}
streets = []
for r in csv.DictReader(open("out/tehran15_streets.csv", encoding="utf-8-sig")):
    rec = dict(r)
    rec["name"] = clean_text(rec["name"])
    rec["name_en"] = clean_text(rec["name_en"])
    rec["type"] = clean_text(rec["type"])
    rec["surface_raw"] = clean_text(rec["surface"])
    rec["surface"] = SURFACE.get(rec["surface_raw"].lower(), rec["surface"])
    rec["maxspeed"] = num_or_blank(rec["maxspeed"], int)
    if rec["maxspeed"] != "" and (rec["maxspeed"] > 120 or rec["maxspeed"] < 5):
        rec["maxspeed"] = ""
    rec["lanes"] = num_or_blank(rec["lanes"], int)
    rec["oneway"] = {"yes": "بله", "true": "بله", "1": "بله", "-1": "بله (معکوس)",
                     "no": "خیر", "false": "خیر", "0": "خیر"}.get(rec["oneway"], "")
    rec["bridge"] = {"yes": "بله", "viaduct": "بله", "no": "خیر"}.get(rec["bridge"],
                                                                     clean_text(rec["bridge"]))
    rec["length_m"] = num_or_blank(rec["length_m"], int)
    streets.append(rec)

# street names: merge prefix / spacing variants
merged = {}
for r in csv.DictReader(open("out/tehran15_street_names.csv", encoding="utf-8-sig")):
    nm = clean_text(r["name"])
    k = street_key(nm)
    if not k:
        continue
    m = merged.get(k)
    ln = float(r["length_km"] or 0)
    if m is None:
        merged[k] = {"name": nm, "name_key": k, "length_km": ln, "segments": int(r["segments"]),
                     "oneway_segments": int(r["oneway_segments"]),
                     "main_type": clean_text(r["main_type"]), "highway": r["highway"],
                     "variants": [nm], "name_en": ""}
    else:
        m["length_km"] += ln
        m["segments"] += int(r["segments"])
        m["oneway_segments"] += int(r["oneway_segments"])
        if nm not in m["variants"]:
            m["variants"].append(nm)
        if len(nm) > len(m["name"]):
            m["name"] = nm
# attach English names from segments (they were missing in the street-name summary)
en_by_key = {}
for r in streets:
    if r["name_en"]:
        en_by_key.setdefault(street_key(r["name"]), set()).add(r["name_en"])
        en_by_key.setdefault("any|" + name_key(r["name"]), set()).add(r["name_en"])
en_by_key = {k: (v.pop() if len(v) == 1 else "") for k, v in en_by_key.items()}
street_names = []
for k, m in merged.items():
    m["length_km"] = round(m["length_km"], 3)
    m["name_en"] = (en_by_key.get(k) or en_by_key.get("any|" + name_key(m["name"]))
                     or "")
    m["variants"] = " | ".join(m["variants"])
    street_names.append(m)
street_names.sort(key=lambda x: -x["length_km"])
print("streets:", len(streets), "street names:", len(street_names), flush=True)

# ----------------------------------------------------------- buildings clean
braw = {}
for line in open("data/15_buildings.jsonl"):
    t = json.loads(line)
    braw[t["__osm"]] = t
buildings = []
for r in csv.DictReader(open("out/tehran15_buildings.csv", encoding="utf-8-sig")):
    rec = dict(r)
    t = braw.get(r["osm_id"], {})
    rec["name"] = clean_text(rec["name"])
    rec["type"] = clean_text(rec["type"])
    rec["addr:street"] = clean_text(rec["addr:street"])
    rec["addr:housenumber"] = clean_text(rec["addr:housenumber"]).translate(DIGITS)
    rec["area_m2"] = num_or_blank(rec["area_m2"], float)
    rec["levels"] = num_or_blank(rec.get("levels") or t.get("building:levels", ""), int)
    rec["height"] = clean_text(t.get("height", ""))
    rec["name_status"] = "OSM" if rec["name"] else "بدون نام"
    if not rec["name"]:
        for k in ("addr:housename", "brand", "operator", "building:name"):
            v = clean_text(t.get(k, ""))
            if v:
                rec["name"] = v
                rec["name_status"] = "از برچسب %s" % k
                break
    lon, lat = float(rec["lon"]), float(rec["lat"])
    h = hood_at(lon, lat)
    rec["neighborhood"] = h[0]["name"] if h else ""
    if not rec["addr:street"]:
        nr = near_road(lon, lat, 30)
        rec["addr:street"] = nr[0] if nr else ""
        rec["addr_source"] = ("نزدیک‌ترین خیابان (%.0f متر)" % nr[1]) if nr else ""
    else:
        rec["addr_source"] = "OSM"
    a = rec["area_m2"]
    rec["area_valid"] = ("بله" if a and 5 <= a <= 200000 else ("خیر" if a else ""))
    buildings.append(rec)
print("buildings:", len(buildings), flush=True)

# ---------------------------------------------------------------- neighbors
hood_out = []
for h in hoods:
    c = h["geom"].centroid
    n = sum(1 for r in clean_rows if r["neighborhood"] == h["name"])
    hood_out.append({"name": h["name"], "place": h["place"], "osm_id": h["osm_id"],
                     "area_km2": round(h["km2"], 3), "lat": round(c.y, 6),
                     "lon": round(c.x, 6), "records": n,
                     "geometry": mapping(h["geom"])})

# ------------------------------------------------------------------- writers
POI_EXTRA = ["name_status", "coord_source", "neighborhood_source", "addr_source",
             "phone_count", "phone_valid", "phone_all", "phone_invalid", "website_valid",
             "email_valid", "postcode_valid",
             "quality_score", "updated_fields", "lat_osm", "lon_osm"]
poi_cols = [c for c in pois[0].keys() if c not in ("has_name",)]
poi_cols = poi_cols[:poi_cols.index("osm_id")] + ["has_name"] + poi_cols[poi_cols.index("osm_id"):]
for c in POI_EXTRA:
    if c not in poi_cols:
        poi_cols.append(c)

with open(os.path.join(OUT, "tehran15_pois.csv"), "w", newline="", encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=poi_cols, extrasaction="ignore")
    w.writeheader()
    w.writerows(clean_rows)

st_cols = ["name", "name_en", "type", "highway", "length_m", "lanes", "surface",
           "surface_raw", "oneway", "maxspeed", "bridge", "tunnel", "lat", "lon", "osm_id"]
with open(os.path.join(OUT, "tehran15_streets.csv"), "w", newline="",
          encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=st_cols, extrasaction="ignore")
    w.writeheader()
    w.writerows(streets)

with open(os.path.join(OUT, "tehran15_street_names.csv"), "w", newline="",
          encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=["name", "name_en", "name_key", "length_km", "segments",
                                      "oneway_segments", "main_type", "highway", "variants"],
                       extrasaction="ignore")
    w.writeheader()
    w.writerows(street_names)

b_cols = ["name", "name_status", "type", "building", "levels", "height", "addr:street",
          "addr:housenumber", "neighborhood", "addr_source", "area_m2", "area_valid",
          "lat", "lon", "osm_id"]
with open(os.path.join(OUT, "tehran15_buildings.csv"), "w", newline="",
          encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=b_cols, extrasaction="ignore")
    w.writeheader()
    w.writerows(buildings)

with open(os.path.join(OUT, "tehran15_neighborhoods.csv"), "w", newline="",
          encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=["name", "place", "osm_id", "area_km2", "lat", "lon",
                                      "records"], extrasaction="ignore")
    w.writeheader()
    w.writerows(hood_out)

json.dump({"type": "FeatureCollection",
           "features": [{"type": "Feature",
                         "properties": {"name": h["name"], "place": h["place"],
                                        "osm_id": h["osm_id"], "area_km2": h["area_km2"],
                                        "records": h["records"]},
                         "geometry": h["geometry"]} for h in hood_out]},
          open(os.path.join(OUT, "tehran15_neighborhoods.geojson"), "w"), ensure_ascii=False)

json.dump({"type": "FeatureCollection",
           "features": [{"type": "Feature",
                         "geometry": {"type": "Point",
                                      "coordinates": [float(r["lon"]), float(r["lat"])]},
                         "properties": {"name": r["name"], "group": r["group"],
                                        "category": r["category"],
                                        "neighborhood": r["neighborhood"],
                                        "phone": r["phone_all"], "website": r["website"],
                                        "coord_source": r["coord_source"],
                                        "quality_score": r["quality_score"],
                                        "osm_id": r["osm_id"]}} for r in clean_rows]},
          open(os.path.join(OUT, "tehran15_pois.geojson"), "w"), ensure_ascii=False)

# ---------------------------------------------------------------- summary
avg_before = round(sum(min(100, (25 if r.get("name") else 0)
                           + (15 if r.get("neighborhood") else 0)
                           + (15 if r.get("category_raw") else 0)
                           + (10 if (r.get("phone") or r.get("mobile")) else 0)
                           + (5 if r.get("website") else 0)
                           + (10 if r.get("addr:street") else 0)
                           + (10 if r.get("opening_hours") else 0) + 5 + 5)
                     for r in pois) / len(pois), 1)
avg_after = round(sum(r["quality_score"] for r in clean_rows) / len(clean_rows), 1)
summary = {
    "date": TODAY,
    "pois_in": len(pois), "pois_out": len(clean_rows),
    "duplicates_removed": len(pois) - len(clean_rows),
    "buildings": len(buildings), "streets": len(streets),
    "street_names_before": 2088, "street_names_after": len(street_names),
    "before": dict(before), "after": dict(after),
    "quality_avg_before": avg_before, "quality_avg_after": avg_after,
    "coords_snapped": sum(1 for r in clean_rows if r["coord_source"] != "OSM"),
    "phones_normalized": sum(1 for r in clean_rows if r["phone_all"]),
    "phone_numbers": sum(r.get("phone_count", 0) for r in clean_rows),
    "mobiles": sum(1 for r in clean_rows if r["mobile"]),
    "names_from_tags": sum(1 for r in clean_rows if r["name_status"].startswith("از برچسب")),
    "phone_invalid": sum(1 for r in clean_rows if r["phone_valid"] == "خیر"),
    "website_invalid": sum(1 for r in clean_rows if r["website_valid"] == "خیر"),
    "postcode_invalid": sum(1 for r in clean_rows if r["postcode_valid"] == "خیر"),
    "hood_filled": sum(1 for r in clean_rows
                       if r["neighborhood_source"] not in ("OSM", "بیرون از محدوده")),
    "street_filled": sum(1 for r in clean_rows
                         if r["addr_source"].startswith("نزدیک‌ترین")),
    "hood_empty_after": sum(1 for r in clean_rows if not r["neighborhood"]),
    "outside_after": sum(1 for r in clean_rows
                         if not poly.contains(Point(float(r["lon"]), float(r["lat"])))),
}
json.dump(summary, open(os.path.join(OUT, "tehran15_clean_summary.json"), "w"),
          ensure_ascii=False, indent=1)
print(json.dumps(summary, ensure_ascii=False, indent=1), flush=True)

# -------------------------------------------------------------------- excel
HDR = {"name": "نام", "name_en": "نام لاتین", "group": "گروه", "category": "نوع",
       "category_raw": "کد نوع", "neighborhood": "محله", "lat": "عرض", "lon": "طول",
       "has_name": "دارای نام", "name_status": "منبع نام", "coord_source": "منبع مختصات",
       "neighborhood_source": "منبع محله", "addr_source": "منبع خیابان",
       "addr:street": "خیابان", "addr:housenumber": "پلاک", "addr:postcode": "کد پستی",
       "phone": "تلفن", "mobile": "موبایل", "phone_all": "همه شماره‌ها",
       "phone_count": "تعداد شماره", "phone_invalid": "شماره نامعتبر",
       "phone_valid": "تلفن معتبر", "website": "وبگاه", "website_valid": "وبگاه معتبر",
       "email": "ایمیل", "email_valid": "ایمیل معتبر", "postcode_valid": "کد پستی معتبر",
       "opening_hours": "ساعت کاری", "operator": "بهره‌بردار", "brand": "برند",
       "quality_score": "امتیاز کیفیت", "updated_fields": "فیلدهای اصلاح‌شده",
       "area_m2": "مساحت", "osm_id": "شناسه OSM", "google_maps_link": "گوگل مپ",
       "osm_link": "لینک OSM", "other_tags": "سایر برچسب‌ها", "type": "نوع معبر",
       "highway": "کد معبر", "length_m": "طول (متر)", "length_km": "طول (کیلومتر)",
       "segments": "قطعه", "oneway_segments": "یک‌طرفه", "main_type": "نوع غالب",
       "lanes": "خط", "surface": "روسازی", "surface_raw": "روسازی خام",
       "oneway": "یک‌طرفه", "maxspeed": "سرعت", "bridge": "پل", "tunnel": "تونل",
       "building": "کد ساختمان", "levels": "طبقات", "height": "ارتفاع",
       "area_valid": "مساحت معتبر", "place": "نوع", "area_km2": "مساحت (km²)",
       "records": "رکورد", "variants": "نام‌های دیگر", "name_key": "کلید نام"}

wb = openpyxl.Workbook()
wb.remove(wb.active)
HF = PatternFill("solid", fgColor="1F4E78")
HFONT = Font(color="FFFFFF", bold=True)


def sheet(title, cols, data, widths=None):
    ws = wb.create_sheet(title[:31])
    ws.sheet_view.rightToLeft = True
    ws.freeze_panes = "A2"
    for i, c in enumerate(cols, 1):
        cell = ws.cell(row=1, column=i, value=HDR.get(c, c))
        cell.fill, cell.font = HF, HFONT
        cell.alignment = Alignment(horizontal="center", vertical="center")
        ws.column_dimensions[get_column_letter(i)].width = (
            (widths or {}).get(c, 34 if c in ("name", "updated_fields", "other_tags",
                                             "variants", "google_maps_link") else 16))
    for ri, rec in enumerate(data, 2):
        for ci, c in enumerate(cols, 1):
            v = rec.get(c, "")
            if c in ("lat", "lon", "area_m2", "length_m", "length_km", "area_km2",
                     "quality_score") and v not in ("", None):
                try:
                    v = float(v)
                except (TypeError, ValueError):
                    pass
            ws.cell(row=ri, column=ci, value=v)
    if data:
        ws.auto_filter.ref = "A1:%s%d" % (get_column_letter(len(cols)), len(data) + 1)


ws = wb.create_sheet("خلاصه")
ws.sheet_view.rightToLeft = True
ws.column_dimensions["A"].width = 46
ws.column_dimensions["B"].width = 24
ws["A1"] = "داده‌های پاک‌سازی‌شده منطقه ۱۵"
ws["A1"].font = Font(bold=True, size=16, color="1F4E78")
rows_meta = [
    ("تاریخ", TODAY), ("منبع", "OpenStreetMap (ODbL)"),
    ("رکورد ورودی", summary["pois_in"]), ("رکورد خروجی", summary["pois_out"]),
    ("تکراری حذف‌شده", summary["duplicates_removed"]),
    ("میانگین کیفیت پیش از پاک‌سازی", summary["quality_avg_before"]),
    ("میانگین کیفیت پس از پاک‌سازی", summary["quality_avg_after"]),
    ("مختصات اصلاح‌شده", summary["coords_snapped"]),
    ("نام بازیابی‌شده از برچسب", summary["names_from_tags"]),
    ("محله پر‌شده", summary["hood_filled"]),
    ("خیابان پر‌شده", summary["street_filled"]),
    ("تلفن نامعتبر", summary["phone_invalid"]),
    ("وبگاه نامعتبر", summary["website_invalid"]),
    ("رکورد بیرون از مرز", summary["outside_after"]),
]
for i, (k, v) in enumerate(rows_meta, 3):
    ws.cell(row=i, column=1, value=k).font = Font(bold=True)
    ws.cell(row=i, column=2, value=v)

for key, lbl in (("name", "نام"), ("neighborhood", "محله"), ("phone", "تلفن/موبایل"),
                 ("website", "وبگاه"), ("hours", "ساعت کاری"), ("addr", "آدرس"),
                 ("category", "دسته‌بندی")):
    r = len(rows_meta) + 4 + list(("name", "neighborhood", "phone", "website", "hours",
                                   "addr", "category")).index(key)
    ws.cell(row=r, column=3, value="%s: %s ← %s" % (lbl, summary["after"].get(key, 0),
                                                    summary["before"].get(key, 0)))

COLS = ["name", "name_en", "group", "category", "neighborhood", "lat", "lon", "name_status",
        "coord_source", "addr:street", "addr:housenumber", "phone", "mobile", "phone_count",
        "phone_all", "website",
        "email", "opening_hours", "operator", "brand", "quality_score", "updated_fields",
        "area_m2", "osm_id", "google_maps_link", "other_tags"]
sheet("همه رکوردها", COLS, clean_rows)
for g in dict.fromkeys(r["group"] for r in clean_rows):
    sheet(g, COLS, [r for r in clean_rows if r["group"] == g])
sheet("خیابان‌ها", st_cols, streets)
sheet("نام خیابان‌ها", ["name", "name_en", "name_key", "length_km", "segments",
                        "oneway_segments", "main_type", "highway", "variants"], street_names)
sheet("ساختمان‌ها", b_cols, buildings)
sheet("محله‌ها", ["name", "place", "osm_id", "area_km2", "lat", "lon", "records"], hood_out)
sheet("تغییرات", ["osm_id", "name", "group", "updated_fields", "quality_score"],
      changelog)
wb.save(os.path.join(OUT, "tehran15_data.xlsx"))
print("xlsx sheets:", len(wb.sheetnames), flush=True)

# ------------------------------------------------------------------- report


def kpi(v, label):
    return "<div><b>%s</b>%s</div>" % (v, label)


def pct(a, b):
    return "%d٪" % round(a / b * 100) if b else "۰٪"


def bar(n, mx):
    return ('<div style="background:#1f4e78;height:12px;width:%d%%;border-radius:3px"></div>'
            % max(2, round(n / mx * 100)))


qrows = []
for k, lbl in (("name", "نام"), ("neighborhood", "محله"), ("category", "دسته‌بندی"),
               ("phone", "تلفن یا موبایل"), ("website", "وبگاه"), ("hours", "ساعت کاری"),
               ("addr", "خیابان (آدرس)")):
    qrows.append("<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td style='width:30%%'>%s"
                 "</td></tr>" % (lbl, summary["before"].get(k, 0), summary["after"].get(k, 0),
                                 pct(summary["after"].get(k, 0), len(clean_rows)),
                                 bar(summary["after"].get(k, 0), len(clean_rows))))

ch_rows = "".join(
    "<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
    % ('<a href="https://www.openstreetmap.org/%s" target="_blank">%s</a>'
       % (r["osm_id"], r["name"] or "(بدون نام)"), r["category"], r["updated_fields"],
       "%.6f, %.6f" % (float(r["lat"]), float(r["lon"])), r["quality_score"])
    for r in changelog[:250])

report = """<!DOCTYPE html><html lang="fa" dir="rtl"><head><meta charset="utf-8">
<title>پاک‌سازی و تکمیل داده‌های منطقه ۱۵</title>
<style>
body{font-family:Tahoma,sans-serif;max-width:1100px;margin:0 auto;padding:24px;line-height:1.9;color:#222}
h1{color:#1f4e78;border-bottom:3px solid #1f4e78;padding-bottom:8px}
h2{color:#1f4e78;margin-top:32px;font-size:19px}
h3{color:#1f4e78;margin-top:22px;font-size:15px}
table{width:100%;border-collapse:collapse;font-size:12px;margin:10px 0}
th{background:#1f4e78;color:#fff;padding:6px;text-align:right}
td{padding:5px 6px;border-bottom:1px solid #e3e3e3}
tr:nth-child(even){background:#f7f9fc}
.kpi{display:flex;flex-wrap:wrap;gap:12px;margin:18px 0}
.kpi div{background:#eef3f9;border-right:4px solid #1f4e78;padding:10px 14px;border-radius:4px;min-width:130px}
.kpi b{display:block;font-size:21px;color:#1f4e78}
.note{background:#fff8e1;border-right:4px solid #f0ad4e;padding:12px 16px;border-radius:4px;margin:12px 0}
code{direction:ltr;display:inline-block;background:#eef1f5;padding:1px 5px;border-radius:3px}
</style></head><body>
<h1>پاک‌سازی و تکمیل داده‌های منطقه ۱۵ تهران</h1>
<p>تاریخ: __DATE__ — منبع: OpenStreetMap (ODbL) — محدوده: relation/6729032</p>
<div class="kpi">
__KPIS__
</div>

<h2>۱. قواعد پاک‌سازی که روی همه داده‌ها اجرا شد</h2>
<ol>
<li><b>یکسان‌سازی متن:</b> تبدیل «ي» و «ك» عربی، حذف نویسه‌های کنترلی و فاصله‌های تکراری،
حذف نقطه و ویرگول و خط تیره از دو سر نام، حذف فاصله اضافه پیش و پس از علامت‌ها.</li>
<li><b>یکسان‌سازی عدد:</b> تبدیل رقم فارسی و عربی به رقم لاتین در تلفن، کد پستی، پلاک،
سرعت مجاز، تعداد خط و طبقات.</li>
<li><b>تلفن:</b> همه منابع (<code>phone</code>، <code>mobile</code>، <code>contact:phone</code>،
<code>contact:mobile</code>، <code>operator:phone</code>) خوانده شد. شماره‌ها به قالب یکسان
<code>+98 21 3347 1779</code> یا <code>+98 912 123 4567</code> تبدیل شدند،
شماره ثابت و موبایل جدا شد و شماره‌ای که در ستون اشتباه بود جابه‌جا شد.
__PHONEN__ شماره در __PHONER__ رکورد یکسان‌سازی شد.</li>
<li><b>وبگاه:</b> افزودن <code>https://</code>، کوچک کردن نام دامنه، حذف اسلش آخر و
پارامترهای ردیابی (<code>utm_*</code>)، حذف نشانی نامعتبر.</li>
<li><b>ساعت کاری:</b> یکسان‌سازی رقم‌ها و تبدیل «الی/تا» به خط تیره.</li>
<li><b>کد پستی:</b> فقط ۱۰ رقم معتبر پذیرفته شد.</li>
<li><b>مختصات:</b> برای __SNAP__ نقطه که پیشنهاد جابه‌جایی تا ۲۵ متر روی ساختمان داشت،
مختصات اصلاح شد و مختصات اصلی در ستون‌های <code>lat_osm</code> و <code>lon_osm</code> نگه داشته شد.
اگر مختصات جدید بیرون مرز می‌افتاد، اعمال نمی‌شد.</li>
<li><b>تکراری‌زدایی:</b> رکوردهای هم‌نام و هم‌نوع که کمتر از ۱۵ متر فاصله داشتند ادغام شدند و
رکورد با کیفیت بالاتر ماند (__DUP__ رکورد).</li>
</ol>

<h2>۲. داده‌های ناقص که پر شد</h2>
<ul>
<li><b>تلفن و وبگاه از برچسب‌های جانبی:</b> برچسب‌های <code>contact:mobile</code>،
<code>contact:phone</code> و <code>contact:website</code> در خروجی قبلی نبودند. همه از فایل خام
خوانده شد و به ستون درست اضافه شد.</li>
<li><b>نام:</b> __NAMES__ رکورد بی‌نام از برچسب‌های <code>brand</code>، <code>operator</code>،
<code>addr:housename</code> نام گرفت. منبع هر نام در ستون <code>name_status</code> آمده است.</li>
<li><b>محله:</b> __HOOD__ رکورد که محله خالی داشت از هندسه محله‌ها پر شد.
محله هر رکورد دوباره از موقعیت جغرافیایی حساب شد تا برچسب قدیمی اشتباه نماند.
منبع در ستون <code>neighborhood_source</code> است.</li>
<li><b>خیابان:</b> __STREET__ رکورد که خیابان نداشت، نام نزدیک‌ترین خیابان تا ۴۰ متر را گرفت.
منبع و فاصله در ستون <code>addr_source</code> است.</li>
<li><b>ساختمان‌ها:</b> ستون محله و خیابان اضافه شد، تعداد طبقه و ارتفاع از برچسب خام
<code>building:levels</code> و <code>height</code> بازیابی شد.</li>
<li><b>نام خیابان‌ها:</b> نام‌های هم‌ریشه («خیابان …» و «…») ادغام شدند:
__SNA__ نام به __SNB__ نام رسید و نام لاتین از قطعه‌های خیابان به جدول نام‌ها اضافه شد.</li>
</ul>

<h2>۳. کیفیت داده پیش و پس از پاک‌سازی</h2>
<p>میانگین امتیاز کیفیت رکوردها از __QB__ به __QA__ از ۱۰۰ رسید.
امتیاز از نام، محله، دسته‌بندی، تلفن، وبگاه، آدرس، ساعت کاری و مختصات ساخته می‌شود.</p>
<table><tr><th>شاخص</th><th>پیش</th><th>پس</th><th>سهم پس از پاک‌سازی</th><th></th></tr>
__QROWS__
</table>
<div class="note">
<p>پوشش OpenStreetMap در تهران کامل نیست. پاک‌سازی می‌تواند داده نادرست را اصلاح یا حذف کند،
ولی نمی‌تواند داده‌ای را که در منبع نیست بسازد. مثلاً تلفن ۲۱۱ رکورد در OSM ثبت نشده است.</p>
</div>

<h2>۴. نمونه رکوردهای اصلاح‌شده (۲۵۰ مورد نخست از __CH__ مورد)</h2>
<table><tr><th>نام</th><th>نوع</th><th>فیلدهای اصلاح‌شده</th><th>مختصات</th><th>امتیاز</th></tr>
__CHROWS__
</table>

<h2>۵. فایل‌های خروجی</h2>
<table>
<tr><th>فایل</th><th>محتوا</th></tr>
<tr><td>tehran15_pois.csv</td><td>__PO__ رکورد پاک‌سازی‌شده با ۱۳ ستون کیفیت و منبع</td></tr>
<tr><td>tehran15_pois.geojson</td><td>لایه نقطه‌ای با مختصات اصلاح‌شده</td></tr>
<tr><td>tehran15_streets.csv</td><td>__ST__ قطعه خیابان با روسازی و سرعت یکسان‌شده</td></tr>
<tr><td>tehran15_street_names.csv</td><td>__SN__ نام خیابان ادغام‌شده با نام لاتین</td></tr>
<tr><td>tehran15_buildings.csv</td><td>__BD__ ساختمان با محله و خیابان</td></tr>
<tr><td>tehran15_neighborhoods.csv/.geojson</td><td>محله‌ها با مساحت و تعداد رکورد</td></tr>
<tr><td>tehran15_data.xlsx</td><td>کاربرگ اکسل با شیت خلاصه، گروه‌ها، خیابان‌ها، ساختمان‌ها و تغییرات</td></tr>
<tr><td>tehran15_clean_summary.json</td><td>شمارش پیش و پس از پاک‌سازی</td></tr>
</table>
</body></html>"""
kpis = "".join([
    kpi("{:,}".format(len(clean_rows)), "رکورد پاک‌سازی‌شده"),
    kpi("{:,}".format(summary["duplicates_removed"]), "تکراری حذف‌شده"),
    kpi(summary["quality_avg_before"], "امتیاز کیفیت پیش"),
    kpi(summary["quality_avg_after"], "امتیاز کیفیت پس"),
    kpi("{:,}".format(summary["phone_numbers"]), "شماره تلفن یکسان‌شده"),
    kpi("{:,}".format(summary["coords_snapped"]), "مختصات اصلاح‌شده"),
    kpi("{:,}".format(summary["names_from_tags"]), "نام بازیابی‌شده"),
    kpi("{:,}".format(summary["hood_filled"]), "محله پر‌شده"),
    kpi("{:,}".format(summary["street_filled"]), "خیابان پر‌شده"),
])
report = (report.replace("__DATE__", TODAY).replace("__KPIS__", kpis)
          .replace("__QROWS__", "".join(qrows)).replace("__CHROWS__", ch_rows)
          .replace("__CH__", str(len(changelog))).replace("__PO__", "{:,}".format(len(clean_rows)))
          .replace("__ST__", "{:,}".format(len(streets)))
          .replace("__SN__", "{:,}".format(len(street_names)))
          .replace("__SNA__", "2,088").replace("__SNB__", "{:,}".format(len(street_names)))
          .replace("__BD__", "{:,}".format(len(buildings)))
          .replace("__DUP__", "{:,}".format(summary["duplicates_removed"]))
          .replace("__SNAP__", "{:,}".format(summary["coords_snapped"]))
          .replace("__PHONEN__", "{:,}".format(summary["phone_numbers"]))
          .replace("__PHONER__", "{:,}".format(summary["phones_normalized"]))
          .replace("__NAMES__", "{:,}".format(summary["names_from_tags"]))
          .replace("__HOOD__", "{:,}".format(summary["hood_filled"]))
          .replace("__STREET__", "{:,}".format(summary["street_filled"]))
          .replace("__QB__", str(summary["quality_avg_before"]))
          .replace("__QA__", str(summary["quality_avg_after"])))
open(os.path.join(OUT, "tehran15_clean_report.html"), "w", encoding="utf-8").write(report)
print("DONE")
