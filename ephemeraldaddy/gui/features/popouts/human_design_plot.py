from __future__ import annotations

from math import cos, tau

from matplotlib.artist import Artist
from matplotlib.patches import Rectangle
from matplotlib.figure import Figure

from ephemeraldaddy.analysis.human_design_reference import HD_CENTERS
from ephemeraldaddy.core.human_design_system import CHANNELS
from ephemeraldaddy.core.human_design_system import HumanDesignResult


BASE_CENTER_POSITIONS: dict[str, tuple[float, float]] = {
    "Head": (0.5, 1.0),
    "Ajna": (0.5, 0.8),
    "Throat": (0.5, 0.6),
    "G": (0.5, 0.4),
    "Ego": (0.74, 0.4),
    "Spleen": (0.26, 0.26),
    "Solar Plexus": (0.74, 0.2),
    "Sacral": (0.5, 0.2),
    "Root": (0.5, 0.00),
}

CENTER_LAYOUT_ANCHOR_X = 0.5
CENTER_LAYOUT_ANCHOR_Y = 0.94
CENTER_HORIZONTAL_SPREAD = 1.5
CENTER_VERTICAL_SPREAD = 1.2
CENTER_DEPTH_RIGHT_DRIFT = 0.02

CENTER_COLUMN_CENTERS = frozenset({"Head", "Ajna", "Throat", "G", "Sacral", "Root"})

def _spread_center_positions(base_positions: dict[str, tuple[float, float]]) -> dict[str, tuple[float, float]]:
    spread_positions: dict[str, tuple[float, float]] = {}
    for center_name, (x_value, y_value) in base_positions.items():
        depth = CENTER_LAYOUT_ANCHOR_Y - y_value
        spread_x = (
            CENTER_LAYOUT_ANCHOR_X
            + ((x_value - CENTER_LAYOUT_ANCHOR_X) * CENTER_HORIZONTAL_SPREAD)
            + (depth * CENTER_DEPTH_RIGHT_DRIFT)
        )
        if center_name in CENTER_COLUMN_CENTERS:
            spread_x = CENTER_LAYOUT_ANCHOR_X
        spread_y = CENTER_LAYOUT_ANCHOR_Y - (depth * CENTER_VERTICAL_SPREAD)
        spread_positions[center_name] = (spread_x, spread_y)
    return spread_positions


CENTER_POSITIONS = _spread_center_positions(BASE_CENTER_POSITIONS)

CENTER_HALF_WIDTH = 0.08
CENTER_HALF_HEIGHT = 0.045
CHANNEL_CENTER_MARGIN = 0.012
CHANNEL_INACTIVE_COLOR = "#5e5e5e"
DUAL_ACTIVATION_RED_DASH_PATTERN = (2.0, 2.0)
CENTER_FILL_COLORS: dict[str, str] = {center_name: center_data["color"] for center_name, center_data in HD_CENTERS.items()}

CHANNEL_SPACING = 0.014
CHANNEL_EXTRA_SPACING_PIXELS = 6.0
BODYGRAPH_VERTICAL_OFFSET = -0.07
BODYGRAPH_CONTENT_SCALE = 0.74 #scales the bodygraph chart
BODYGRAPH_AXES_BOUNDS = (0.02, 0.02, 0.96, 0.96)
CUSTOM_INTERSECTION_CHANNEL_KEYS = frozenset({(10, 20), (10, 34), (10, 57), (20, 57), (34, 57)})
DEFAULT_CHANNEL_PERSONALITY_ACTIVE_COLOR = "#5dc26a"
DEFAULT_CHANNEL_DESIGN_ACTIVE_COLOR = "#d65b5b"


def _offset_center_y(y_value: float) -> float:
    return y_value + BODYGRAPH_VERTICAL_OFFSET


def _center_sort_key(center_name: str) -> tuple[float, float]:
    x, y = CENTER_POSITIONS[center_name]
    y = _offset_center_y(y)
    return (-y, x)


def _canonicalize_channel(
    gate_a: int,
    gate_b: int,
    center_a: str,
    center_b: str,
) -> tuple[int, int, str, str]:
    if _center_sort_key(center_a) <= _center_sort_key(center_b):
        return gate_a, gate_b, center_a, center_b
    return gate_b, gate_a, center_b, center_a


def _channel_key(gate_a: int, gate_b: int) -> tuple[int, int]:
    return tuple(sorted((gate_a, gate_b)))


def _offset_segment_in_display_pixels(
    ax: object,
    x1: float,
    y1: float,
    x2: float,
    y2: float,
    normal_x: float,
    normal_y: float,
    offset_pixels: float,
) -> tuple[float, float, float, float]:
    if abs(offset_pixels) < 1e-9:
        return x1, y1, x2, y2
    transform = ax.transData
    p1_display = transform.transform((x1, y1))
    p2_display = transform.transform((x2, y2))
    p_mid_display = transform.transform(((x1 + x2) * 0.5, (y1 + y2) * 0.5))
    p_normal_display = transform.transform((((x1 + x2) * 0.5) + normal_x, (((y1 + y2) * 0.5) + normal_y)))
    normal_display_x = p_normal_display[0] - p_mid_display[0]
    normal_display_y = p_normal_display[1] - p_mid_display[1]
    normal_display_length = (normal_display_x ** 2 + normal_display_y ** 2) ** 0.5 or 1.0
    unit_normal_display_x = normal_display_x / normal_display_length
    unit_normal_display_y = normal_display_y / normal_display_length
    display_offset_x = unit_normal_display_x * offset_pixels
    display_offset_y = unit_normal_display_y * offset_pixels
    inv_transform = transform.inverted()
    p1_data = inv_transform.transform((p1_display[0] + display_offset_x, p1_display[1] + display_offset_y))
    p2_data = inv_transform.transform((p2_display[0] + display_offset_x, p2_display[1] + display_offset_y))
    return p1_data[0], p1_data[1], p2_data[0], p2_data[1]

def _shift_point_in_display_pixels(
    ax: object,
    x_value: float,
    y_value: float,
    *,
    dx_pixels: float = 0.0,
    dy_pixels: float = 0.0,
) -> tuple[float, float]:
    if abs(dx_pixels) < 1e-9 and abs(dy_pixels) < 1e-9:
        return x_value, y_value
    transform = ax.transData
    point_display = transform.transform((x_value, y_value))
    shifted_data = transform.inverted().transform((point_display[0] + dx_pixels, point_display[1] + dy_pixels))
    return shifted_data[0], shifted_data[1]

PAIR_CHANNEL_ORDER_LEFT_TO_RIGHT: dict[tuple[str, str], list[tuple[int, int]]] = {
    ("Ajna", "Head"): [(64, 47), (61, 24), (63, 4)],
    ("Ajna", "Throat"): [(17, 62), (43, 23), (11, 56)],
    ("G", "Sacral"): [(15, 5), (2, 14)],
    ("G", "Throat"): [(20,10),(31, 7), (8, 1), (13, 33)],
    ("Root", "Sacral"): [(42, 53), (3, 60), (9, 52)],
    ("Root", "Solar Plexus"): [(19, 49), (39, 55), (30, 41)],
    ("Root", "Spleen"): [(18, 58), (28, 38), (32, 54)],
    ("Sacral", "Spleen"): [(27, 50), (34, 57)],
    ("Spleen", "Throat"): [(16, 48), (20, 57)],
}


def classify_noon_gate_certainty(
    active_gates: set[int], scan_result: object | None,
) -> tuple[set[int], set[int], bool]:
    """Return pulsing noon gates, other possible gates, and scan validity.

    A failed or incomplete scan never makes the noon approximation definite.
    """
    if scan_result is None or getattr(scan_result, "warnings", None):
        return set(active_gates), set(), False
    try:
        summary = scan_result.human_design["gates"]
        count = int(summary["sample_count"])
        always = {int(gate) for gate in summary["always"]}
        sometimes = {int(gate) for gate in summary["sometimes"]}
        if (
            count <= 0 or count != scan_result.sample_count
            or not always or always & sometimes
            or not always <= active_gates
            or not active_gates <= (always | sometimes)
        ):
            return set(active_gates), set(), False
    except (AttributeError, KeyError, TypeError, ValueError):
        return set(active_gates), set(), False
    return active_gates & sometimes, sometimes - active_gates, True


def possible_center_definitions(defined: set[str], scan_result: object | None) -> set[str]:
    """Reuse the center presence summary, including currently undefined possibilities."""
    if scan_result is None or getattr(scan_result, "warnings", None):
        return set(defined)
    try:
        summary = scan_result.human_design["centers"]
        count = int(summary["sample_count"])
        always = set(summary["always"])
        sometimes = set(summary["sometimes"])
        if (
            count <= 0 or count != scan_result.sample_count
            or always & sometimes
            or not always <= defined
            or not defined <= (always | sometimes)
            or not (always | sometimes) <= set(CENTER_POSITIONS)
        ):
            return set(defined)
    except (AttributeError, KeyError, TypeError, ValueError):
        return set(defined)
    return sometimes


GATE_PULSE_PERIOD_MS = 4000
GATE_PULSE_INTERVAL_MS = 100


def gate_pulse_alpha(elapsed_ms: float) -> float:
    """Smoothly fade from original opacity to the inactive track and back."""
    return 0.95 * (1.0 + cos(tau * elapsed_ms / GATE_PULSE_PERIOD_MS)) / 2.0


def pulse_artist_alpha(artist: Artist, elapsed_ms: float) -> float:
    """Keep the center animation synchronized with its gate animation."""
    alpha = gate_pulse_alpha(elapsed_ms)
    gid = artist.get_gid() or ""
    if gid.startswith("center-definition:"):
        return alpha / 0.95
    if gid.startswith("center-possible-outline:"):
        return 0.45 * alpha / 0.95
    return alpha


def draw_human_design_chart(
    figure: Figure,
    hd_result: HumanDesignResult,
    *,
    chart_theme_colors: dict[str, str],
    personality_gate_set_override: set[int] | None = None,
    design_gate_set_override: set[int] | None = None,
    defined_centers_override: set[str] | frozenset[str] | None = None,
    personality_active_color: str = DEFAULT_CHANNEL_PERSONALITY_ACTIVE_COLOR,
    design_active_color: str = DEFAULT_CHANNEL_DESIGN_ACTIVE_COLOR,
    possible_gates: set[int] | None = None,
    possible_centers: set[str] | None = None,
) -> list[Artist]:
    """Draw the graph and return only artists eligible for pulsing."""
    pulsing_artists: list[Artist] = []
    possible_gates = possible_gates or set()
    possible_centers = possible_centers or set()
    figure.clear()
    figure.patch.set_facecolor(chart_theme_colors["background"])
    ax = figure.add_axes(BODYGRAPH_AXES_BOUNDS)
    ax.set_facecolor(chart_theme_colors["background"])
    center_min_x = min(x - CENTER_HALF_WIDTH for _center, (x, _y) in BASE_CENTER_POSITIONS.items()) - 0.03
    center_max_x = max(x + CENTER_HALF_WIDTH for _center, (x, _y) in BASE_CENTER_POSITIONS.items()) + 0.03
    center_min_y = min(_offset_center_y(y) - CENTER_HALF_HEIGHT for _center, (_x, y) in BASE_CENTER_POSITIONS.items()) - 0.03
    center_max_y = max(_offset_center_y(y) + CENTER_HALF_HEIGHT for _center, (_x, y) in BASE_CENTER_POSITIONS.items()) + 0.03
    content_center_x = (center_min_x + center_max_x) / 2.0
    content_center_y = (center_min_y + center_max_y) / 2.0
    scaled_half_width = ((center_max_x - center_min_x) / BODYGRAPH_CONTENT_SCALE) / 2.0
    scaled_half_height = ((center_max_y - center_min_y) / BODYGRAPH_CONTENT_SCALE) / 2.0
    ax.set_xlim(content_center_x - scaled_half_width, content_center_x + scaled_half_width)
    ax.set_ylim(content_center_y - scaled_half_height, content_center_y + scaled_half_height)
    ax.margins(x=0.0, y=0.0)
    ax.axis("off")
    unique_channels: list[tuple[int, int, str, str]] = []
    seen_channel_pairs: set[tuple[int, int]] = set()
    for gate_a, gate_b, center_a, center_b in CHANNELS:
        channel_key = tuple(sorted((gate_a, gate_b)))
        if channel_key in seen_channel_pairs:
            continue
        seen_channel_pairs.add(channel_key)
        unique_channels.append((gate_a, gate_b, center_a, center_b))

    channels_by_pair: dict[tuple[str, str], list[tuple[int, int, str, str]]] = {}
    for gate_a, gate_b, center_a, center_b in unique_channels:
        if _channel_key(gate_a, gate_b) in CUSTOM_INTERSECTION_CHANNEL_KEYS:
            continue
        normalized = _canonicalize_channel(gate_a, gate_b, center_a, center_b)
        pair_key = tuple(sorted((normalized[2], normalized[3])))
        channels_by_pair.setdefault(pair_key, []).append(normalized)

    ordered_channels: list[tuple[int, int, str, str, int, int]] = []
    for pair_key, pair_channels in channels_by_pair.items():
        channel_count = len(pair_channels)
        default_order = sorted(pair_channels, key=lambda channel: _channel_key(channel[0], channel[1]))
        explicit_order = PAIR_CHANNEL_ORDER_LEFT_TO_RIGHT.get(pair_key)
        if explicit_order:
            preferred_rank = {_channel_key(a, b): idx for idx, (a, b) in enumerate(explicit_order)}
            default_rank_base = len(preferred_rank)
            pair_ordered = sorted(
                pair_channels,
                key=lambda channel: (
                    preferred_rank.get(_channel_key(channel[0], channel[1]), default_rank_base),
                    _channel_key(channel[0], channel[1]),
                ),
            )
        else:
            pair_ordered = default_order
        for slot_index, channel in enumerate(pair_ordered):
            ordered_channels.append((*channel, slot_index, channel_count))

    personality_gate_set = (
        set(personality_gate_set_override)
        if personality_gate_set_override is not None
        else {activation.gate for activation in hd_result.personality_activations}
    )
    design_gate_set = (
        set(design_gate_set_override)
        if design_gate_set_override is not None
        else {activation.gate for activation in hd_result.design_activations}
    )
    defined_centers = (
        set(defined_centers_override)
        if defined_centers_override is not None
        else set(hd_result.defined_centers)
    )

    def _draw_gate_segment(
        start_x: float,
        start_y: float,
        end_x: float,
        end_y: float,
        gate: int,
    ) -> None:
        has_personality = gate in personality_gate_set
        has_design = gate in design_gate_set
        if not has_personality and not has_design:
            ax.plot(
                [start_x, end_x],
                [start_y, end_y],
                color=CHANNEL_INACTIVE_COLOR,
                linewidth=3.0,
                alpha=0.95,
                gid=f"gate-segment:{gate}",
            )
            return
        is_possible = gate in possible_gates
        if is_possible:
            # Preserve the normal inactive track beneath the fading activation.
            ax.plot(
                [start_x, end_x], [start_y, end_y],
                color=CHANNEL_INACTIVE_COLOR, linewidth=3.0, alpha=0.95,
            )
        first_artist_index = len(ax.lines)
        if has_personality and has_design:
            ax.plot(
                [start_x, end_x],
                [start_y, end_y],
                color=personality_active_color,
                linewidth=3.0,
                alpha=0.95,
                gid=f"gate-segment:{gate}",
            )
            ax.plot(
                [start_x, end_x],
                [start_y, end_y],
                color=design_active_color,
                linewidth=2.4,
                alpha=0.95,
                linestyle=(0, DUAL_ACTIVATION_RED_DASH_PATTERN),
                solid_capstyle="butt",
                dash_capstyle="butt",
                gid=f"gate-segment:{gate}",
            )
            if is_possible:
                pulsing_artists.extend(ax.lines[first_artist_index:])
            return
        active_color = personality_active_color if has_personality else design_active_color
        ax.plot(
            [start_x, end_x],
            [start_y, end_y],
            color=active_color,
            linewidth=3.0,
            alpha=0.95,
            gid=f"gate-segment:{gate}",
        )
        if is_possible:
            pulsing_artists.extend(ax.lines[first_artist_index:])

    for gate_a, gate_b, center_a, center_b, channel_index, channel_count in ordered_channels:
        channel_key = _channel_key(gate_a, gate_b)
        x1, y1 = CENTER_POSITIONS[center_a]
        x2, y2 = CENTER_POSITIONS[center_b]
        y1 = _offset_center_y(y1)
        y2 = _offset_center_y(y2)

        # if channel_key == (10, 34):
        #     # Drawn as part of the 20-34 custom bridge geometry (with gate 10).
        #     continue

        # if channel_key in {(10, 57), (20, 57), (34, 57)}:
        #     # Drawn through the shared 20-34-10-57 custom intersection geometry.
        #     continue

        if channel_key == (20, 34):
            sacral_x, sacral_y = CENTER_POSITIONS["Sacral"]
            throat_x, throat_y = CENTER_POSITIONS["Throat"]
            g_x, g_y = CENTER_POSITIONS["G"]
            spleen_x, spleen_y = CENTER_POSITIONS["Spleen"]
            sacral_y = _offset_center_y(sacral_y)
            throat_y = _offset_center_y(throat_y)
            g_y = _offset_center_y(g_y)
            spleen_y = _offset_center_y(spleen_y)
            start_x = sacral_x - CENTER_HALF_WIDTH - CHANNEL_CENTER_MARGIN
            start_y = sacral_y
            end_x = throat_x - CENTER_HALF_WIDTH - CHANNEL_CENTER_MARGIN
            end_y = throat_y - CENTER_HALF_HEIGHT - CHANNEL_CENTER_MARGIN
            start_x, start_y = _shift_point_in_display_pixels(ax, start_x, start_y, dx_pixels=3.0)
            end_x, end_y = _shift_point_in_display_pixels(ax, end_x, end_y, dx_pixels=3.0)
            elbow_x = min(start_x, end_x) - 0.065
            elbow_y = g_y
            g_bridge_end_x = g_x - CENTER_HALF_WIDTH - CHANNEL_CENTER_MARGIN
            g_bridge_end_x, _g_bridge_end_y = _shift_point_in_display_pixels(ax, g_bridge_end_x, elbow_y, dx_pixels=3.0)
            spleen_start_x = spleen_x + CENTER_HALF_WIDTH + CHANNEL_CENTER_MARGIN
            spleen_start_y = spleen_y + (CENTER_HALF_HEIGHT * 0.6)

            lower_gate = 34
            upper_gate = 20
            bridge_gate = 10
            spleen_gate = 57
            _draw_gate_segment(start_x, start_y, elbow_x, elbow_y, lower_gate)
            _draw_gate_segment(elbow_x, elbow_y, end_x, end_y, upper_gate)
            _draw_gate_segment(elbow_x, elbow_y, g_bridge_end_x, elbow_y, bridge_gate)
            _draw_gate_segment(spleen_start_x, spleen_start_y, elbow_x, elbow_y, spleen_gate)
            ax.text(
                start_x + ((elbow_x - start_x) * 0.55),
                start_y + ((elbow_y - start_y) * 0.55),
                f"{lower_gate}",
                color="#ffffff",
                fontsize=6,
                ha="center",
                va="center",
            )
            ax.text(
                elbow_x + ((end_x - elbow_x) * 0.45),
                elbow_y + ((end_y - elbow_y) * 0.45),
                f"{upper_gate}",
                color="#ffffff",
                fontsize=6,
                ha="center",
                va="center",
            )
            ax.text(
                elbow_x + ((g_bridge_end_x - elbow_x) * 0.6),
                elbow_y,
                f"{bridge_gate}",
                color="#ffffff",
                fontsize=6,
                ha="center",
                va="center",
            )
            ax.text(
                spleen_start_x + ((elbow_x - spleen_start_x) * 0.45),
                spleen_start_y + ((elbow_y - spleen_start_y) * 0.45),
                f"{spleen_gate}",
                color="#ffffff",
                fontsize=6,
                ha="center",
                va="center",
            )
            continue

        if channel_key == (16, 48):
            throat_x, throat_y = CENTER_POSITIONS["Throat"]
            spleen_x, spleen_y = CENTER_POSITIONS["Spleen"]
            throat_y = _offset_center_y(throat_y)
            spleen_y = _offset_center_y(spleen_y)
            throat_start_x = throat_x - CENTER_HALF_WIDTH - CHANNEL_CENTER_MARGIN
            throat_start_y = throat_y
            throat_start_x, throat_start_y = _shift_point_in_display_pixels(
                ax,
                throat_start_x,
                throat_start_y,
                dx_pixels=3.0,
            )
            spleen_end_x = spleen_x
            spleen_end_y = spleen_y + CENTER_HALF_HEIGHT + CHANNEL_CENTER_MARGIN
            mid_x = (throat_start_x + spleen_end_x) / 2
            mid_y = (throat_start_y + spleen_end_y) / 2
            throat_gate = 16
            spleen_gate = 48
            _draw_gate_segment(throat_start_x, throat_start_y, mid_x, mid_y, throat_gate)
            _draw_gate_segment(mid_x, mid_y, spleen_end_x, spleen_end_y, spleen_gate)
            ax.text(
                throat_start_x + ((mid_x - throat_start_x) * 0.6),
                throat_start_y + ((mid_y - throat_start_y) * 0.6),
                f"{throat_gate}",
                color="#ffffff",
                fontsize=6,
                ha="center",
                va="center",
            )
            ax.text(
                mid_x + ((spleen_end_x - mid_x) * 0.4),
                mid_y + ((spleen_end_y - mid_y) * 0.4),
                f"{spleen_gate}",
                color="#ffffff",
                fontsize=6,
                ha="center",
                va="center",
            )
            continue

        if channel_key == (27, 50):
            sacral_x, sacral_y = CENTER_POSITIONS["Sacral"]
            spleen_x, spleen_y = CENTER_POSITIONS["Spleen"]
            sacral_y = _offset_center_y(sacral_y)
            spleen_y = _offset_center_y(spleen_y)
            sacral_start_x = sacral_x - CENTER_HALF_WIDTH - CHANNEL_CENTER_MARGIN
            sacral_start_y = sacral_y - CENTER_HALF_HEIGHT - CHANNEL_CENTER_MARGIN
            sacral_start_x, sacral_start_y = _shift_point_in_display_pixels(
                ax,
                sacral_start_x,
                sacral_start_y,
                dx_pixels=3.0,
                dy_pixels=10.0,
            )
            spleen_end_x = spleen_x + CENTER_HALF_WIDTH + CHANNEL_CENTER_MARGIN
            spleen_end_y = spleen_y - (CENTER_HALF_HEIGHT * 0.3)
            mid_x = (sacral_start_x + spleen_end_x) / 2
            mid_y = (sacral_start_y + spleen_end_y) / 2
            sacral_gate = 27
            spleen_gate = 50
            _draw_gate_segment(sacral_start_x, sacral_start_y, mid_x, mid_y, sacral_gate)
            _draw_gate_segment(mid_x, mid_y, spleen_end_x, spleen_end_y, spleen_gate)
            ax.text(
                sacral_start_x + ((mid_x - sacral_start_x) * 0.6),
                sacral_start_y + ((mid_y - sacral_start_y) * 0.6),
                f"{sacral_gate}",
                color="#ffffff",
                fontsize=6,
                ha="center",
                va="center",
            )
            ax.text(
                mid_x + ((spleen_end_x - mid_x) * 0.4),
                mid_y + ((spleen_end_y - mid_y) * 0.4),
                f"{spleen_gate}",
                color="#ffffff",
                fontsize=6,
                ha="center",
                va="center",
            )
            continue

        if channel_count > 1:
            dx = x2 - x1
            dy = y2 - y1
            segment_length = (dx ** 2 + dy ** 2) ** 0.5 or 1.0
            normal_x = -dy / segment_length
            normal_y = dx / segment_length
            offset_scales = [idx - ((channel_count - 1) / 2) for idx in range(channel_count)]
            left_to_right_scales = sorted(
                offset_scales,
                key=lambda scale: (
                    (((x1 + x2) * 0.5) + (normal_x * CHANNEL_SPACING * scale)),
                    -(((y1 + y2) * 0.5) + (normal_y * CHANNEL_SPACING * scale)),
                ),
            )
            offset_distance = CHANNEL_SPACING * left_to_right_scales[channel_index]
            x1 += normal_x * offset_distance
            y1 += normal_y * offset_distance
            x2 += normal_x * offset_distance
            y2 += normal_y * offset_distance
            pixel_offset_distance = CHANNEL_EXTRA_SPACING_PIXELS * left_to_right_scales[channel_index]
            x1, y1, x2, y2 = _offset_segment_in_display_pixels(
                ax,
                x1,
                y1,
                x2,
                y2,
                normal_x,
                normal_y,
                pixel_offset_distance,
            )

        dx = x2 - x1
        dy = y2 - y1
        segment_length = (dx ** 2 + dy ** 2) ** 0.5 or 1.0
        ux = dx / segment_length
        uy = dy / segment_length
        edge_distance_a = min(
            CENTER_HALF_WIDTH / (abs(ux) or 1e-6),
            CENTER_HALF_HEIGHT / (abs(uy) or 1e-6),
        )
        edge_distance_b = min(
            CENTER_HALF_WIDTH / (abs(ux) or 1e-6),
            CENTER_HALF_HEIGHT / (abs(uy) or 1e-6),
        )
        clipped_x1 = x1 + (ux * (edge_distance_a + CHANNEL_CENTER_MARGIN))
        clipped_y1 = y1 + (uy * (edge_distance_a + CHANNEL_CENTER_MARGIN))
        clipped_x2 = x2 - (ux * (edge_distance_b + CHANNEL_CENTER_MARGIN))
        clipped_y2 = y2 - (uy * (edge_distance_b + CHANNEL_CENTER_MARGIN))
        if ((clipped_x2 - clipped_x1) ** 2 + (clipped_y2 - clipped_y1) ** 2) < 1e-6:
            continue
        x1, y1, x2, y2 = clipped_x1, clipped_y1, clipped_x2, clipped_y2
        mid_x = (x1 + x2) / 2
        mid_y = (y1 + y2) / 2
        _draw_gate_segment(x1, y1, mid_x, mid_y, gate_a)
        _draw_gate_segment(mid_x, mid_y, x2, y2, gate_b)
        ax.text(
            x1 + ((mid_x - x1) * 0.6),
            y1 + ((mid_y - y1) * 0.6),
            f"{gate_a}",
            color="#ffffff",
            fontsize=6,
            ha="center",
            va="center",
        )
        ax.text(
            mid_x + ((x2 - mid_x) * 0.4),
            mid_y + ((y2 - mid_y) * 0.4),
            f"{gate_b}",
            color="#ffffff",
            fontsize=6,
            ha="center",
            va="center",
        )

    for center_name, (x, y) in CENTER_POSITIONS.items():
        y = _offset_center_y(y)
        defined = center_name in defined_centers
        uncertain = center_name in possible_centers
        edge = "#c8914f" if defined and not uncertain else chart_theme_colors["spine"]
        fill = CENTER_FILL_COLORS.get(center_name, "#2f3d45")
        bounds = (x - 0.08, y - 0.045)
        ax.add_patch(
            Rectangle(
                bounds, CENTER_HALF_WIDTH * 2, CENTER_HALF_HEIGHT * 2,
                linewidth=1.4, edgecolor=edge, facecolor=fill,
                alpha=1.0 if defined and not uncertain else 0.15,
            )
        )
        if uncertain:
            # A currently defined center fades toward its normal undefined state.
            # A currently undefined possibility gets only a faint pulsing outline,
            # never a filled defined state at a time when it is actually undefined.
            pulse = Rectangle(
                bounds, CENTER_HALF_WIDTH * 2, CENTER_HALF_HEIGHT * 2,
                linewidth=1.4,
                edgecolor="#c8914f" if defined else chart_theme_colors["spine"],
                facecolor=fill if defined else "none",
                alpha=1.0 if defined else 0.45,
                gid=f"center-definition:{center_name}" if defined else f"center-possible-outline:{center_name}",
            )
            ax.add_patch(pulse)
            pulsing_artists.append(pulse)
        ax.text(x, y, center_name, color="#ffffff", fontsize=7, ha="center", va="center", fontweight="bold")
    return pulsing_artists
