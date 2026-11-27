# Icarus Pango addition — Apache-2.0
"""Python twins of Icarus's map projections, so the sidecar can measure errors in Icarus world units.

- `cm_to_world` = `ReplayMapProjection.toWorld` (lib/replay/replay_map_projection.dart): game cm -> attack-side
  world point in the 1777.8 x 1000 world, map fitted into 1240 x 1000 and centred.
- `uv_to_world` = `Maps.projectUv` (lib/const/maps.dart): valorant-api minimap image UV (0..1) -> the same world.
- `uv_to_cm` / `cm_to_uv`: valorant-api's minimap transform (u = y·xMultiplier + xScalarToAdd,
  v = x·yMultiplier + yScalarToAdd), with an optional axis swap for maps where it is wrong.

test/pango/projection_parity_test.dart checks these against the Dart code through
sidecar/tests/fixtures/projection_parity.json.
"""

from __future__ import annotations

from typing import Literal

WORLD_HEIGHT = 1000.0
WORLD_WIDTH = WORLD_HEIGHT * 16 / 9
MAP_WIDTH = WORLD_HEIGHT * 1.24  # CoordinateSystem.defaultMapAspectRatio

# ReplayMapProjection._nativeToAttackSvg: native metres (x, -y)/100 -> attack SVG, row-major (a, b, c, d, e, f).
NATIVE_TO_ATTACK_SVG: dict[str, tuple[float, float, float, float, float, float]] = {
    "ascent": (3.2969024617778473, 0.0, 161.53717490897037, 0.0, -3.2969024617778473, 382.7566201327165),
    "breeze": (0.0, -3.328286212568514, 206.72081203021492, -3.328286212568514, 0.0, 399.09339093388206),
    "lotus": (0.0, -4.035511936870364, 224.66388337076853, -4.035511936870364, 0.0, 466.17819818095813),
    "icebox": (-3.356078076230773, 0.0, 107.3159767810122, 0.0, 3.3560780762308013, 269.01824348297737),
    "sunset": (0.0, -3.477221798286024, 204.47250012145628, -3.4772217982860525, 0.0, 243.89380298905087),
    "split": (3.9096202760835865, 0.0, 138.54452327926526, 0.0, -3.909620276083558, 413.8068381306813),
    "haven": (3.508288059722588, 0.0, 130.96278361326088, 0.0, -3.508288059722645, 513.7054628036302),
    "fracture": (0.0, -3.9644760557984, 272.4131479231745, -3.9644760557984, 0.0, 570.5067774183195),
    "abyss": (3.7696493669158144, 0.0, 226.36573016122568, 0.0, -3.7696493669158144, 236.55264870976578),
    "pearl": (0.0, -3.678878574846294, 225.5718974563849, -3.678878574846351, 0.0, 432.9945225279285),
    "bind": (0.0, -2.7287645932343594, 225.8488984336913, -2.7287645932343594, 0.0, 460.3265678718115),
    "corrode": (3.207988614324904, 0.0, 193.13706506207424, 0.0, -3.207988614324904, 244.73547402968953),
    "summit": (0.0, -3.3971209017364643, 4.613976772523586, -3.397120901736457, 0.0, 453.75554061572274),
}

# Maps.mapViewBox
VIEW_BOX: dict[str, tuple[float, float]] = {
    "ascent": (411, 474),
    "breeze": (447, 473),
    "lotus": (493, 473),
    "icebox": (387, 473),
    "sunset": (416, 473),
    "split": (467, 473),
    "haven": (393, 473),
    "fracture": (460, 473),
    "abyss": (454, 473),
    "pearl": (469, 473),
    "bind": (416, 474),
    "corrode": (387, 473),
    "summit": (435, 473),
}

# Maps.visionGeometryPadding (left, top, right, bottom) and visionGeometryCwQuarterTurns.
UV_PADDING: dict[str, tuple[float, float, float, float]] = {
    "abyss": (6.328675204, -3.858243345, 5.060135526, -3.752945925),
    "ascent": (39.459896632, 0.576584029, 20.526169337, -3.590518060),
    "bind": (40.987741089, -12.824899665, 5.514732340, 1.327373095),
    "breeze": (14.430969120, -2.990245020, 14.038489819, 5.459703959),
    "corrode": (36.004978818, -3.605634982, 35.279108942, -11.110277258),
    "fracture": (10.666706978, 16.990962355, 37.599454022, 18.275198645),
    "haven": (36.158961943, -2.220452283, 38.612779353, -3.007806421),
    "icebox": (34.705323332, -17.412137864, 44.416631700, 10.534092896),
    "lotus": (30.239788609, 48.210572803, 37.247980400, 39.277196206),
    "pearl": (1.041834592, -0.954569116, 1.609264747, -0.394331545),
    "split": (13.039474558, 8.325890212, 21.193894170, 19.907478516),
    "sunset": (18.426333102, -14.029381227, 11.371333345, -13.172952326),
    "summit": (16.856280276, -10.367397066, 1.093173289, -9.683149369),
}
UV_CW_QUARTER_TURNS = {"abyss": 1, "ascent": 1, "corrode": 1, "haven": 1, "icebox": 3, "split": 1}

AxisOrder = Literal["api", "swapped"]


def _fit(map_name: str) -> tuple[float, float, float]:
    w, h = VIEW_BOX[map_name]
    scale = min(MAP_WIDTH / w, WORLD_HEIGHT / h)
    return scale, (WORLD_WIDTH - w * scale) / 2, (WORLD_HEIGHT - h * scale) / 2


def attack_svg_point(map_name: str, x_cm: float, y_cm: float) -> tuple[float, float]:
    a, b, c, d, e, f = NATIVE_TO_ATTACK_SVG[map_name]
    nx, ny = x_cm / 100, -y_cm / 100
    return a * nx + b * ny + c, d * nx + e * ny + f


def cm_to_world(map_name: str, x_cm: float, y_cm: float) -> tuple[float, float]:
    sx, sy = attack_svg_point(map_name, x_cm, y_cm)
    scale, ox, oy = _fit(map_name)
    return ox + sx * scale, oy + sy * scale


def world_per_cm(map_name: str) -> float:
    a, b, _, d, e, _ = NATIVE_TO_ATTACK_SVG[map_name]
    return abs(a * e - b * d) ** 0.5 / 100 * _fit(map_name)[0]


def _rotate_uv(u: float, v: float, turns: int) -> tuple[float, float]:
    t = turns % 4
    if t == 1:
        return 1 - v, u
    if t == 2:
        return 1 - u, 1 - v
    if t == 3:
        return v, 1 - u
    return u, v


def uv_to_world(map_name: str, u: float, v: float) -> tuple[float, float]:
    w, h = VIEW_BOX[map_name]
    left, top, right, bottom = UV_PADDING[map_name]
    ru, rv = _rotate_uv(u, v, UV_CW_QUARTER_TURNS.get(map_name, 0))
    sx, sy = ru * (w + left + right) - left, rv * (h + top + bottom) - top
    scale = min(MAP_WIDTH / w, WORLD_HEIGHT / h)
    map_left = (WORLD_WIDTH - MAP_WIDTH) / 2
    return map_left + (MAP_WIDTH - w * scale) / 2 + sx * scale, (WORLD_HEIGHT - h * scale) / 2 + sy * scale


def cm_to_uv(transform: dict, x_cm: float, y_cm: float, order: AxisOrder = "api") -> tuple[float, float]:
    gu, gv = (y_cm, x_cm) if order == "api" else (x_cm, y_cm)
    return gu * transform["xMultiplier"] + transform["xScalarToAdd"], gv * transform[
        "yMultiplier"
    ] + transform["yScalarToAdd"]


def uv_to_cm(transform: dict, u: float, v: float, order: AxisOrder = "api") -> tuple[float, float]:
    gu = (u - transform["xScalarToAdd"]) / transform["xMultiplier"]
    gv = (v - transform["yScalarToAdd"]) / transform["yMultiplier"]
    return (gv, gu) if order == "api" else (gu, gv)
