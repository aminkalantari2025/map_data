"""Build the District 15 datasets: POIs, streets, buildings, neighborhoods."""
import csv
import json
import math
import os
from collections import Counter, defaultdict
from shapely import wkt
from shapely.geometry import LineString, Point, Polygon, mapping
from shapely.ops import polygonize, unary_union

poly = wkt.loads(open("data/boundary_15.wkt").read())
MINX, MINY, MAXX, MAXY = poly.bounds
os.makedirs("out", exist_ok=True)

# ------------------------------------------------------------------ taxonomy
FOOD = {"restaurant", "fast_food", "cafe", "food_court", "ice_cream", "juice_bar", "canteen",
        "bakery", "confectionery", "deli", "pastry", "coffee"}
HEALTH = {"pharmacy", "hospital", "clinic", "dentist", "doctors", "laboratory", "veterinary",
          "blood_bank", "nursing_home", "social_facility", "childcare", "health_post",
          "medical_laboratory", "physiotherapist", "psychotherapist", "optician", "hearing_aids"}
EDU = {"school", "kindergarten", "college", "university", "language_school", "driving_school",
       "music_school", "prep_school", "training", "library", "research_institute",
       "public_bookcase", "educational_institution"}
STAY = {"hotel", "hostel", "guest_house", "motel", "apartment", "camp_site"}
TOUR = {"attraction", "museum", "artwork", "viewpoint", "gallery", "zoo", "theme_park",
        "aquarium", "information", "picnic_site", "monument", "memorial"}
TRANSPORT = {"parking", "parking_space", "parking_entrance", "bus_station", "taxi", "fuel",
             "charging_station", "bicycle_parking", "bicycle_rental", "car_sharing",
             "motorcycle_parking", "subway_entrance", "bus_stop", "station", "halt",
             "tram_stop", "ferry_terminal"}
SERVICE = {"bank", "atm", "bureau_de_change", "post_office", "money_transfer", "post_depot",
           "car_wash", "car_rental", "car_repair", "marketplace", "toilets", "drinking_water",
           "shelter", "bench", "fountain", "recycling", "internet_cafe", "laundry",
           "travel_agency", "funeral_hall", "public_bath", "telephone", "vending_machine"}
PUBLIC = {"townhall", "police", "fire_station", "courthouse", "embassy", "government",
          "ranger_station", "prison", "customs", "public_building", "register_office",
          "community_centre", "social_centre", "courthouse"}
LEISURE = {"park", "garden", "playground", "pitch", "sports_centre", "fitness_centre",
           "stadium", "swimming_pool", "track", "dog_park", "nature_reserve", "water_park",
           "bowling_alley", "horse_riding", "amusement_arcade", "escape_game",
           "trampoline_park", "sports_hall", "recreation_ground"}

LABELS = {
    "restaurant": "رستوران", "fast_food": "فست‌فود", "cafe": "کافه", "food_court": "فودکورت",
    "ice_cream": "بستنی‌فروشی", "juice_bar": "آبمیوه‌بستنی", "canteen": "سلف‌سرویس",
    "bakery": "نانوایی", "confectionery": "قنادی", "deli": "غذای آماده", "pastry": "شیرینی‌فروشی",
    "coffee": "قهوه‌فروشی",
    "pharmacy": "داروخانه", "hospital": "بیمارستان", "clinic": "درمانگاه",
    "dentist": "دندانپزشک", "doctors": "پزشک", "laboratory": "آزمایشگاه",
    "veterinary": "دامپزشک", "blood_bank": "بانک خون", "nursing_home": "خانه سالمندان",
    "health_post": "خانه بهداشت", "optician": "عینک‌فروشی", "physiotherapist": "فیزیوتراپی",
    "school": "مدرسه", "kindergarten": "مهدکودک", "college": "کالج", "university": "دانشگاه",
    "language_school": "آموزشگاه زبان", "driving_school": "آموزشگاه رانندگی",
    "library": "کتابخانه", "training": "مرکز آموزشی", "music_school": "آموزشگاه موسیقی",
    "research_institute": "پژوهشکده", "educational_institution": "موسسه آموزشی",
    "hotel": "هتل", "hostel": "هاستل", "guest_house": "مهمان‌خانه", "motel": "متل",
    "apartment": "آپارتمان مسافرتی",
    "attraction": "جاذبه گردشگری", "museum": "موزه", "artwork": "اثر هنری",
    "viewpoint": "چشم‌انداز", "gallery": "گالری", "zoo": "باغ‌وحش", "theme_park": "شهربازی",
    "aquarium": "آکواریوم", "picnic_site": "محوطه پیک‌نیک", "monument": "یادمان",
    "memorial": "یادبود", "information": "مرکز اطلاع‌رسانی",
    "park": "پارک", "garden": "بوستان", "playground": "زمین بازی", "pitch": "زمین ورزشی",
    "sports_centre": "مجموعه ورزشی", "fitness_centre": "باشگاه بدنسازی",
    "stadium": "ورزشگاه", "swimming_pool": "استخر", "track": "پیست",
    "sports_hall": "سالن ورزشی", "dog_park": "پارک سگ", "water_park": "پارک آبی",
    "bowling_alley": "بولینگ", "horse_riding": "اسب‌سواری",
    "parking": "پارکینگ", "bus_station": "پایانه اتوبوس", "bus_stop": "ایستگاه اتوبوس",
    "taxi": "تاکسی", "fuel": "پمپ بنزین", "charging_station": "ایستگاه شارژ خودرو",
    "bicycle_parking": "پارک دوچرخه", "bicycle_rental": "اجاره دوچرخه",
    "subway_entrance": "ورودی مترو", "station": "ایستگاه", "halt": "ایستگاه قطار",
    "tram_stop": "ایستگاه تراموا", "motorcycle_parking": "پارک موتورسیکلت",
    "bank": "بانک", "atm": "خودپرداز", "bureau_de_change": "صرافی",
    "post_office": "اداره پست", "money_transfer": "حواله‌جات", "toilets": "سرویس بهداشتی",
    "drinking_water": "آب آشامیدنی", "car_wash": "کارواش", "car_repair": "تعمیرگاه خودرو",
    "car_rental": "اجاره خودرو", "marketplace": "بازار", "vending_machine": "فروشگاه خودکار",
    "telephone": "تلفن عمومی", "recycling": "بازیافت", "internet_cafe": "کافی‌نت",
    "laundry": "خشکشویی", "travel_agency": "آژانس مسافرتی", "shelter": "پناهگاه",
    "bench": "نیمکت", "fountain": "فواره",
    "townhall": "شهرداری", "police": "کلانتری", "fire_station": "آتش‌نشانی",
    "courthouse": "دادگاه", "embassy": "سفارت", "government": "سازمان دولتی",
    "place_of_worship": "محل عبادت", "community_centre": "فرهنگسرا",
    "arts_centre": "مرکز هنری", "cinema": "سینما", "theatre": "تئاتر",
    "nightclub": "کلوب شبانه", "events_venue": "سالن رویداد",
    "butcher": "قصابی", "greengrocer": "میوه‌فروشی", "supermarket": "سوپرمارکت",
    "convenience": "بقالی", "clothes": "پوشاک", "shoes": "کیف و کفش",
    "electronics": "لوازم برقی", "mobile_phone": "موبایل", "hardware": "ابزارفروشی",
    "furniture": "مبلمان", "florist": "گل‌فروشی", "books": "کتاب‌فروشی",
    "stationery": "لوازم‌التحریر", "sports": "لوازم ورزشی", "jewelry": "طلا و جواهر",
    "beauty": "آرایشگاه زنانه", "hairdresser": "آرایشگاه", "car": "نمایشگاه خودرو",
    "car_parts": "لوازم یدکی", "doityourself": "ابزار و یراق", "chemist": "شوینده و بهداشتی",
    "perfumery": "عطر و ادکلن", "pet": "لوازم حیوانات", "toys": "اسباب‌بازی",
    "dry_cleaning": "خشکشویی", "copyshop": "کپی و پرینت", "travel_agent": "آژانس مسافرتی",
    "department_store": "فروشگاه بزرگ", "mall": "مرکز خرید", "variety_store": "فروشگاه متنوع",
    "residential": "مسکونی", "commercial": "تجاری", "retail": "خرده‌فروشی",
    "industrial": "صناعتی", "yes": "ساختمان", "house": "خانه", "apartments": "مجتمع مسکونی",
    "mosque": "مسجد", "church": "کلیسا", "synagogue": "کنیسه",
    "islamic": "اسلامی", "christian": "مسیحی",
    "primary": "خیابان اصلی", "secondary": "خیابان", "tertiary": "خیابان محلی",
    "residential_road": "کوچه", "footway": "پیاده‌رو", "service": "راه دسترسی",
    "motorway": "بزرگراه", "trunk": "بزرگراه", "unclassified": "معبر",
    "office": "دفتر", "company": "شرکت", "it": "فناوری اطلاعات",
    "estate_agent": "مشاور املاک", "lawyer": "وکیل", "accountant": "حسابدار",
    "engineer": "مهندس مشاور", "insurance": "بیمه", "financial": "مالی",
    "government_office": "اداره", "telecommunication": "مخابرات", "npo": "سازمان مردم‌نهاد",
    "place": "مکان", "square": "میدان", "crossing": "گذرگاه عابر",
    "neighbourhood": "محله", "quarter": "محله", "suburb": "منطقه",
    "locality": "آبادی", "borough": "منطقه", "city_district": "منطقه شهری",
    "grass": "چمن", "water": "پهنه آبی", "wood": "بیشه", "forest": "جنگل",
    "scrub": "بوته‌زار", "cemetery": "قبرستان", "farmland": "زمین کشاورزی",
    "orchard": "باغ", "meadow": "علفزار", "basin": "حوضچه", "wetland": "تالاب",
    "river": "رودخانه", "stream": "جوی", "canal": "کانال", "ditch": "کانال",
    "spring": "چشمه", "sand": "شن‌زار", "rock": "صخره", "bare_rock": "سنگ‌لاشه",
    "tree": "درخت", "tree_row": "ردیف درخت", "bush": "بوته",
    "tower": "برج برق", "pole": "تیر برق", "line": "خط برق", "cables": "کابل برق",
    "minor_line": "خط برق فشار ضعیف", "substation": "پست برق",
    "street_cabinet": "جعبه مخابراتی", "water_tower": "برج آب",
    "chimney": "دودکش", "storage_tank": "مخزن", "mast": "دکل",
    "surveillance": "دوربین مداربسته", "camera": "دوربین",
    "block": "مانع", "yes_block": "مانع", "gate": "درب", "wall": "دیوار",
    "fence": "حصار", "hedge": "پرچین", "bollard": "ستون", "lift_gate": "راه‌بند",
    "retaining_wall": "دیوار حائل", "kerb": "جدول",
    "پناهگاه": "پناهگاه",
    "traffic_signals": "چراغ راهنمایی", "speed_camera": "دوربین سرعت",
    "motorway_junction": "تقاطع بزرگراه", "street_lamp": "چراغ خیابان",
}

GROUP_ORDER = ["خوراک و نوشیدنی", "خرید و تجارت", "سلامت و درمان", "آموزش",
               "اداری و عمومی", "مذهبی", "حمل‌ونقل", "خدمات شهری و مالی",
               "ورزش، تفریح و فرهنگ", "گردشگری", "اقامت", "فضای سبز و کاربری زمین",
               "فضای شهری و محله", "تاسیسات شهری", "مرز و تقسیمات",
               "ساختمان و عارضه", "ترافیک و معابر", "سایر"]


def lab(v):
    if not v:
        return ""
    return LABELS.get(v, v)


def classify(t):
    a = t.get("amenity")
    s = t.get("shop")
    to = t.get("tourism")
    le = t.get("leisure")
    of = t.get("office")
    hc = t.get("healthcare")
    hi = t.get("historic")
    sp = t.get("sport")
    pt = t.get("public_transport")
    rw = t.get("railway")
    hw = t.get("highway")
    land = t.get("landuse")
    nat = t.get("natural")
    bl = t.get("building")
    rl = t.get("religion")
    if a in FOOD:
        return "خوراک و نوشیدنی", a
    if hc or a in HEALTH:
        return "سلامت و درمان", hc or a
    if a in EDU:
        return "آموزش", a
    if s:
        return "خرید و تجارت", s
    if to in STAY:
        return "اقامت", to
    if a in PUBLIC or of:
        return "اداری و عمومی", a or of
    if a in TRANSPORT or pt in {"platform", "station", "stop_position"} or rw in {"station", "halt", "subway_entrance", "tram_stop"} or hw == "bus_stop":
        return "حمل‌ونقل", a or rw or hw
    if a in SERVICE:
        return "خدمات شهری و مالی", a
    if a == "place_of_worship" or rl:
        return "مذهبی", a or rl
    if to in TOUR or hi:
        return "گردشگری", to or hi
    if le in LEISURE or sp or a in {"cinema", "theatre", "community_centre", "arts_centre"}:
        return "ورزش، تفریح و فرهنگ", a or le or sp
    if land or nat or le:
        return "فضای سبز و کاربری زمین", land or nat or le
    if t.get("place"):
        return "فضای شهری و محله", t.get("place")
    if t.get("power") or t.get("man_made") or t.get("advertising"):
        return "تاسیسات شهری", t.get("power") or t.get("man_made")
    if t.get("craft"):
        return "خرید و تجارت", t.get("craft")
    if t.get("boundary") == "administrative" or t.get("admin_level"):
        return "مرز و تقسیمات", t.get("admin_level") and ("سطح " + t["admin_level"])
    if t.get("route"):
        return "حمل‌ونقل", t.get("route")
    if bl:
        return "ساختمان و عارضه", bl
    if hw or t.get("barrier"):
        return "ترافیک و معابر", hw or t.get("barrier")
    if a:
        return "سایر", a
    return "سایر", ""


def gname(t):
    return (t.get("name:fa") or t.get("name") or t.get("name:en")
            or t.get("official_name") or t.get("brand") or "").strip()


# ------------------------------------------------------------ neighborhoods
coords = __import__("pickle").load(open("data/15_coords.pkl", "rb"))
import osmium

place_rels = {}


class RH(osmium.SimpleHandler):
    def relation(self, r):
        t = dict(r.tags)
        if t.get("place") in ("neighbourhood", "quarter", "suburb", "city_district", "borough"):
            ws = [m.ref for m in r.members if m.type == "w"]
            if ws:
                place_rels[r.id] = (t, ws)


RH().apply_file("data/iran.osm.pbf", locations=False)
need = {w for _, ws in place_rels.values() for w in ws}
wpts = {}


class WH(osmium.SimpleHandler):
    def way(self, w):
        if w.id in need:
            p = [coords[n.ref] for n in w.nodes if n.ref in coords]
            if len(p) >= 2:
                wpts[w.id] = p


WH().apply_file("data/iran.osm.pbf", locations=False)

hoods = []
for rid, (t, ws) in place_rels.items():
    lines = [LineString(wpts[w]) for w in ws if w in wpts]
    if not lines:
        continue
    ps = list(polygonize(unary_union(lines)))
    if not ps:
        continue
    g = unary_union(ps).intersection(poly)
    if g.is_empty:
        continue
    km2 = g.area * 111.32 ** 2 * 0.81
    if km2 < 0.03 or km2 > 10:  # drop fragments of other districts and district-wide shapes
        continue
    hoods.append({"osm_id": "relation/%d" % rid, "name": t.get("name") or t.get("name:en"),
                  "place": t.get("place"), "geom": g, "km2": km2})
# one polygon per name, keep the larger
uniq = {}
for h in hoods:
    prev = uniq.get((h["name"], h["place"]))
    if prev is None or h["km2"] > prev["km2"]:
        uniq[(h["name"], h["place"])] = h
hoods = list(uniq.values())
print("neighborhood polygons:", len(hoods))

hood_feats = [{"type": "Feature", "properties": {"name": h["name"], "place": h["place"],
                                                 "osm_id": h["osm_id"]},
               "geometry": mapping(h["geom"])} for h in hoods]
json.dump({"type": "FeatureCollection", "features": hood_feats},
          open("out/tehran15_neighborhoods.geojson", "w"), ensure_ascii=False)


def hood_of(lon, lat):
    p = Point(lon, lat)
    hits = [(h["km2"], h["name"]) for h in hoods if h["geom"].contains(p)]
    if hits:
        return min(hits)[1] or ""
    return ""


# ------------------------------------------------------------------ load raw
EXTRA_KEYS = ["name:en", "alt_name", "old_name", "addr:street", "addr:housenumber",
              "addr:postcode", "addr:city", "addr:district", "addr:neighbourhood",
              "phone", "mobile", "contact:phone", "website", "contact:website",
              "contact:email", "email", "opening_hours", "operator", "brand", "brand:fa",
              "cuisine", "capacity", "wheelchair", "religion", "denomination",
              "healthcare:speciality", "beds", "description", "wikipedia", "wikidata",
              "internet_access", "payment:cash", "payment:cards", "outdoor_seating",
              "takeaway", "delivery", "ref", "lanes", "surface", "maxspeed", "oneway",
              "layer", "level", "building:levels", "start_date", "isced:level",
              "operator:type", "network", "route_ref", "shelter", "bench", "lit",
              "drinking_water", "fee", "charge", "access", "opening_date", "source",
              "building:use", "addr:province", "contact:mobile", "fax",
              "contact:fax", "operator:phone", "operator:website"]
USED = set(EXTRA_KEYS) | {"__osm", "__lon", "__lat", "__area_m2", "name", "__coords",
                          "__length_m", "__osm_id"}


def load(path, skip_highway_only=True):
    recs = []
    for line in open(path):
        t = json.loads(line)
        lon, lat = t.get("__lon"), t.get("__lat")
        if lon is None or lat is None:
            continue
        if not (MINX - 0.002 <= lon <= MAXX + 0.002 and MINY - 0.002 <= lat <= MAXY + 0.002):
            continue
        g, sub = classify(t)
        if (skip_highway_only and g == "ترافیک و معابر"
                and not t["__osm"].startswith("node/")):
            continue
        if g == "ساختمان و عارضه" and not gname(t):
            continue
        recs.append(t)
    return recs


nodes = load("data/15_nodes.jsonl")
ways = load("data/15_ways.jsonl")
rels = load("data/15_relations.jsonl")
allrecs = nodes + ways + rels
print("records in district area:", len(allrecs))

rows = []
for t in allrecs:
    group, sub = classify(t)
    name = gname(t)
    lon, lat = round(t["__lon"], 6), round(t["__lat"], 6)
    row = {
        "osm_id": t["__osm"],
        "name": name,
        "name_en": t.get("name:en", ""),
        "group": group,
        "category": lab(sub),
        "category_raw": sub or "",
        "neighborhood": t.get("addr:neighbourhood") or hood_of(lon, lat),
        "lat": lat, "lon": lon,
        "has_name": "بله" if name else "خیر",
    }
    for k in EXTRA_KEYS:
        if k in ("name:en",):
            continue
        row[k] = t.get(k, "")
    row["area_m2"] = t.get("__area_m2", "")
    row["other_tags"] = "; ".join(f"{k}={v}" for k, v in sorted(t.items()) if k not in USED)
    row["osm_url"] = "https://www.openstreetmap.org/%s" % t["__osm"]
    row["gmaps_url"] = "https://www.google.com/maps/search/?api=1&query=%s,%s" % (lat, lon)
    row["google_maps_link"] = row["gmaps_url"]
    row["osm_link"] = row["osm_url"]
    rows.append(row)

# dedupe identical name+category within ~30 m
dedup = {}
for r in rows:
    key = (r["name"], r["category_raw"], round(r["lat"], 3), round(r["lon"], 3))
    if not r["name"]:
        key = (r["osm_id"],)
    prev = dedup.get(key)
    rank = {"relation": 3, "way": 2, "node": 1}
    if prev is None:
        dedup[key] = r
    else:
        rk = rank.get(r["osm_id"].split("/")[0], 0)
        pk = rank.get(prev["osm_id"].split("/")[0], 0)
        if (len(r["other_tags"]), rk) > (len(prev["other_tags"]), pk):
            dedup[key] = r
rows = sorted(dedup.values(), key=lambda r: (GROUP_ORDER.index(r["group"])
                                             if r["group"] in GROUP_ORDER else 99,
                                             r["category"], r["name"]))
print("POIs after dedupe:", len(rows))

# ------------------------------------------------------------------ streets
streets = []
snames = defaultdict(lambda: {"len": 0.0, "seg": 0, "types": Counter(), "oneway": 0})
for line in open("data/15_roads.jsonl"):
    t = json.loads(line)
    pts = t.get("__coords") or []
    if not pts:
        continue
    coverage = sum(1 for p in pts if poly.contains(Point(p))) / len(pts)
    if coverage == 0:
        continue
    mid = pts[len(pts) // 2]
    ln = round(t.get("__length_m", 0) * coverage)
    rec = {"name": t.get("name", ""), "name_en": t.get("name:en", ""),
           "type": lab(t.get("highway", "")), "highway": t.get("highway", ""),
           "length_m": ln, "lanes": t.get("lanes", ""), "surface": t.get("surface", ""),
           "oneway": t.get("oneway", ""), "maxspeed": t.get("maxspeed", ""),
           "bridge": t.get("bridge", ""), "tunnel": t.get("tunnel", ""),
           "osm_id": t["__osm"], "lat": round(mid[1], 6), "lon": round(mid[0], 6)}
    streets.append(rec)
    s = snames[rec["name"]]
    s["len"] += ln
    s["seg"] += 1
    s["types"][rec["highway"]] += 1
    s["oneway"] += 1 if rec["oneway"] in ("yes", "true", "1") else 0
streets.sort(key=lambda s: -s["length_m"])
print("street segments:", len(streets), "names:", len(snames))

street_sum = []
for n, v in snames.items():
    if not n:
        continue
    street_sum.append({"name": n, "length_km": round(v["len"] / 1000, 3), "segments": v["seg"],
                       "oneway_segments": v["oneway"],
                       "main_type": lab(v["types"].most_common(1)[0][0]),
                       "highway": v["types"].most_common(1)[0][0]})
street_sum.sort(key=lambda s: -s["length_km"])

# ------------------------------------------------------------------ buildings
buildings = []
for line in open("data/15_buildings.jsonl"):
    t = json.loads(line)
    lon, lat = t.get("__lon"), t.get("__lat")
    if lon is None or not poly.contains(Point(lon, lat)):
        continue
    buildings.append({"name": gname(t), "type": lab(t.get("building")),
                      "building": t.get("building", ""), "levels": t.get("building:levels", ""),
                      "addr:street": t.get("addr:street", ""),
                      "addr:housenumber": t.get("addr:housenumber", ""),
                      "area_m2": t.get("__area_m2", ""), "lat": round(lat, 6),
                      "lon": round(lon, 6), "osm_id": t["__osm"]})
print("buildings:", len(buildings))

# ------------------------------------------------------------------ exports
TOP = ["name", "name_en", "group", "category", "category_raw", "neighborhood", "lat", "lon",
       "has_name", "addr:street", "addr:housenumber", "addr:postcode", "phone", "mobile",
       "website", "email", "opening_hours", "operator", "brand", "cuisine", "capacity",
       "wheelchair", "religion", "denomination", "healthcare:speciality", "beds",
       "description", "wikipedia", "wikidata", "area_m2", "osm_id", "google_maps_link",
       "osm_link", "other_tags"]

with open("out/tehran15_pois.csv", "w", newline="", encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=TOP, extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)

with open("out/tehran15_streets.csv", "w", newline="", encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=["name", "name_en", "type", "highway", "length_m",
                                      "lanes", "surface", "oneway", "maxspeed", "bridge",
                                      "tunnel", "lat", "lon", "osm_id"],
                       extrasaction="ignore")
    w.writeheader()
    w.writerows(streets)

with open("out/tehran15_street_names.csv", "w", newline="", encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=["name", "length_km", "segments", "oneway_segments",
                                      "main_type", "highway"])
    w.writeheader()
    w.writerows(street_sum)

with open("out/tehran15_buildings.csv", "w", newline="", encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=["name", "type", "building", "levels", "addr:street",
                                      "addr:housenumber", "area_m2", "lat", "lon", "osm_id"])
    w.writeheader()
    w.writerows(buildings)

poi_feats = [{"type": "Feature",
              "geometry": {"type": "Point", "coordinates": [r["lon"], r["lat"]]},
              "properties": {"name": r["name"], "name_en": r["name_en"], "group": r["group"],
                             "category": r["category"], "neighborhood": r["neighborhood"],
                             "phone": r["phone"] or r["mobile"], "website": r["website"],
                             "opening_hours": r["opening_hours"], "osm_id": r["osm_id"]}}
             for r in rows]
poi_feats.append({"type": "Feature", "geometry": mapping(poly),
                  "properties": {"name": "منطقه ۱۵ تهران", "kind": "boundary"}})
json.dump({"type": "FeatureCollection", "features": poi_feats},
          open("out/tehran15_pois.geojson", "w"), ensure_ascii=False)

street_feats = []
for line in open("data/15_roads.jsonl"):
    t = json.loads(line)
    pts = t.get("__coords") or []
    if len(pts) < 2 or not any(poly.contains(Point(p)) for p in pts):
        continue
    street_feats.append({"type": "Feature",
                         "geometry": {"type": "LineString", "coordinates": pts},
                         "properties": {"name": t.get("name", ""),
                                        "highway": t.get("highway", ""),
                                        "lanes": t.get("lanes", ""),
                                        "oneway": t.get("oneway", ""),
                                        "surface": t.get("surface", "")}})
json.dump({"type": "FeatureCollection", "features": street_feats},
          open("out/tehran15_streets.geojson", "w"), ensure_ascii=False)

gcount = Counter(r["group"] for r in rows)
ccount = Counter((r["group"], r["category"]) for r in rows)
hcount = Counter(r["neighborhood"] for r in rows if r["neighborhood"])
stats = {
    "district": "منطقه ۱۵ شهرداری تهران",
    "osm_boundary": "relation/6729032",
    "bbox": [round(MINX, 5), round(MINY, 5), round(MAXX, 5), round(MAXY, 5)],
    "area_km2": round(poly.area * 111.32 ** 2 * 0.81, 2),
    "total": len(rows),
    "named": sum(1 for r in rows if r["name"]),
    "groups": {g: gcount.get(g, 0) for g in GROUP_ORDER if gcount.get(g)},
    "cats": [{"group": g, "cat": c, "n": n} for (g, c), n in ccount.most_common()],
    "streets": len(streets),
    "street_names": len(street_sum),
    "street_km": round(sum(s["length_m"] for s in streets) / 1000, 1),
    "buildings": len(buildings),
    "neighborhoods": [{"name": h["name"], "place": h["place"], "osm_id": h["osm_id"],
                       "records": hcount.get(h["name"], 0)} for h in hoods
                      if h["place"] == "neighbourhood"],
    "top_streets": [(s["name"], int(s["length_km"] * 1000)) for s in street_sum[:30]],
    "with_phone": sum(1 for r in rows if r["phone"] or r["mobile"]),
    "with_web": sum(1 for r in rows if r["website"]),
    "with_hours": sum(1 for r in rows if r["opening_hours"]),
    "with_addr": sum(1 for r in rows if r["addr:street"]),
}
json.dump(stats, open("out/tehran15_stats.json", "w"), ensure_ascii=False, indent=1)
print(json.dumps({k: v for k, v in stats.items() if k not in ("cats", "top_streets",
                                                             "neighborhoods")},
                 ensure_ascii=False, indent=1))
