"""Node coordinate cache for a wider bbox (district + 5 km) to close area rings."""
import json
import pickle
import osmium

B = json.load(open("data/bbox.json"))
M = 0.06
MINLON, MINLAT, MAXLON, MAXLAT = B["minlon"] - M, B["minlat"] - M, B["maxlon"] + M, B["maxlat"] + M
coords = {}

class H(osmium.SimpleHandler):
    def node(self, n):
        lon, lat = n.location.lon, n.location.lat
        if MINLON <= lon <= MAXLON and MINLAT <= lat <= MAXLAT:
            coords[n.id] = (round(lon, 7), round(lat, 7))

H().apply_file("data/iran.osm.pbf", locations=False)
pickle.dump(coords, open("data/node_coords_big.pkl", "wb"), protocol=4)
print("nodes cached:", len(coords))
