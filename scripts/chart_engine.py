"""
chart_engine.py — Structured astrological ontology layer.

Sits on top of astro_core. Takes birth data, computes the full Tier 1 perceptual
field: planets, points, aspects, dignities, dispositor chains, interceptions,
stellia, house rulerships. Designed to feed into astrological interpretation
without the model having to guess structural facts.

Tier 1 (always computed by compute_chart):
  • Planets: Sun, Moon, Mercury, Venus, Mars, Jupiter, Saturn, Uranus, Neptune, Pluto, Chiron
  • Points: ASC, MC, IC, DSC, True Node, South Node, Lot of Fortune (day/night formula)
  • Aspects: Ptolemaic 5 (conjunction, sextile, square, trine, opposition)
      Orbs: 7° Sun/Moon/Pluto, 5° others; applying/separating tagged
  • Dignities: domicile, exaltation, detriment, fall, triplicity (Dorothean)
      peregrine flagged
  • Dispositor chain: traditional rulers; full trace + final dispositor if exists
      mutual receptions detected
  • Interceptions: which signs are intercepted, in which houses, which planets caught
  • Stellia: 3+ planets in same sign OR same house
  • House rulerships: traditional ruler of each house cusp

Tier 2 (call compute_tier2_aspects, compute_sect):
  • Quincunx + semisextile aspects (3° / 2° orbs)
  • Sect analysis: diurnal/nocturnal chart, sect light, benefic/malefic of sect

Tier 3 (not built here; use astro_core directly):
  • Asteroids, centaurs, Liliths, fixed stars

Usage:
    from chart_engine import compute_chart, print_chart, compute_tier2_aspects, compute_sect

    # Worked example — the public announcement of the World Wide Web
    # (Tim Berners-Lee's alt.hypertext post, 16:00:12 GMT from its header):
    chart = compute_chart(
        year=1991, month=8, day=6,
        hour=16, minute=0,
        tz_offset=0,
        lat=46.2339, lon=6.0531,
    )
    print_chart(chart)

    t2 = compute_tier2_aspects(chart)
    sect = compute_sect(chart)
"""

import swisseph as swe
import os

# Use the asteroid ephemeris (Chiron etc.) if present; otherwise built-in Moshier.
# Checking for the directory instead of unconditionally setting '' means importing
# this module never clobbers a path the caller already configured.
_EPHE_DIR = '/home/claude/ephe'
if os.path.isdir(_EPHE_DIR) and os.listdir(_EPHE_DIR):
    swe.set_ephe_path(_EPHE_DIR)
else:
    swe.set_ephe_path('')

# ─── CONSTANTS ───────────────────────────────────────────────

SIGNS = [
    'Aries', 'Taurus', 'Gemini', 'Cancer', 'Leo', 'Virgo',
    'Libra', 'Scorpio', 'Sagittarius', 'Capricorn', 'Aquarius', 'Pisces'
]

# Traditional rulerships (used for dispositor chains and house rulerships)
TRADITIONAL_RULERS = {
    'Aries': 'Mars', 'Taurus': 'Venus', 'Gemini': 'Mercury', 'Cancer': 'Moon',
    'Leo': 'Sun', 'Virgo': 'Mercury', 'Libra': 'Venus', 'Scorpio': 'Mars',
    'Sagittarius': 'Jupiter', 'Capricorn': 'Saturn', 'Aquarius': 'Saturn',
    'Pisces': 'Jupiter',
}

# Domicile (traditional), detriment = opposite sign's domicile
DOMICILE = {
    'Sun': ['Leo'], 'Moon': ['Cancer'],
    'Mercury': ['Gemini', 'Virgo'], 'Venus': ['Taurus', 'Libra'],
    'Mars': ['Aries', 'Scorpio'], 'Jupiter': ['Sagittarius', 'Pisces'],
    'Saturn': ['Capricorn', 'Aquarius'],
}
DETRIMENT = {
    'Sun': ['Aquarius'], 'Moon': ['Capricorn'],
    'Mercury': ['Sagittarius', 'Pisces'], 'Venus': ['Aries', 'Scorpio'],
    'Mars': ['Taurus', 'Libra'], 'Jupiter': ['Gemini', 'Virgo'],
    'Saturn': ['Cancer', 'Leo'],
}
EXALTATION = {
    'Sun': 'Aries', 'Moon': 'Taurus', 'Mercury': 'Virgo', 'Venus': 'Pisces',
    'Mars': 'Capricorn', 'Jupiter': 'Cancer', 'Saturn': 'Libra',
}
FALL = {
    'Sun': 'Libra', 'Moon': 'Scorpio', 'Mercury': 'Pisces', 'Venus': 'Virgo',
    'Mars': 'Cancer', 'Jupiter': 'Capricorn', 'Saturn': 'Aries',
}

# Dorothean triplicity rulers: (day ruler, night ruler, participating ruler)
TRIPLICITY = {
    # Fire
    'Aries': ('Sun', 'Jupiter', 'Saturn'),
    'Leo': ('Sun', 'Jupiter', 'Saturn'),
    'Sagittarius': ('Sun', 'Jupiter', 'Saturn'),
    # Earth
    'Taurus': ('Venus', 'Moon', 'Mars'),
    'Virgo': ('Venus', 'Moon', 'Mars'),
    'Capricorn': ('Venus', 'Moon', 'Mars'),
    # Air
    'Gemini': ('Saturn', 'Mercury', 'Jupiter'),
    'Libra': ('Saturn', 'Mercury', 'Jupiter'),
    'Aquarius': ('Saturn', 'Mercury', 'Jupiter'),
    # Water
    'Cancer': ('Venus', 'Mars', 'Moon'),
    'Scorpio': ('Venus', 'Mars', 'Moon'),
    'Pisces': ('Venus', 'Mars', 'Moon'),
}

# Planet IDs
PLANET_IDS = {
    'Sun': 0, 'Moon': 1, 'Mercury': 2, 'Venus': 3, 'Mars': 4,
    'Jupiter': 5, 'Saturn': 6, 'Uranus': 7, 'Neptune': 8, 'Pluto': 9,
    'Chiron': 15,
}

# Planets that participate in dignity/dispositor logic (traditional 7)
TRADITIONAL_PLANETS = ['Sun', 'Moon', 'Mercury', 'Venus', 'Mars', 'Jupiter', 'Saturn']

# Ptolemaic aspects + default orbs (Tier 1)
TIER1_ASPECTS = {
    'conjunction': 0, 'sextile': 60, 'square': 90,
    'trine': 120, 'opposition': 180,
}

# Orb table: key planets get wider orbs
ORB_FOR = {
    'Sun': 7, 'Moon': 7, 'Pluto': 7,
}
DEFAULT_ORB = 5

# Tier 2 aspects
TIER2_ASPECTS = {
    'quincunx': 150, 'semisextile': 30,
}
TIER2_ORBS = {'quincunx': 3, 'semisextile': 2}

FLAG = swe.FLG_MOSEPH | swe.FLG_SPEED


# ─── HELPERS ─────────────────────────────────────────────────

def _format_degree(lon):
    sign_idx = int(lon // 30)
    deg_in_sign = lon - sign_idx * 30
    d = int(deg_in_sign)
    m = int(round((deg_in_sign - d) * 60))
    if m == 60:
        d += 1
        m = 0
    return f"{d}°{m:02d}' {SIGNS[sign_idx]}"


def _sign_of(lon):
    return SIGNS[int(lon // 30) % 12]


def _normalize(angle):
    a = angle % 360
    if a > 180:
        a -= 360
    return a


def _house_of(lon, cusps):
    """Return 1..12 for the house a given longitude falls into, using given cusps."""
    # cusps is a list of 12 cusp longitudes in order
    for i in range(12):
        start = cusps[i]
        end = cusps[(i + 1) % 12]
        # Handle wraparound across 0° Aries
        if start <= end:
            if start <= lon < end:
                return i + 1
        else:
            if lon >= start or lon < end:
                return i + 1
    return None


def _orb_for(planet):
    return ORB_FOR.get(planet, DEFAULT_ORB)


# ─── TIER 1: MAIN CHART ──────────────────────────────────────

def compute_chart(year, month, day, hour, minute, tz_offset, lat, lon,
                  house_system=b'P'):
    """
    Build the full Tier 1 chart.

    hour/minute: LOCAL clock time at birth location
    tz_offset: hours from UTC (negative west); no DST handling — pass the
               actual offset in effect at the moment of birth.
    lat/lon: birth location, decimal degrees, lon negative for W.
    """
    # Convert to UT
    hour_ut = hour + minute / 60 - tz_offset
    jd = swe.julday(year, month, day, hour_ut)

    chart = {
        'meta': {
            'year': year, 'month': month, 'day': day,
            'hour': hour, 'minute': minute, 'tz_offset': tz_offset,
            'lat': lat, 'lon': lon,
            'jd_ut': jd,
            'house_system': house_system.decode() if isinstance(house_system, bytes) else house_system,
        },
        'planets': {},
        'points': {},
        'aspects': [],
        'dignities': {},
        'dispositors': {},
        'interceptions': {},
        'stellia': {},
        'house_rulers': {},
    }

    # Houses and angles
    house_cusps, ascmc = swe.houses(jd, lat, lon, house_system)
    cusps_list = list(house_cusps)
    asc = ascmc[0]
    mc = ascmc[1]
    ic = (mc + 180) % 360
    dsc = (asc + 180) % 360

    # Planet positions
    for name, pid in PLANET_IDS.items():
        try:
            pos = swe.calc_ut(jd, pid, FLAG)[0]
        except swe.Error:
            # Moshier doesn't include asteroids (Chiron). Skip if unavailable.
            continue
        sign = _sign_of(pos[0])
        chart['planets'][name] = {
            'lon': pos[0],
            'speed': pos[3],
            'retrograde': pos[3] < 0,
            'sign': sign,
            'deg_in_sign': pos[0] - int(pos[0] // 30) * 30,
            'formatted': _format_degree(pos[0]),
            'house': _house_of(pos[0], cusps_list),
        }

    # Points: ASC, MC, IC, DSC, True Node, South Node, Lot of Fortune
    node_pos = swe.calc_ut(jd, 11, FLAG)[0]  # True Node
    nn_lon = node_pos[0]
    sn_lon = (nn_lon + 180) % 360

    # Lot of Fortune: day = ASC + Moon - Sun; night = ASC + Sun - Moon
    sun_lon = chart['planets']['Sun']['lon']
    moon_lon = chart['planets']['Moon']['lon']
    # Determine sect: day chart if Sun is above horizon (houses 7-12 if we treat 1st cusp
    # as eastern horizon... actually: day chart = Sun in houses 7,8,9,10,11,12)
    sun_house = chart['planets']['Sun']['house']
    is_day = sun_house is not None and sun_house >= 7
    if is_day:
        fortune = (asc + moon_lon - sun_lon) % 360
        fortune_formula = 'day: ASC + Moon - Sun'
    else:
        fortune = (asc + sun_lon - moon_lon) % 360
        fortune_formula = 'night: ASC + Sun - Moon'

    def _point(lon_val):
        return {
            'lon': lon_val,
            'sign': _sign_of(lon_val),
            'formatted': _format_degree(lon_val),
            'house': _house_of(lon_val, cusps_list),
        }

    chart['points']['ASC'] = _point(asc)
    chart['points']['MC'] = _point(mc)
    chart['points']['IC'] = _point(ic)
    chart['points']['DSC'] = _point(dsc)
    chart['points']['North Node'] = _point(nn_lon)
    chart['points']['South Node'] = _point(sn_lon)
    chart['points']['Lot of Fortune'] = _point(fortune)
    chart['points']['Lot of Fortune']['formula'] = fortune_formula

    chart['meta']['sect'] = 'day' if is_day else 'night'
    chart['meta']['house_cusps'] = [
        {'house': i + 1, 'lon': cusps_list[i], 'formatted': _format_degree(cusps_list[i])}
        for i in range(12)
    ]

    # Aspects (Tier 1, Ptolemaic 5, between all planets actually computed)
    planet_names = [p for p in PLANET_IDS if p in chart['planets']]
    for i in range(len(planet_names)):
        for j in range(i + 1, len(planet_names)):
            p1, p2 = planet_names[i], planet_names[j]
            lon1 = chart['planets'][p1]['lon']
            lon2 = chart['planets'][p2]['lon']
            spd1 = chart['planets'][p1]['speed']
            spd2 = chart['planets'][p2]['speed']

            sep = abs(_normalize(lon1 - lon2))
            # Pick widest orb of either participant
            orb_limit = max(_orb_for(p1), _orb_for(p2))

            for asp_name, asp_exact in TIER1_ASPECTS.items():
                diff = abs(sep - asp_exact)
                if diff <= orb_limit:
                    # Applying or separating?
                    # Approximate: compute sep at jd and jd+0.01 days, see which way orb moves
                    pos1_future = swe.calc_ut(jd + 0.01, PLANET_IDS[p1], FLAG)[0][0]
                    pos2_future = swe.calc_ut(jd + 0.01, PLANET_IDS[p2], FLAG)[0][0]
                    sep_future = abs(_normalize(pos1_future - pos2_future))
                    diff_future = abs(sep_future - asp_exact)
                    applying = diff_future < diff

                    chart['aspects'].append({
                        'planet1': p1,
                        'planet2': p2,
                        'aspect': asp_name,
                        'exact': asp_exact,
                        'orb': round(diff, 3),
                        'applying': applying,
                    })

    # Sort aspects by orb, tightest first
    chart['aspects'].sort(key=lambda a: a['orb'])

    # Dignities (traditional 7 planets)
    for planet in TRADITIONAL_PLANETS:
        sign = chart['planets'][planet]['sign']
        dignity_tags = []

        if sign in DOMICILE.get(planet, []):
            dignity_tags.append('domicile')
        if sign in DETRIMENT.get(planet, []):
            dignity_tags.append('detriment')
        if sign == EXALTATION.get(planet):
            dignity_tags.append('exaltation')
        if sign == FALL.get(planet):
            dignity_tags.append('fall')

        # Triplicity (Dorothean): ruler depends on sect
        trip = TRIPLICITY[sign]
        day_ruler, night_ruler, part_ruler = trip
        relevant_ruler = day_ruler if is_day else night_ruler
        if planet == relevant_ruler:
            dignity_tags.append('triplicity_primary')
        elif planet == part_ruler:
            dignity_tags.append('triplicity_participating')
        elif planet == (night_ruler if is_day else day_ruler):
            dignity_tags.append('triplicity_secondary')

        if not dignity_tags:
            dignity_tags.append('peregrine')

        chart['dignities'][planet] = dignity_tags

    # Dispositor chains (traditional rulers; trace each planet → its sign's ruler)
    def _chase(planet, visited=None):
        if visited is None:
            visited = []
        if planet in visited:
            # Loop detected — mutual reception or longer cycle
            loop_start = visited.index(planet)
            return visited[loop_start:], True  # chain, is_loop
        visited.append(planet)
        sign = chart['planets'][planet]['sign']
        ruler = TRADITIONAL_RULERS[sign]
        if ruler == planet:
            # Self-ruled — terminal
            return visited, False
        return _chase(ruler, visited)

    for planet in TRADITIONAL_PLANETS:
        chain, is_loop = _chase(planet)
        final = chain[-1] if not is_loop else None
        chart['dispositors'][planet] = {
            'chain': chain,
            'is_loop': is_loop,
            'final_dispositor': final,
            'loop_members': chain if is_loop else None,
        }

    # Mutual receptions (two planets each in the other's domicile)
    receptions = []
    for i, p1 in enumerate(TRADITIONAL_PLANETS):
        for p2 in TRADITIONAL_PLANETS[i + 1:]:
            s1 = chart['planets'][p1]['sign']
            s2 = chart['planets'][p2]['sign']
            if TRADITIONAL_RULERS[s1] == p2 and TRADITIONAL_RULERS[s2] == p1:
                receptions.append((p1, p2))
    chart['mutual_receptions'] = receptions

    # Interceptions: signs fully contained inside a house (house spans >30°)
    interceptions = {}
    for h_idx in range(12):
        cusp_start = cusps_list[h_idx]
        cusp_end = cusps_list[(h_idx + 1) % 12]
        # House span (handle wrap)
        span = (cusp_end - cusp_start) % 360
        if span > 30:
            # Find intercepted signs: signs whose entire 30° arc is inside this house
            for s_idx in range(12):
                sign_start = s_idx * 30
                sign_end = (s_idx + 1) * 30
                # Check if both endpoints fall inside house
                def in_house(lon):
                    if cusp_start <= cusp_end:
                        return cusp_start <= lon < cusp_end
                    return lon >= cusp_start or lon < cusp_end
                if in_house(sign_start) and in_house(sign_end - 0.0001):
                    # Sign is intercepted in this house
                    trapped = [
                        p for p, d in chart['planets'].items()
                        if d['sign'] == SIGNS[s_idx]
                    ]
                    interceptions[SIGNS[s_idx]] = {
                        'house': h_idx + 1,
                        'planets_caught': trapped,
                    }
    chart['interceptions'] = interceptions

    # Stellia: 3+ planets in same sign OR same house
    sign_counts = {}
    house_counts = {}
    for p, d in chart['planets'].items():
        sign_counts.setdefault(d['sign'], []).append(p)
        if d['house'] is not None:
            house_counts.setdefault(d['house'], []).append(p)

    chart['stellia']['by_sign'] = {
        s: planets for s, planets in sign_counts.items() if len(planets) >= 3
    }
    chart['stellia']['by_house'] = {
        h: planets for h, planets in house_counts.items() if len(planets) >= 3
    }

    # House rulers: traditional ruler of each house's cusp sign
    for i in range(12):
        cusp_lon = cusps_list[i]
        cusp_sign = _sign_of(cusp_lon)
        ruler = TRADITIONAL_RULERS[cusp_sign]
        ruler_data = chart['planets'].get(ruler, {})
        chart['house_rulers'][i + 1] = {
            'cusp_sign': cusp_sign,
            'ruler': ruler,
            'ruler_sign': ruler_data.get('sign'),
            'ruler_house': ruler_data.get('house'),
        }

    return chart


# ─── TIER 2 ──────────────────────────────────────────────────

def compute_tier2_aspects(chart):
    """Quincunx + semisextile between all planets."""
    results = []
    planet_names = [p for p in PLANET_IDS if p in chart['planets']]
    for i in range(len(planet_names)):
        for j in range(i + 1, len(planet_names)):
            p1, p2 = planet_names[i], planet_names[j]
            lon1 = chart['planets'][p1]['lon']
            lon2 = chart['planets'][p2]['lon']
            sep = abs(_normalize(lon1 - lon2))
            for asp_name, asp_exact in TIER2_ASPECTS.items():
                orb_limit = TIER2_ORBS[asp_name]
                diff = abs(sep - asp_exact)
                if diff <= orb_limit:
                    results.append({
                        'planet1': p1, 'planet2': p2,
                        'aspect': asp_name,
                        'exact': asp_exact,
                        'orb': round(diff, 3),
                    })
    results.sort(key=lambda a: a['orb'])
    return results


def compute_sect(chart):
    """Full sect analysis: sect light, benefic/malefic of sect."""
    is_day = chart['meta']['sect'] == 'day'
    return {
        'sect': 'day' if is_day else 'night',
        'sect_light': 'Sun' if is_day else 'Moon',
        'benefic_of_sect': 'Jupiter' if is_day else 'Venus',
        'benefic_contrary_to_sect': 'Venus' if is_day else 'Jupiter',
        'malefic_of_sect': 'Saturn' if is_day else 'Mars',
        'malefic_contrary_to_sect': 'Mars' if is_day else 'Saturn',
    }


# ─── PRETTY PRINT ────────────────────────────────────────────

def print_chart(chart):
    m = chart['meta']
    print("=" * 64)
    print(f"  Chart for {m['year']}-{m['month']:02d}-{m['day']:02d} "
          f"{m['hour']:02d}:{m['minute']:02d} (tz {m['tz_offset']:+.1f})")
    print(f"  Location: {m['lat']:.4f}, {m['lon']:.4f}")
    print(f"  House system: {m['house_system']}   Sect: {m['sect']}")
    print("=" * 64)

    print("\n  PLANETS")
    print("  " + "-" * 60)
    for name, d in chart['planets'].items():
        rx = ' Rx' if d['retrograde'] else '   '
        dignities = chart['dignities'].get(name, [])
        dig_str = f" [{', '.join(dignities)}]" if dignities else ''
        print(f"  {name:10s}  {d['formatted']:20s}{rx}  house {d['house']}{dig_str}")

    print("\n  POINTS")
    print("  " + "-" * 60)
    for name, d in chart['points'].items():
        extra = f"  ({d.get('formula')})" if 'formula' in d else ''
        print(f"  {name:14s} {d['formatted']:20s}  house {d['house']}{extra}")

    print("\n  ASPECTS (Ptolemaic 5, tightest first)")
    print("  " + "-" * 60)
    for a in chart['aspects']:
        arrow = '→' if a['applying'] else '←'
        print(f"  {a['planet1']:8s} {arrow} {a['planet2']:8s}  "
              f"{a['aspect']:12s} orb {a['orb']:.2f}°")

    if chart['mutual_receptions']:
        print("\n  MUTUAL RECEPTIONS")
        print("  " + "-" * 60)
        for p1, p2 in chart['mutual_receptions']:
            print(f"  {p1} ↔ {p2}")

    print("\n  DISPOSITORS")
    print("  " + "-" * 60)
    for p, d in chart['dispositors'].items():
        arrow = ' → '.join(d['chain'])
        tag = ' [LOOP]' if d['is_loop'] else f"  final: {d['final_dispositor']}"
        print(f"  {p:10s}  {arrow}{tag}")

    if chart['interceptions']:
        print("\n  INTERCEPTIONS")
        print("  " + "-" * 60)
        for sign, data in chart['interceptions'].items():
            caught = ', '.join(data['planets_caught']) if data['planets_caught'] else '(empty)'
            print(f"  {sign} in house {data['house']} — caught: {caught}")

    if chart['stellia']['by_sign'] or chart['stellia']['by_house']:
        print("\n  STELLIA")
        print("  " + "-" * 60)
        for sign, planets in chart['stellia']['by_sign'].items():
            print(f"  in {sign}: {', '.join(planets)}")
        for house, planets in chart['stellia']['by_house'].items():
            print(f"  in house {house}: {', '.join(planets)}")

    print("\n  HOUSE RULERS")
    print("  " + "-" * 60)
    for h, d in chart['house_rulers'].items():
        print(f"  House {h:2d} ({d['cusp_sign']}) → {d['ruler']} "
              f"in {d['ruler_sign']} (house {d['ruler_house']})")

    print()
