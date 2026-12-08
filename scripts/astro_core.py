"""
astro_core.py — Swiss Ephemeris helper library for the ephemeris skill.

Read this file when the skill triggers. It contains tested, reusable functions
for all standard astrological computations. Install pyswisseph first:
    pip install --use-pep517 pyswisseph --break-system-packages -q

Usage:
    import swisseph as swe
    # Set the ephemeris path ONCE, after all imports. If the asteroid file
    # (Chiron) is downloaded, point at its directory; otherwise '' = Moshier.
    swe.set_ephe_path('/home/claude/ephe')  # or '' if no asteroid files
    
    # Then use functions from this file directly or as reference.
    # All functions expect Julian Day (UT) for time arguments.
    # Use swe.julday(year, month, day, hour_ut) to convert.
"""

import swisseph as swe
from datetime import datetime, timezone, timedelta

# ─── CONSTANTS ───────────────────────────────────────────────

SIGNS = [
    'Aries', 'Taurus', 'Gemini', 'Cancer', 'Leo', 'Virgo',
    'Libra', 'Scorpio', 'Sagittarius', 'Capricorn', 'Aquarius', 'Pisces'
]

PLANETS = {
    'Sun': 0, 'Moon': 1, 'Mercury': 2, 'Venus': 3, 'Mars': 4,
    'Jupiter': 5, 'Saturn': 6, 'Uranus': 7, 'Neptune': 8, 'Pluto': 9,
    'True Node': 11, 'Mean Node': 10, 'Chiron': 15,
}

ASPECTS = {
    'conjunction': 0, 'semisextile': 30, 'sextile': 60,
    'square': 90, 'trine': 120, 'quincunx': 150, 'opposition': 180,
    'semisquare': 45, 'sesquiquadrate': 135,
}

DEFAULT_ORBS = {
    'conjunction': 8, 'opposition': 8, 'trine': 8, 'square': 7,
    'sextile': 6, 'quincunx': 3, 'semisextile': 2,
    'semisquare': 2, 'sesquiquadrate': 2,
}

# ─── BASIC FUNCTIONS ─────────────────────────────────────────

def get_position(jd, planet_id):
    """
    Get planet position at Julian Day.
    Returns dict with lon, lat, dist, speed, sign, degree_in_sign, retrograde.
    """
    pos = swe.calc_ut(jd, planet_id)[0]
    sign_idx = int(pos[0] // 30)
    deg_in_sign = pos[0] - sign_idx * 30
    return {
        'lon': pos[0],
        'lat': pos[1],
        'dist': pos[2],
        'speed': pos[3],
        'sign': SIGNS[sign_idx],
        'sign_idx': sign_idx,
        'deg_in_sign': deg_in_sign,
        'retrograde': pos[3] < 0,
        'formatted': format_degree(pos[0]),
    }


def format_degree(lon):
    """Format ecliptic longitude as '24°18' Libra Rx' style string."""
    sign_idx = int(lon // 30)
    deg_in_sign = lon - sign_idx * 30
    degrees = int(deg_in_sign)
    minutes = int((deg_in_sign - degrees) * 60)
    return f"{degrees}°{minutes:02d}' {SIGNS[sign_idx]}"


def jd_to_utc(jd):
    """Convert Julian Day (UT) to a timezone-aware UTC datetime."""
    y, m, d, h = swe.revjul(jd)
    # Round to the nearest second so 21:30:00 doesn't print as 21:29:59.
    return datetime(y, m, d, tzinfo=timezone.utc) + timedelta(seconds=round(h * 3600))


def jd_to_datetime(jd, tz_offset=0):
    """
    Convert Julian Day to a readable datetime string at a FIXED offset (hours).
    Rolls the date correctly across midnight. A fixed offset is wrong half the
    year anywhere with daylight saving; for real local time use jd_to_local.
    """
    dt = jd_to_utc(jd) + timedelta(hours=tz_offset)
    return dt.strftime('%Y-%m-%d %H:%M:%S')


def jd_to_local(jd, tz_name):
    """
    Convert JD to local time in an IANA zone ('America/Toronto',
    'Europe/London', ...), daylight saving applied. Returns a datetime.
    """
    from zoneinfo import ZoneInfo
    return jd_to_utc(jd).astimezone(ZoneInfo(tz_name))


def jd_to_datetime_et(jd):
    """Convert JD to US/Canadian Eastern time string, EDT/EST correctly applied."""
    return jd_to_local(jd, 'America/New_York').strftime('%Y-%m-%d %I:%M %p %Z')


# ─── DEGREE CROSSING FINDER ─────────────────────────────────

def find_crossings(planet_id, target_deg, start_jd, end_jd, step=1.0):
    """
    Find all times a planet crosses a specific ecliptic degree.
    Returns list of dicts: {jd, date_ut, speed, direction}.
    Handles retrograde passes (will return multiple crossings).
    """
    crossings = []
    jd = start_jd
    prev_pos = swe.calc_ut(jd, planet_id)[0][0]

    while jd < end_jd:
        jd += step
        curr_pos = swe.calc_ut(jd, planet_id)[0][0]

        prev_diff = normalize_angle(prev_pos - target_deg)
        curr_diff = normalize_angle(curr_pos - target_deg)

        if prev_diff * curr_diff < 0 and abs(prev_diff) < 10 and abs(curr_diff) < 10:
            exact_jd = bisect_crossing(planet_id, target_deg, jd - step, jd)
            exact_pos = swe.calc_ut(exact_jd, planet_id)[0]
            crossings.append({
                'jd': exact_jd,
                'date_ut': jd_to_datetime(exact_jd),
                'speed': exact_pos[3],
                'direction': 'direct' if exact_pos[3] > 0 else 'retrograde',
            })

        prev_pos = curr_pos

    return crossings


def bisect_crossing(planet_id, target_deg, lo_jd, hi_jd, iterations=50):
    """Bisect to find exact JD when planet crosses target degree."""
    prev_diff = normalize_angle(swe.calc_ut(lo_jd, planet_id)[0][0] - target_deg)
    for _ in range(iterations):
        mid = (lo_jd + hi_jd) / 2
        mid_diff = normalize_angle(swe.calc_ut(mid, planet_id)[0][0] - target_deg)
        if mid_diff * prev_diff > 0:
            lo_jd = mid
        else:
            hi_jd = mid
    return (lo_jd + hi_jd) / 2


def normalize_angle(a):
    """Normalize angle difference to [-180, 180]."""
    a = a % 360
    if a > 180:
        a -= 360
    return a


# ─── STATION FINDER ──────────────────────────────────────────

def find_stations(planet_id, start_jd, end_jd, step=1.0):
    """
    Find all retrograde and direct stations for a planet.
    Returns list of dicts: {jd, date_ut, type, position}.
    """
    stations = []
    jd = start_jd
    prev = swe.calc_ut(jd, planet_id)[0]

    while jd < end_jd:
        jd += step
        curr = swe.calc_ut(jd, planet_id)[0]

        if prev[3] * curr[3] < 0:  # speed changed sign
            # Bisect
            lo, hi = jd - step, jd
            for _ in range(50):
                mid = (lo + hi) / 2
                mid_pos = swe.calc_ut(mid, planet_id)[0]
                if mid_pos[3] * prev[3] > 0:
                    lo = mid
                else:
                    hi = mid
            exact_jd = (lo + hi) / 2
            exact_pos = swe.calc_ut(exact_jd, planet_id)[0]
            station_type = 'retrograde' if curr[3] < 0 else 'direct'
            stations.append({
                'jd': exact_jd,
                'date_ut': jd_to_datetime(exact_jd),
                'type': f'station {station_type}',
                'position': format_degree(exact_pos[0]),
                'lon': exact_pos[0],
            })

        prev = curr

    return stations


# ─── ASPECT FINDER ───────────────────────────────────────────

def find_aspects_between(pos1, pos2, orbs=None):
    """
    Given two ecliptic longitudes, find any aspects within orb.
    Returns list of dicts: {aspect, exact_angle, orb, applying}.
    """
    if orbs is None:
        orbs = DEFAULT_ORBS
    
    sep = normalize_angle(pos1 - pos2)
    abs_sep = abs(sep)
    results = []

    for name, exact in ASPECTS.items():
        orb = orbs.get(name, 2)
        diff = abs(abs_sep - exact)
        if diff <= orb:
            results.append({
                'aspect': name,
                'exact_angle': exact,
                'orb': round(diff, 2),
                'separation': round(abs_sep, 2),
            })

    return results


def natal_aspects(jd, planet_ids=None):
    """
    Compute all natal aspects between planets at a given JD.
    Returns list of aspect dicts including planet names.
    """
    if planet_ids is None:
        planet_ids = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 15]  # Sun through Pluto + Chiron
    
    names = {v: k for k, v in PLANETS.items()}
    positions = {}
    for pid in planet_ids:
        pos = swe.calc_ut(jd, pid)[0]
        positions[pid] = pos[0]
    
    results = []
    pids = list(positions.keys())
    for i in range(len(pids)):
        for j in range(i + 1, len(pids)):
            aspects = find_aspects_between(positions[pids[i]], positions[pids[j]])
            for asp in aspects:
                asp['planet1'] = names.get(pids[i], str(pids[i]))
                asp['planet2'] = names.get(pids[j], str(pids[j]))
                results.append(asp)
    
    return results


# ─── SYNASTRY ────────────────────────────────────────────────

def synastry_aspects(jd1, jd2, planet_ids=None):
    """
    Compute all interaspects between two charts.
    Returns list of aspect dicts with planet names from each chart.
    """
    if planet_ids is None:
        planet_ids = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 15]

    names = {v: k for k, v in PLANETS.items()}
    pos1 = {}
    for pid in planet_ids:
        try:
            pos1[pid] = swe.calc_ut(jd1, pid)[0][0]
        except Exception:
            pass
    pos2 = {}
    for pid in planet_ids:
        try:
            pos2[pid] = swe.calc_ut(jd2, pid)[0][0]
        except Exception:
            pass

    results = []
    for p1, lon1 in pos1.items():
        for p2, lon2 in pos2.items():
            aspects = find_aspects_between(lon1, lon2)
            for asp in aspects:
                asp['person1_planet'] = names.get(p1, str(p1))
                asp['person2_planet'] = names.get(p2, str(p2))
                results.append(asp)

    return results


# ─── LUNAR FUNCTIONS ─────────────────────────────────────────

def moon_phase(jd):
    """
    Return current lunar phase angle and name.
    Phase = Moon longitude - Sun longitude (0-360).
    """
    sun = swe.calc_ut(jd, 0)[0][0]
    moon = swe.calc_ut(jd, 1)[0][0]
    phase_angle = (moon - sun) % 360

    if phase_angle < 45:
        name = 'New Moon'
    elif phase_angle < 90:
        name = 'Waxing Crescent'
    elif phase_angle < 135:
        name = 'First Quarter'
    elif phase_angle < 180:
        name = 'Waxing Gibbous'
    elif phase_angle < 225:
        name = 'Full Moon'
    elif phase_angle < 270:
        name = 'Waning Gibbous'
    elif phase_angle < 315:
        name = 'Last Quarter'
    else:
        name = 'Waning Crescent'

    return {'angle': phase_angle, 'name': name}


def find_lunar_phases(start_jd, end_jd, phase_target=0):
    """
    Find exact times of a specific lunar phase.
    phase_target: 0 = New Moon, 180 = Full Moon, 90 = First Quarter, 270 = Last Quarter.
    """
    results = []
    jd = start_jd
    step = 1.0

    def phase_diff(jd):
        sun = swe.calc_ut(jd, 0)[0][0]
        moon = swe.calc_ut(jd, 1)[0][0]
        return normalize_angle((moon - sun) - phase_target)

    prev_diff = phase_diff(jd)

    while jd < end_jd:
        jd += step
        curr_diff = phase_diff(jd)

        if prev_diff * curr_diff < 0 and abs(prev_diff) < 90:
            # Bisect
            lo, hi = jd - step, jd
            for _ in range(50):
                mid = (lo + hi) / 2
                if phase_diff(mid) * prev_diff > 0:
                    lo = mid
                else:
                    hi = mid
            exact_jd = (lo + hi) / 2
            moon_pos = swe.calc_ut(exact_jd, 1)[0]
            results.append({
                'jd': exact_jd,
                'date_ut': jd_to_datetime(exact_jd),
                'moon_position': format_degree(moon_pos[0]),
                'moon_lon': moon_pos[0],
            })

        prev_diff = curr_diff

    return results


def void_of_course_moon(jd):
    """
    Determine if the Moon is void of course at a given JD.
    Returns dict with: is_void, last_aspect, void_until (next sign ingress).
    
    NOTE: This is computationally expensive. It finds when the Moon 
    next changes sign, then walks backward to find the last major aspect.
    """
    moon = swe.calc_ut(jd, 1)[0]
    current_sign = int(moon[0] // 30)
    next_sign_boundary = (current_sign + 1) * 30

    # Find when Moon enters next sign
    ingress_jd = bisect_crossing(1, next_sign_boundary, jd, jd + 3)

    # Walk backward from ingress to find last major aspect
    major_aspect_angles = [0, 60, 90, 120, 180]
    other_planets = [0, 2, 3, 4, 5, 6, 7, 8, 9]  # Sun + Mercury through Pluto

    last_aspect_jd = None
    check_jd = ingress_jd
    step = 0.04167  # ~1 hour

    while check_jd > jd - 3:  # Don't look back more than 3 days
        check_jd -= step
        moon_pos = swe.calc_ut(check_jd, 1)[0][0]

        for pid in other_planets:
            planet_pos = swe.calc_ut(check_jd, pid)[0][0]
            sep = abs(normalize_angle(moon_pos - planet_pos))
            for angle in major_aspect_angles:
                if abs(sep - angle) < 1.0:  # Within 1° of exact
                    if last_aspect_jd is None or check_jd > last_aspect_jd:
                        last_aspect_jd = check_jd

        check_jd -= step

    is_void = last_aspect_jd is not None and jd > last_aspect_jd

    return {
        'is_void': is_void,
        'void_until': jd_to_datetime(ingress_jd),
        'void_until_jd': ingress_jd,
        'next_sign': SIGNS[(current_sign + 1) % 12],
        'last_aspect_jd': last_aspect_jd,
    }


# ─── HOUSES ──────────────────────────────────────────────────

def compute_houses(jd, lat, lon, system=b'P'):
    """
    Compute house cusps and angles.
    system: b'P' = Placidus (the default here), b'W' = Whole Sign, etc.
    Returns dict with cusps (1-12), asc, mc, and sign for each.
    """
    houses, ascmc = swe.houses(jd, lat, lon, system)
    result = {
        'cusps': {},
        'asc': format_degree(ascmc[0]),
        'asc_lon': ascmc[0],
        'mc': format_degree(ascmc[1]),
        'mc_lon': ascmc[1],
    }
    for i in range(12):
        result['cusps'][i + 1] = {
            'lon': houses[i],
            'formatted': format_degree(houses[i]),
        }
    return result


# ─── SOLAR RETURN ────────────────────────────────────────────

def solar_return(natal_jd, year):
    """
    Find the exact moment of solar return for a given year.
    Returns the JD when transiting Sun reaches natal Sun degree.
    """
    natal_sun = swe.calc_ut(natal_jd, 0)[0][0]
    # Start searching from ~March of the return year
    start = swe.julday(year, 1, 1, 0.0)
    end = swe.julday(year, 12, 31, 0.0)
    crossings = find_crossings(0, natal_sun, start, end, step=1.0)
    if crossings:
        return crossings[0]  # Should be exactly one per year
    return None


# ─── SECONDARY PROGRESSIONS ─────────────────────────────────

def progressed_position(natal_jd, target_date_jd, planet_id):
    """
    Secondary progressed position: 1 day after birth = 1 year of life.
    target_date_jd: the date you want the progression for.
    """
    years_elapsed = (target_date_jd - natal_jd) / 365.25
    progressed_jd = natal_jd + years_elapsed  # 1 day per year
    return get_position(progressed_jd, planet_id)


# ─── TRANSIT SEARCH ──────────────────────────────────────────

def find_transit_to_natal(transit_planet, natal_degree, aspect_angle,
                          start_jd, end_jd):
    """
    Find when a transiting planet makes an exact aspect to a natal point.
    Returns all exact hits (usually 3 for outer planets: direct, rx, direct).
    """
    target = (natal_degree + aspect_angle) % 360
    return find_crossings(transit_planet, target, start_jd, end_jd)


# ─── FULL CHART SNAPSHOT ────────────────────────────────────

def chart_snapshot(jd, lat=None, lon=None, house_system=b'P'):
    """
    Full chart: all planet positions + houses (if lat/lon given) + lunar phase.
    Returns a comprehensive dict.
    """
    snapshot = {'planets': {}, 'phase': moon_phase(jd)}
    
    for name, pid in PLANETS.items():
        if name in ('True Node', 'Mean Node'):
            # Only include Mean Node by default
            if name == 'True Node':
                continue
        try:
            snapshot['planets'][name] = get_position(jd, pid)
        except Exception:
            pass  # Some bodies may not be available

    if lat is not None and lon is not None:
        snapshot['houses'] = compute_houses(jd, lat, lon, house_system)

    return snapshot


def print_chart(snapshot):
    """Pretty-print a chart snapshot."""
    print("\n  PLANET POSITIONS")
    print("  " + "-" * 50)
    for name, pos in snapshot['planets'].items():
        rx = " Rx" if pos['retrograde'] else ""
        print(f"  {name:12s}  {pos['formatted']}{rx}  (speed: {pos['speed']:+.5f}°/day)")
    
    if 'houses' in snapshot:
        print(f"\n  ASC: {snapshot['houses']['asc']}")
        print(f"  MC:  {snapshot['houses']['mc']}")
        print("  HOUSE CUSPS")
        print("  " + "-" * 50)
        for h, data in snapshot['houses']['cusps'].items():
            print(f"  House {h:2d}: {data['formatted']}")
    
    print(f"\n  Lunar Phase: {snapshot['phase']['name']} ({snapshot['phase']['angle']:.1f}°)")
