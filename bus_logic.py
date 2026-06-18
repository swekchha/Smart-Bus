import sqlite3
import time
from geopy.distance import geodesic
from geopy.geocoders import Nominatim

# ── Custom error ──────────────────────────────────────────────────────────────

class BusLogicError(Exception):
    pass

# ── Bus stops with real coordinates ──────────────────────────────────────────

BUS_STOPS = {
    "99 Stop":      (37.4893596, -121.9234257),   # Fernald area
    "217 Stop":     (37.4871377, -121.9245286),   # Warren area
    "U Line Stop":  (37.5335061, -121.9654439),   # Bay area
}

SCHOOL_LOCATION = (37.4915, -121.9390)

# ── Geocoding with SQLite cache ───────────────────────────────────────────────

def get_db():
    db = sqlite3.connect('smart_bus.db')
    db.row_factory = sqlite3.Row
    return db

def get_coords(address: str) -> tuple[float, float]:
    """
    Returns (lat, lng) for an address.
    Checks SQLite cache first, then falls back to Nominatim geocoding.
    Raises BusLogicError if geocoding fails.
    """
    address = address.strip()

    # 1. Check cache
    with get_db() as db:
        row = db.execute(
            'SELECT latitude, longitude FROM coords_cache WHERE address=?', (address,)
        ).fetchone()
        if row:
            return (row['latitude'], row['longitude'])

    # 2. Geocode
    geolocator = Nominatim(user_agent="smart-bus-v2", timeout=5)
    time.sleep(1)  # Nominatim rate limit: 1 req/sec
    location = geolocator.geocode(address)

    if not location:
        raise BusLogicError(f"Could not geocode address: '{address}'. Please verify it.")

    lat, lng = location.latitude, location.longitude

    # 3. Store in cache
    with get_db() as db:
        db.execute(
            'INSERT OR REPLACE INTO coords_cache (address, latitude, longitude) VALUES (?,?,?)',
            (address, lat, lng)
        )

    return (lat, lng)

# ── Find nearest bus stop using real coords ───────────────────────────────────

def find_nearest_stop(lat: float, lng: float) -> tuple[str, float]:
    """
    Returns (stop_name, distance_km) of the nearest bus stop to given coordinates.
    Uses geodesic distance instead of string matching.
    """
    if lat == 0.0 and lng == 0.0:
        raise BusLogicError("Invalid coordinates (0, 0) — address may not have geocoded correctly.")

    student_loc = (lat, lng)
    nearest_stop = None
    nearest_dist = float('inf')

    for stop_name, stop_coords in BUS_STOPS.items():
        dist = geodesic(student_loc, stop_coords).km
        if dist < nearest_dist:
            nearest_dist = dist
            nearest_stop = stop_name

    return nearest_stop, round(nearest_dist, 2)

# ── Greedy nearest-neighbor route ─────────────────────────────────────────────

def get_sorted_students(students: list[dict]) -> list[dict]:
    """
    Takes a list of student dicts with 'latitude' and 'longitude' keys.
    Returns them sorted by greedy nearest-neighbor from school.
    Safe with 0 or 1 students.
    """
    if not students:
        return []

    # Validate all students have valid coords
    valid = []
    for s in students:
        try:
            lat = float(s['latitude'])
            lng = float(s['longitude'])
            if lat == 0.0 and lng == 0.0:
                raise BusLogicError(f"Invalid coords for {s['name']}")
            valid.append({**s, 'latitude': lat, 'longitude': lng})
        except (KeyError, ValueError) as e:
            raise BusLogicError(f"Bad student data for {s.get('name', 'unknown')}: {e}")

    sorted_students = []
    visited = set()
    current = SCHOOL_LOCATION

    while len(visited) < len(valid):
        nearest = None
        nearest_dist = float('inf')

        for student in valid:
            if student['name'] in visited:
                continue
            dist = geodesic(current, (student['latitude'], student['longitude'])).km
            if dist < nearest_dist:
                nearest_dist = dist
                nearest = student

        if nearest is None:
            break

        sorted_students.append({**nearest, 'distance_from_prev_km': round(nearest_dist, 2)})
        visited.add(nearest['name'])
        current = (nearest['latitude'], nearest['longitude'])

    return sorted_students

# ── Total route distance ───────────────────────────────────────────────────────

def calculate_route_distance(sorted_students: list[dict]) -> float:
    """Returns total route distance in km from school through all stops and back."""
    if not sorted_students:
        return 0.0

    total = 0.0
    prev = SCHOOL_LOCATION
    for s in sorted_students:
        loc = (s['latitude'], s['longitude'])
        total += geodesic(prev, loc).km
        prev = loc
    total += geodesic(prev, SCHOOL_LOCATION).km  # return to school
    return round(total, 2)
