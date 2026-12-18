"""Toolkit-independent chart dominance, prevalence, and house calculations."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ephemeraldaddy.core.chart import Chart
from ephemeraldaddy.core.chart import chart_uses_houses
from ephemeraldaddy.core.lilith_mode import lilith_is_eligible, resolve_lilith_mode
from ephemeraldaddy.core.dominance import (
    dominant_element_labels_from_weights,
    dominant_mode_labels_from_weights,
    top_element_labels_from_weights,
)
from ephemeraldaddy.core.interpretations import (
    ANGLE_POINTS,
    ASPECT_SCORE_MULTIPLIERS,
    ASPECT_SCORE_WEIGHTS,
    CHART_RULER_BONUS,
    DISPOSITOR_PLANET_ATTENUATION,
    DISPOSITOR_SIGN_ATTENUATION,
    DISPOSITOR_MAX_DEPTH,
    DETRIMENT_WEIGHT,
    EXALTATION_WEIGHT,
    FALL_WEIGHT,
    HOUSE_WEIGHTS,
    HOUSE_CUSP_BLEND_DEGREES,
    MODES,
    NAKSHATRA_PLANET_COLOR,
    NATAL_WEIGHT,
    NATURAL_HOUSE_PLANET_BONUS,
    NATURAL_HOUSE_PLANETS,
    NATURAL_HOUSE_SIGN_BONUS,
    NATURAL_HOUSE_SIGNS,
    PLANET_DETRIMENT,
    PLANET_EXALTATION,
    PLANET_FALL,
    PLANET_ORDER,
    PLANET_RULERSHIP,
    RULERSHIP_WEIGHT,
    TIGHT_ASPECT_INTENSITY_MAX,
    TIGHT_ASPECT_INTENSITY_MIN,
    TIGHT_ASPECT_ORB_DEGREES,
    SIGN_GENDERS,
    SIGN_ELEMENTS,
    ZODIAC_NAMES,
    aspect_orb_allowance,
    normalize_body_name,
)
from ephemeraldaddy.core.sidereal import NAKSHATRA_NAMES, nakshatra_position_for_chart
from ephemeraldaddy.core.astrology import sign_for_longitude
from ephemeraldaddy.analysis.body_dynamics_reworked import (
    BODY_PAIR_DYNAMICS,
    PAIR_TYPE_DISTRIBUTION,
    calculate_planet_condition_weights,
    calculate_planet_dynamics_scores,
    normalize_body_pair,
)


def get_chart_nakshatra(chart: object, body: str, lon: float | None = None) -> str:
    """Return a placement's nakshatra using the chart's coordinate context."""
    return nakshatra_position_for_chart(chart, body, lon).name


HOUSE_PREVALENCE_EXCLUDED_POSITIONS = frozenset(ANGLE_POINTS)

PLANET_DYNAMICS_METRICS = (
    "antagonizing",
    "enabling",
    "escalating",
)
BODY_DYNAMICS_LABELS = ("enabler", "antagonizer", "escalating enabler", "escalating antagonizer")
def classify_body_dynamics(body_scores: dict[str, float] | None) -> str:
    """Classify a body's dynamics balance for reuse across UI/features."""
    scores = body_scores or {}
    enabling = float(scores.get("enabling", 0.0))
    antagonizing = float(scores.get("antagonizing", 0.0))
    escalating = float(scores.get("escalating", 0.0))
    if escalating > enabling and escalating > antagonizing:
        return "escalating enabler" if enabling >= antagonizing else "escalating antagonizer"
    if enabling > antagonizing:
        return "enabler"
    if antagonizing > enabling:
        return "antagonizer"
    return "enabler"


def house_membership_weights(
    cusps: list[float] | None,
    lon: float,
    blend_degrees: float = HOUSE_CUSP_BLEND_DEGREES,
) -> dict[int, float]:
    primary_house = house_for_longitude(cusps, lon)
    if primary_house is None:
        return {}

    if not cusps or blend_degrees <= 0:
        return {primary_house: 1.0}

    lon_norm = lon % 360.0
    index = primary_house - 1
    start = cusps[index] % 360.0
    end = cusps[(index + 1) % 12] % 360.0
    if end <= start:
        end += 360.0
    check_lon = lon_norm
    if check_lon < start:
        check_lon += 360.0

    dist_to_start = check_lon - start
    dist_to_end = end - check_lon

    weights = {primary_house: 1.0}
    prev_house = 12 if primary_house == 1 else primary_house - 1
    next_house = 1 if primary_house == 12 else primary_house + 1

    if dist_to_start < blend_degrees:
        share_prev = max(0.0, (blend_degrees - dist_to_start) / blend_degrees) * 0.5
        weights[primary_house] -= share_prev
        weights[prev_house] = weights.get(prev_house, 0.0) + share_prev

    if dist_to_end < blend_degrees:
        share_next = max(0.0, (blend_degrees - dist_to_end) / blend_degrees) * 0.5
        weights[primary_house] -= share_next
        weights[next_house] = weights.get(next_house, 0.0) + share_next

    total = sum(weights.values())
    if total <= 0:
        return {primary_house: 1.0}
    return {house: value / total for house, value in weights.items() if value > 0}


def _sign_rulers(sign: str) -> list[str]:
    return [planet for planet, signs in PLANET_RULERSHIP.items() if sign in signs]


def _sign_house_rulership_bonus(
    chart: Chart,
    sign: str,
    house_num: int | None,
    houses: list[float] | None,
    recursion_depth: int = 1,
    _visited_signs: set[str] | None = None,
) -> dict[str, float]:
    if house_num is None:
        return {}

    visited_signs = set(_visited_signs or ())
    if sign in visited_signs:
        return {}
    visited_signs.add(sign)

    bonuses: dict[str, float] = {name: 0.0 for name in ZODIAC_NAMES}
    if NATURAL_HOUSE_SIGNS.get(house_num) == sign:
        bonuses[sign] += NATURAL_HOUSE_SIGN_BONUS

    natural_house_planet = NATURAL_HOUSE_PLANETS.get(house_num)
    if natural_house_planet and natural_house_planet in _sign_rulers(sign):
        bonuses[sign] += NATURAL_HOUSE_PLANET_BONUS

    if recursion_depth <= 0 or not natural_house_planet:
        return bonuses

    ruler_lon = chart.positions.get(natural_house_planet)
    if ruler_lon is None:
        return bonuses

    recursive_sign = sign_for_longitude(ruler_lon)
    recursive_house_num = house_for_longitude(houses, ruler_lon)
    nested_bonuses = _sign_house_rulership_bonus(
        chart,
        recursive_sign,
        recursive_house_num,
        houses,
        recursion_depth=recursion_depth - 1,
        _visited_signs=visited_signs,
    )
    for sign_name, bonus in nested_bonuses.items():
        bonuses[sign_name] += bonus

    return bonuses


def _aspect_orb_factor(aspect: dict) -> float:
    p1 = normalize_body_name(str(aspect.get("p1", "")))
    p2 = normalize_body_name(str(aspect.get("p2", "")))
    allowance = aspect_orb_allowance(str(aspect.get("type", "")), p1, p2)
    if allowance <= 0:
        return 0.0
    orb = abs(float(aspect.get("delta", 0.0)))
    ratio = orb / allowance
    return max(0.0, 1.0 - (ratio * ratio))


def _aspect_multiplier(aspect_type: str) -> float:
    normalized_type = str(aspect_type).replace(" ", "_").lower()
    return float(ASPECT_SCORE_MULTIPLIERS.get(normalized_type, 0.0))


def _tight_aspect_intensity_bonus(aspect: dict) -> float:
    orb = abs(float(aspect.get("delta", 0.0)))
    if orb >= TIGHT_ASPECT_ORB_DEGREES:
        return 1.0
    normalized = 1.0 - (orb / TIGHT_ASPECT_ORB_DEGREES)
    spread = TIGHT_ASPECT_INTENSITY_MAX - TIGHT_ASPECT_INTENSITY_MIN
    return TIGHT_ASPECT_INTENSITY_MIN + (normalized * spread)


# This is slightly overweighting outer planets:
# def _aspect_receiver_scale(body: str) -> float:
#     """Scale aspect gains to avoid inner-planet dominance drift.

#     Uses NATAL_BODY_LOUDNESS as a practical proxy for slower/heavier bodies carrying
#     more structural impact when tied into aspect networks.
#     """
#     base = float(NATAL_BODY_LOUDNESS.get(body, 5.0))
#     # Normalize around Mars-like baseline (~5) and keep bounded.
#     return max(0.6, min(2.0, base / 5.0))


def _dispositor_sign_transfers(chart: Chart, source_weight: float, sign: str) -> dict[str, float]:
    transfers = {name: 0.0 for name in ZODIAC_NAMES}
    current_sign = sign
    depth_weight = float(source_weight)
    for depth in range(1, DISPOSITOR_MAX_DEPTH + 1):
        rulers = [r for r in _sign_rulers(current_sign) if r in chart.positions]
        if not rulers:
            break
        attenuation = DISPOSITOR_SIGN_ATTENUATION / (depth * len(rulers))
        total_transfer = depth_weight * attenuation
        if total_transfer <= 0:
            break
        next_sign = sign_for_longitude(chart.positions[rulers[0]])
        for ruler in rulers:
            ruler_sign = sign_for_longitude(chart.positions[ruler])
            transfers[ruler_sign] += total_transfer
            next_sign = ruler_sign
        depth_weight = total_transfer
        current_sign = next_sign
    return transfers

def house_span_signs(cusps):
    """
    Given a 12-element list of house cusps in degrees (0–360),
    return a 12-element list, where each entry is the list of sign
    names that house spans in zodiacal order.
    """
    spans = []
    for i in range(12):
        start = cusps[i] % 360.0
        end = cusps[(i + 1) % 12] % 360.0

        # move forward in zodiac
        if end <= start:
            end += 360.0

        start_sign = int(start // 30) % 12
        end_sign = int(end // 30) % 12

        sign_indices = [start_sign]
        idx = start_sign
        # walk forward sign by sign until we reach end_sign
        while idx != end_sign:
            idx = (idx + 1) % 12
            sign_indices.append(idx)

        spans.append([ZODIAC_NAMES[j] for j in sign_indices])
    return spans

def house_for_longitude(
    cusps: list[float] | None,
    lon: float,
) -> int | None:
    if not cusps or len(cusps) < 12:
        return None
    lon = lon % 360.0
    for i in range(12):
        start = cusps[i] % 360.0
        end = cusps[(i + 1) % 12] % 360.0
        if end <= start:
            end += 360.0
        check_lon = lon
        if check_lon < start:
            check_lon += 360.0
        if start <= check_lon < end:
            return i + 1
    return None

def planet_sign_weight(
    body: str,
    lon: float,
    houses: list[float] | None,
    house_num: int | None,
) -> tuple[str, float]:
    sign = sign_for_longitude(lon)
    canonical_body = normalize_body_name(body)
    weight = float(NATAL_WEIGHT.get(canonical_body, 1))
    rulerships = PLANET_RULERSHIP.get(body)
    if rulerships and sign in rulerships:
        weight += RULERSHIP_WEIGHT

    exaltation = PLANET_EXALTATION.get(body)
    if exaltation and sign == exaltation["sign"]:
        weight += EXALTATION_WEIGHT

    detriments = PLANET_DETRIMENT.get(body)
    if detriments and sign in detriments:
        weight += DETRIMENT_WEIGHT

    fall = PLANET_FALL.get(body)
    if fall and sign == fall["sign"]:
        weight += FALL_WEIGHT

    if house_num:
        weight += HOUSE_WEIGHTS.get(house_num, 0.0)
    if house_num and NATURAL_HOUSE_SIGNS.get(house_num) == sign:
        weight += NATURAL_HOUSE_SIGN_BONUS

    return sign, weight

def planet_weight(
    body: str,
    lon: float,
    houses: list[float] | None,
    house_num: int | None,
) -> float:
    _sign, weight = planet_sign_weight(body, lon, houses, house_num)
    canonical_body = normalize_body_name(body)
    if house_num and NATURAL_HOUSE_PLANETS.get(house_num) == canonical_body:
        weight += NATURAL_HOUSE_PLANET_BONUS
    return weight


def _aspect_strength(aspect: dict) -> float:
    normalized_type = str(aspect.get("type", "")).replace(" ", "_").lower()
    aspect_weight = float(ASPECT_SCORE_WEIGHTS.get(normalized_type, 0.0))
    if aspect_weight <= 0:
        return 0.0
    orb_factor = _aspect_orb_factor(aspect)
    if orb_factor <= 0:
        return 0.0
    intensity_bonus = _tight_aspect_intensity_bonus(aspect)
    return aspect_weight * orb_factor * intensity_bonus

def dominant_planet_keys(chart: Chart, *, lilith_mode: str | None = None) -> list[str]:
    lilith_mode = resolve_lilith_mode(lilith_mode)
    planets = [body for body in PLANET_ORDER if normalize_body_name(body) in NATAL_WEIGHT and lilith_is_eligible(body, lilith_mode)]
    return [body for body in planets if body not in {"AS", "MC", "DS", "IC"}]


def _house_dominance_keys(chart: Chart, *, lilith_mode: str | None = None) -> list[str]:
    lilith_mode = resolve_lilith_mode(lilith_mode)
    keys = dominant_planet_keys(chart, lilith_mode=lilith_mode)
    if chart_uses_houses(chart):
        keys.extend(["AS", "IC", "DS", "MC"])
    return keys


def _chart_ruler_planets(chart: Chart) -> set[str]:
    houses = getattr(chart, "houses", None)
    if not houses or len(houses) < 1:
        return set()

    ascendant_sign = sign_for_longitude(houses[0])
    return {
        planet
        for planet, ruled_signs in PLANET_RULERSHIP.items()
        if ascendant_sign in ruled_signs
    }


def calculate_dominant_planet_weights(chart: Chart, *, lilith_mode: str | None = None) -> dict[str, float]:
    lilith_mode = resolve_lilith_mode(lilith_mode)
    subtotal_weights = calculate_planet_condition_weights(chart, lilith_mode=lilith_mode)

    # Aspect interactions increase per-chart dominant planet weights here.
    final_weights = dict(subtotal_weights)
    for aspect in getattr(chart, "aspects", []) or []:
        p1 = normalize_body_name(str(aspect.get("p1", "")))
        p2 = normalize_body_name(str(aspect.get("p2", "")))
        if p1 not in subtotal_weights or p2 not in subtotal_weights:
            continue
        aspect_multiplier = _aspect_multiplier(str(aspect.get("type", "")))
        if aspect_multiplier <= 0:
            continue
        orb_factor = _aspect_orb_factor(aspect)
        if orb_factor <= 0:
            continue
        intensity_bonus = _tight_aspect_intensity_bonus(aspect)
        gain = (subtotal_weights[p1] + subtotal_weights[p2]) * aspect_multiplier * orb_factor * intensity_bonus
        final_weights[p1] += gain
        final_weights[p2] += gain

    return final_weights

def calculate_dominant_sign_weights(chart: Chart, *, lilith_mode: str | None = None) -> dict[str, float]:
    lilith_mode = resolve_lilith_mode(lilith_mode)
    weighted_counts = {sign: 0.0 for sign in ZODIAC_NAMES}
    use_houses = chart_uses_houses(chart)
    houses = getattr(chart, "houses", None) if use_houses else None
    deferred_rulership_sign_bonuses = {sign: 0.0 for sign in ZODIAC_NAMES}
    for body in PLANET_ORDER:
        if not lilith_is_eligible(body, lilith_mode):
            continue
        if not use_houses and body in {"AS", "MC", "DS", "IC"}:
            continue
        if body not in chart.positions:
            continue
        lon = chart.positions[body]
        sign = sign_for_longitude(lon)
        house_num = house_for_longitude(houses, lon)
        weighted_sign, weight = planet_sign_weight(body, lon, houses, house_num)
        weighted_counts[weighted_sign] += weight
        rulership_bonuses = _sign_house_rulership_bonus(
            chart,
            weighted_sign,
            house_num,
            houses,
            recursion_depth=1,
        )
        for sign_name, bonus in rulership_bonuses.items():
            deferred_rulership_sign_bonuses[sign_name] += bonus
        transfers = _dispositor_sign_transfers(chart, weight, weighted_sign)
        for sign_name, transfer in transfers.items():
            weighted_counts[sign_name] += transfer

    for sign_name, bonus in deferred_rulership_sign_bonuses.items():
        if bonus > 0:
            weighted_counts[sign_name] += bonus

    for aspect in getattr(chart, "aspects", []) or []:
        p1 = normalize_body_name(str(aspect.get("p1", "")))
        p2 = normalize_body_name(str(aspect.get("p2", "")))
        if not lilith_is_eligible(p1, lilith_mode) or not lilith_is_eligible(p2, lilith_mode):
            continue
        if p1 not in chart.positions or p2 not in chart.positions:
            continue
        aspect_strength = _aspect_strength(aspect)
        if aspect_strength <= 0:
            continue
        sign_1 = sign_for_longitude(chart.positions[p1])
        sign_2 = sign_for_longitude(chart.positions[p2])
        weighted_counts[sign_1] += aspect_strength
        weighted_counts[sign_2] += aspect_strength
        if abs(float(aspect.get("delta", 0.0))) < TIGHT_ASPECT_ORB_DEGREES:
            weighted_counts[sign_1] += aspect_strength
            weighted_counts[sign_2] += aspect_strength

    sign_prevalence_counts = calculate_sign_prevalence_counts(chart, lilith_mode=lilith_mode)
    for sign, count in sign_prevalence_counts.items():
        if count >= 3:
            weighted_counts[sign] += 1.0 #float(count) #used to double stellium score, now just give a lil bonus

    # Feed fully calculated house dominance back into each house's natural sign
    # only after all direct body/sign scoring is complete, but never create sign
    # weight from house weight alone. An H7 emphasis can reinforce Libra if Libra
    # already has nonzero sign weight; it must not make an absent Libra present.
    if use_houses and houses:
        dominant_house_weights = calculate_dominant_house_weights(chart, lilith_mode=lilith_mode)
        for house_num, house_weight in dominant_house_weights.items():
            natural_sign = NATURAL_HOUSE_SIGNS.get(house_num)
            if natural_sign and weighted_counts.get(natural_sign, 0.0) > 0.0:
                weighted_counts[natural_sign] += float(house_weight)

    return weighted_counts

def calculate_sign_prevalence_counts(chart: Chart, *, lilith_mode: str | None = None) -> dict[str, int]:
    lilith_mode = resolve_lilith_mode(lilith_mode)
    counts = {sign: 0 for sign in ZODIAC_NAMES}
    use_houses = chart_uses_houses(chart)
    for body in PLANET_ORDER:
        if not lilith_is_eligible(body, lilith_mode):
            continue
        if not use_houses and body in {"AS", "MC", "DS", "IC"}:
            continue
        lon = chart.positions.get(body)
        if lon is None:
            continue
        sign = sign_for_longitude(lon)
        counts[sign] += 1
    return counts

def calculate_house_prevalence_counts(chart: Chart, *, lilith_mode: str | None = None) -> dict[int, int]:
    lilith_mode = resolve_lilith_mode(lilith_mode)
    house_counts = {house_num: 0 for house_num in range(1, 13)}
    use_houses = chart_uses_houses(chart)
    houses = getattr(chart, "houses", None) if use_houses else None
    if not use_houses or not houses:
        return house_counts
    for position_name in PLANET_ORDER:
        if not lilith_is_eligible(position_name, lilith_mode):
            continue
        if position_name in HOUSE_PREVALENCE_EXCLUDED_POSITIONS:
            continue
        if position_name not in chart.positions:
            continue
        lon = chart.positions[position_name]
        house_num = house_for_longitude(houses, lon)
        if house_num is not None:
            house_counts[house_num] += 1
    return house_counts


def calculate_dominant_house_weights(chart: Chart, *, lilith_mode: str | None = None) -> dict[int, float]:
    lilith_mode = resolve_lilith_mode(lilith_mode)
    house_counts = {house_num: 0.0 for house_num in range(1, 13)}
    use_houses = chart_uses_houses(chart)
    houses = getattr(chart, "houses", None) if use_houses else None
    if not use_houses or not houses:
        return house_counts

    for body in _house_dominance_keys(chart, lilith_mode=lilith_mode):
        lon = chart.positions.get(body)
        if lon is None:
            continue
        house_weights = house_membership_weights(houses, lon)
        if not house_weights:
            continue
        primary_house = house_for_longitude(houses, lon)
        if primary_house is None:
            continue
        total_weight = float(planet_weight(body, lon, houses, primary_house))
        for house_num, share in house_weights.items():
            house_counts[house_num] += total_weight * share

    return house_counts

def calculate_mode_weights(chart: Chart, *, lilith_mode: str | None = None) -> dict[str, float]:
    lilith_mode = resolve_lilith_mode(lilith_mode)
    mode_counts = {"cardinal": 0.0, "mutable": 0.0, "fixed": 0.0}
    dominant_sign_weights = calculate_dominant_sign_weights(chart, lilith_mode=lilith_mode)
    for mode, signs in MODES.items():
        mode_counts[mode] = float(
            sum(float(dominant_sign_weights.get(sign, 0.0)) for sign in signs)
        )
    return mode_counts


def calculate_modal_prevalence_counts(chart: Chart, *, lilith_mode: str | None = None) -> dict[str, int]:
    lilith_mode = resolve_lilith_mode(lilith_mode)
    mode_counts = {"cardinal": 0, "mutable": 0, "fixed": 0}
    use_houses = chart_uses_houses(chart)
    for body in PLANET_ORDER:
        if not lilith_is_eligible(body, lilith_mode):
            continue
        if not use_houses and body in {"AS", "MC", "DS", "IC"}:
            continue
        lon = chart.positions.get(body)
        if lon is None:
            continue
        sign = sign_for_longitude(lon)
        for mode, signs in MODES.items():
            if sign in signs:
                mode_counts[mode] += 1
                break
    return mode_counts

def element_prevalence_counts_from_sign_counts(sign_counts: dict[str, int | float]) -> dict[str, float]:
    """Collapse equal-weight sign placement counts into elemental totals.

    Elemental prevalence is the elemental grouping of sign prevalence: each listed
    body/point placement counts once for its sign, and that sign contributes once
    to its natural element. Keeping this as a separate helper makes database-wide
    aggregation use the same numerator as sign prevalence instead of an
    independent per-chart scoring path.
    """
    element_counts = {element: 0.0 for element in ("Fire", "Earth", "Air", "Water")}
    for sign, count in sign_counts.items():
        element = SIGN_ELEMENTS.get(sign)
        if element in element_counts:
            element_counts[element] += float(count)
    return element_counts


def calculate_element_prevalence_counts(chart: Chart, *, lilith_mode: str | None = None) -> dict[str, int]:
    lilith_mode = resolve_lilith_mode(lilith_mode)
    element_counts = element_prevalence_counts_from_sign_counts(
        calculate_sign_prevalence_counts(chart, lilith_mode=lilith_mode)
    )
    return {element: int(count) for element, count in element_counts.items()}

def calculate_dominant_element_weights(chart: Chart, *, lilith_mode: str | None = None) -> dict[str, float]:
    lilith_mode = resolve_lilith_mode(lilith_mode)
    element_counts = {element: 0.0 for element in ("Fire", "Earth", "Air", "Water")}
    weighted_sign_counts = calculate_dominant_sign_weights(chart, lilith_mode=lilith_mode)
    for sign, weight in weighted_sign_counts.items():
        element = SIGN_ELEMENTS.get(sign)
        if element in element_counts:
            element_counts[element] += weight
    return element_counts

def calculate_nakshatra_prevalence_counts(chart: Chart, *, lilith_mode: str | None = None) -> dict[str, int]:
    lilith_mode = resolve_lilith_mode(lilith_mode)
    nakshatras = list(NAKSHATRA_NAMES)
    counts = {name: 0 for name in nakshatras}
    use_houses = chart_uses_houses(chart)
    for body in PLANET_ORDER:
        if not lilith_is_eligible(body, lilith_mode):
            continue
        if not use_houses and body in {"AS", "MC", "DS", "IC"}:
            continue
        lon = chart.positions.get(body)
        if lon is None:
            continue
        nakshatra = get_chart_nakshatra(chart, body, lon)
        if nakshatra in counts:
            counts[nakshatra] += NATAL_WEIGHT.get(body, 1)
    return counts


def calculate_dominant_nakshatra_weights(chart: Chart, *, lilith_mode: str | None = None) -> dict[str, float]:
    lilith_mode = resolve_lilith_mode(lilith_mode)
    nakshatras = list(NAKSHATRA_NAMES)
    weighted_counts = {name: 0.0 for name in nakshatras}
    use_houses = chart_uses_houses(chart)
    houses = getattr(chart, "houses", None) if use_houses else None
    base_bodies = ["Sun", "Moon", "Mercury", "Venus", "Mars", "Jupiter", "Saturn", "Rahu", "Ketu"]
    bodies = list(base_bodies)
    if use_houses:
        bodies.extend(["AS", "IC", "DS", "MC"])

    for body in bodies:
        lon = chart.positions.get(body)
        if lon is None:
            continue
        house_num = house_for_longitude(houses, lon)
        weight = planet_weight(body, lon, houses, house_num)
        nakshatra = get_chart_nakshatra(chart, body, lon)
        if nakshatra in weighted_counts:
            weighted_counts[nakshatra] += weight

    allowed_bodies = set(bodies)
    for aspect in getattr(chart, "aspects", []) or []:
        p1 = normalize_body_name(str(aspect.get("p1", "")))
        p2 = normalize_body_name(str(aspect.get("p2", "")))
        if p1 not in allowed_bodies or p2 not in allowed_bodies:
            continue
        if p1 not in chart.positions or p2 not in chart.positions:
            continue
        aspect_strength = _aspect_strength(aspect)
        if aspect_strength <= 0:
            continue
        nakshatra_1 = get_chart_nakshatra(chart, p1, chart.positions[p1])
        nakshatra_2 = get_chart_nakshatra(chart, p2, chart.positions[p2])
        if nakshatra_1 in weighted_counts:
            weighted_counts[nakshatra_1] += aspect_strength
        if nakshatra_2 in weighted_counts:
            weighted_counts[nakshatra_2] += aspect_strength
        if abs(float(aspect.get("delta", 0.0))) < TIGHT_ASPECT_ORB_DEGREES:
            if nakshatra_1 in weighted_counts:
                weighted_counts[nakshatra_1] += aspect_strength
            if nakshatra_2 in weighted_counts:
                weighted_counts[nakshatra_2] += aspect_strength

    prevalence_counts = calculate_nakshatra_prevalence_counts(chart, lilith_mode=lilith_mode)
    for nakshatra, count in prevalence_counts.items():
        if count >= 3:
            weighted_counts[nakshatra] += float(count)

    return weighted_counts


def calculate_sidereal_planet_prevalence_counts(chart: Chart, *, lilith_mode: str | None = None) -> dict[str, float]:
    """Return weighted body dominance grouped by each body's nakshatra ruler."""
    lilith_mode = resolve_lilith_mode(lilith_mode)
    sidereal_planets = ["Sun", "Moon", "Mars", "Mercury", "Jupiter", "Venus", "Saturn", "Rahu", "Ketu"]
    counts = {planet: 0.0 for planet in sidereal_planets}
    use_houses = chart_uses_houses(chart)
    houses = chart.houses if use_houses else []
    for body in PLANET_ORDER:
        if not lilith_is_eligible(body, lilith_mode):
            continue
        if not use_houses and body in {"AS", "MC", "DS", "IC"}:
            continue
        lon = chart.positions.get(body)
        if lon is None:
            continue
        house_num = house_for_longitude(houses, lon)
        weight = planet_weight(body, lon, houses, house_num)
        nakshatra = get_chart_nakshatra(chart, body, lon)
        planet_name, _color = NAKSHATRA_PLANET_COLOR.get(nakshatra, (None, None))
        if planet_name in counts:
            counts[planet_name] += float(weight)
    return counts

def calculate_modal_distribution_counts(chart: Chart, *, lilith_mode: str | None = None) -> dict[str, int]:
    lilith_mode = resolve_lilith_mode(lilith_mode)
    return calculate_modal_prevalence_counts(chart, lilith_mode=lilith_mode)


def calculate_gender_prevalence_score(chart: Chart, *, lilith_mode: str | None = None) -> float:
    lilith_mode = resolve_lilith_mode(lilith_mode)
    sign_gender_scores = dict(SIGN_GENDERS)
    sign_counts = calculate_sign_prevalence_counts(chart, lilith_mode=lilith_mode)
    total_count = float(sum(sign_counts.values()))
    if total_count <= 0:
        return 5.0
    weighted_total = sum(
        float(sign_gender_scores.get(sign, 5.0)) * float(count)
        for sign, count in sign_counts.items()
    )
    return weighted_total / total_count


def calculate_gender_weight_score(chart: Chart, *, lilith_mode: str | None = None) -> float:
    lilith_mode = resolve_lilith_mode(lilith_mode)
    sign_gender_scores = dict(SIGN_GENDERS)
    weighted_sign_counts = calculate_dominant_sign_weights(chart, lilith_mode=lilith_mode)
    total_weight = float(sum(weighted_sign_counts.values()))
    if total_weight <= 0:
        return 5.0
    weighted_total = sum(
        float(sign_gender_scores.get(sign, 5.0)) * float(weight)
        for sign, weight in weighted_sign_counts.items()
    )
    return weighted_total / total_weight
