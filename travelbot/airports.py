"""Airport coordinates for the watchlist + great-circle distance.
Add any airport you put in config.yaml here (lat, lon, city, region)."""

from __future__ import annotations

import math

AIRPORTS: dict[str, tuple[float, float, str]] = {
    # origins
    "LAX": (33.9416, -118.4085, "Los Angeles"),
    "PHL": (39.8744, -75.2424, "Philadelphia"),
    "EWR": (40.6895, -74.1745, "Newark"),
    "JFK": (40.6413, -73.7781, "New York JFK"),
    "LGA": (40.7769, -73.8740, "New York LGA"),
    # europe
    "LHR": (51.4700, -0.4543, "London"),
    "CDG": (49.0097, 2.5479, "Paris"),
    "FCO": (41.8003, 12.2389, "Rome"),
    "BCN": (41.2974, 2.0833, "Barcelona"),
    "LIS": (38.7756, -9.1354, "Lisbon"),
    "AMS": (52.3105, 4.7683, "Amsterdam"),
    "DUB": (53.4264, -6.2499, "Dublin"),
    "ATH": (37.9364, 23.9445, "Athens"),
    "MAD": (40.4983, -3.5676, "Madrid"),
    "FRA": (50.0379, 8.5622, "Frankfurt"),
    "ZRH": (47.4582, 8.5555, "Zurich"),
    "IST": (41.2753, 28.7519, "Istanbul"),
    "CPH": (55.6180, 12.6508, "Copenhagen"),
    "KEF": (63.9850, -22.6056, "Reykjavik"),
    # asia
    "NRT": (35.7720, 140.3929, "Tokyo Narita"),
    "HND": (35.5494, 139.7798, "Tokyo Haneda"),
    "ICN": (37.4602, 126.4407, "Seoul"),
    "TPE": (25.0797, 121.2342, "Taipei"),
    "BKK": (13.6900, 100.7501, "Bangkok"),
    "SIN": (1.3644, 103.9915, "Singapore"),
    "HKG": (22.3080, 113.9185, "Hong Kong"),
    "KIX": (34.4347, 135.2440, "Osaka"),
    "MNL": (14.5086, 121.0198, "Manila"),
    "DEL": (28.5562, 77.1000, "Delhi"),
    "BOM": (19.0896, 72.8656, "Mumbai"),
    "SGN": (10.8188, 106.6520, "Ho Chi Minh City"),
    "HAN": (21.2212, 105.8072, "Hanoi"),
    "PVG": (31.1443, 121.8083, "Shanghai"),
    # oceania / middle east / africa
    "SYD": (-33.9399, 151.1753, "Sydney"),
    "MEL": (-37.6690, 144.8410, "Melbourne"),
    "AKL": (-37.0082, 174.7850, "Auckland"),
    "DXB": (25.2532, 55.3657, "Dubai"),
    "DOH": (25.2731, 51.6081, "Doha"),
    "AUH": (24.4330, 54.6511, "Abu Dhabi"),
    "TLV": (32.0055, 34.8854, "Tel Aviv"),
    "JNB": (-26.1367, 28.2411, "Johannesburg"),
    "CPT": (-33.9715, 18.6021, "Cape Town"),
    "CAI": (30.1219, 31.4056, "Cairo"),
    "NBO": (-1.3192, 36.9278, "Nairobi"),
    # americas
    "CUN": (21.0365, -86.8771, "Cancun"),
    "SJO": (9.9981, -84.2041, "San Jose CR"),
    "LIM": (-12.0219, -77.1143, "Lima"),
    "GRU": (-23.4356, -46.4731, "Sao Paulo"),
    "EZE": (-34.8222, -58.5358, "Buenos Aires"),
    "BOG": (4.7016, -74.1469, "Bogota"),
    "MEX": (19.4363, -99.0721, "Mexico City"),
    "SCL": (-33.3930, -70.7858, "Santiago"),
    "HNL": (21.3187, -157.9225, "Honolulu"),
    "OGG": (20.8986, -156.4305, "Maui"),
    "SJU": (18.4394, -66.0018, "San Juan"),
    "YVR": (49.1947, -123.1792, "Vancouver"),
    "YYZ": (43.6777, -79.6248, "Toronto"),
    "MIA": (25.7959, -80.2870, "Miami"),
    "SFO": (37.6213, -122.3790, "San Francisco"),
    "ORD": (41.9742, -87.9073, "Chicago"),
    "DEN": (39.8561, -104.6737, "Denver"),
    "SEA": (47.4502, -122.3088, "Seattle"),
    "LAS": (36.0840, -115.1537, "Las Vegas"),
    "AUS": (30.1975, -97.6664, "Austin"),
    "BOS": (42.3656, -71.0096, "Boston"),
    "DCA": (38.8512, -77.0402, "Washington DC"),
}


def city(code: str) -> str:
    return AIRPORTS.get(code, (0, 0, code))[2]


def distance_miles(a: str, b: str) -> float | None:
    """Great-circle distance in statute miles, or None if an airport is unknown."""
    if a not in AIRPORTS or b not in AIRPORTS:
        return None
    lat1, lon1, _ = AIRPORTS[a]
    lat2, lon2, _ = AIRPORTS[b]
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    h = math.sin(dphi / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 3958.8 * 2 * math.asin(math.sqrt(h))
