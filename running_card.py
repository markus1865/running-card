#!/usr/bin/env python3
"""
running_card.py
===============
Generate a transparent-background PNG or SVG card with running or cycling
stats and an optional route.

Stats are shown with white text, in this order:
  Distance -> Time -> Pace or Speed -> GAP (optional) -> Elevation gain
  -> Route (if available) -> Profile graph (if available)

The third stat is a switch. Use pace (min/km) for running or speed (km/h) for
cycling. The profile graph can show elevation, heart rate, or pace/speed.
Use --gap add or --gap replace to show a grade-adjusted pace.

Usage
-----
Interactive prompt (no route):
    python running_card.py
    python running_card.py --layout h
    python running_card.py --width 1920 --height 1080

From a GPX, FIT, or TCX file:
    python running_card.py my_run.gpx
    python running_card.py my_run.fit --layout h --width 1280 --height 400
    python running_card.py my_run.tcx --units imperial

From many files:
    python running_card.py runs/
    python running_card.py "runs/*.fit"

Put the card on a photo:
    python running_card.py my_run.fit --background photo.jpg --position left

Social presets:
    python running_card.py my_run.fit --preset square
    python running_card.py my_run.fit --preset portrait
    python running_card.py my_run.fit --preset story

The output name is the input name with a new ending (my_run.gpx -> my_run.png).
A background uses .jpg by default. Use --output to set another path. Use
--format svg or an .svg output name for a vector file.

Dependencies:
    pip install Pillow
    pip install fitparse    # only for FIT files
"""

import argparse
import base64
import bisect
import glob
import io
import math
import statistics
import sys
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape

try:
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
except ImportError:
    sys.exit("Missing: pip install Pillow")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

EARTH_RADIUS_M = 6_371_000
METRES_PER_MILE = 1609.344
FEET_PER_METRE = 3.280839895

PAUSE_GAP_MIN_S = 30.0          # Smallest gap that counts as a pause.
MOVING_SPEED_MIN_MPS = 0.5      # Slower than this counts as standing still.
MAX_GPS_SPEED_MPS = 30.0        # Faster than this is a GPS jump, not a run.
MAX_LAYER_PIXELS = 32_000_000   # Cap for one supersampled render layer.

DEFAULT_ACCENT = "#FC5202"      # Strava orange.
ACCENT_DEFAULT_RGB = (252, 82, 2)

PRESETS = {
    "square": (1080, 1080),
    "portrait": (1080, 1350),
    "story": (1080, 1920),
}

SUPPORTED_SUFFIXES = {".gpx", ".fit", ".tcx"}
FORMAT_EXTENSIONS = {"png": ".png", "jpeg": ".jpg", "svg": ".svg"}
FORMAT_SUFFIXES = {".png", ".jpg", ".jpeg", ".svg"}
UNIT_SYSTEMS = ("metric", "imperial")
TIME_MODES = ("elapsed", "moving")
GRAPH_KINDS = ("elevation", "hr", "pace")
GAP_MODES = ("off", "add", "replace")

GAP_MAX_GRADE = 0.30            # Clip the grade at 30 % in each direction.
GAP_STEP_M = 20.0               # Resample the elevation profile at this step.
GAP_SMOOTH_M = 100.0            # Smooth the grade over this distance.
MINETTI_FLAT_COST = 3.6         # Minetti cost at zero grade, J/(kg*m).


class CliError(Exception):
    """An error that the command line reports without a traceback."""


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------

def _local_name(tag: str) -> str:
    """Return an XML tag name without its namespace."""
    return tag.rsplit("}", 1)[-1]


def _child(elem, name: str):
    if elem is None:
        return None
    for child in elem:
        if _local_name(child.tag) == name:
            return child
    return None


def _child_text(elem, name: str):
    child = _child(elem, name)
    if child is None or child.text is None:
        return None
    return child.text.strip()


def _float_or_none(value):
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _parse_time(value) -> datetime | None:
    """Parse an ISO timestamp and return a naive UTC datetime."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    text = text.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        try:
            parsed = datetime.strptime(text[:19], "%Y-%m-%dT%H:%M:%S")
        except ValueError:
            return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def _haversine_m(lat1, lon1, lat2, lon2) -> float:
    """Distance in metres between two WGS84 points."""
    f1, f2 = math.radians(lat1), math.radians(lat2)
    df = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(df / 2) ** 2 + math.cos(f1) * math.cos(f2) * math.sin(dl / 2) ** 2
    return EARTH_RADIUS_M * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def _parse_color(value: str) -> tuple:
    """Parse #RGB or #RRGGBB into an RGB tuple."""
    text = str(value).strip().lstrip("#")
    if len(text) == 3:
        text = "".join(char * 2 for char in text)
    if len(text) != 6:
        raise ValueError("Use a colour such as #FC5202.")
    try:
        return tuple(int(text[i:i + 2], 16) for i in (0, 2, 4))
    except ValueError as exc:
        raise ValueError("Use a colour such as #FC5202.") from exc


def _hex_color(color) -> str:
    return "#{:02x}{:02x}{:02x}".format(*color[:3])


# ---------------------------------------------------------------------------
# Track data
# ---------------------------------------------------------------------------

@dataclass
class TrackPoint:
    lat: float | None = None
    lon: float | None = None
    time: datetime | None = None
    elevation: float | None = None
    heart_rate: float | None = None
    recorded_distance_m: float | None = None
    gps_distance_m: float | None = None
    distance_m: float = 0.0
    recorded_speed_mps: float | None = None
    speed_mps: float | None = None


@dataclass
class RunData:
    points: list[TrackPoint] = field(default_factory=list)
    total_seconds: int = 0
    moving_seconds: int = 0
    distance_km: float = 0.0
    pace_distance_km: float = 0.0
    gps_distance_km: float | None = None
    footpod_distance_km: float | None = None
    elevation_gain_m: float | None = None
    norm_points: list[tuple[float, float]] = field(default_factory=list)
    pace_min_km_override: float | None = None
    warnings: list[str] = field(default_factory=list)
    kind: str = ""


@dataclass
class _Prepared:
    gap_s: float
    gps_total_m: float
    recorded_total_m: float
    total_seconds: int
    norm_points: list[tuple[float, float]]
    elevation_gain_m: float | None


def _time_gap_threshold(points: list[TrackPoint]) -> float:
    """Return a gap that is long for this file, with a floor of 30 seconds.

    Files with sparse sampling keep their normal distance. A long stop in a
    dense file becomes a gap that the distance and moving time can skip.
    """
    deltas = []
    previous = None
    for point in points:
        if point.time is None:
            continue
        if previous is not None:
            gap = (point.time - previous).total_seconds()
            if 0 < gap <= 3600:
                deltas.append(gap)
        previous = point.time
    if not deltas:
        return PAUSE_GAP_MIN_S
    return max(PAUSE_GAP_MIN_S, statistics.median(deltas) * 10.0)


def _compute_gps_distances(points: list[TrackPoint], gap_s: float) -> None:
    """Fill gps_distance_m. Skip pauses and impossible jumps."""
    total = 0.0
    previous = None
    for point in points:
        if point.lat is None or point.lon is None:
            continue
        if previous is not None:
            dt = None
            if point.time is not None and previous.time is not None:
                dt = (point.time - previous.time).total_seconds()
            length = _haversine_m(
                previous.lat, previous.lon, point.lat, point.lon
            )
            add = True
            if dt is not None:
                if dt > gap_s:
                    add = False
                elif dt > 0 and length / dt > MAX_GPS_SPEED_MPS:
                    add = False
            if add:
                total += length
        point.gps_distance_m = total
        previous = point


def _fix_recorded_distances(points: list[TrackPoint]) -> None:
    """Add an offset when a recorded distance starts again from zero."""
    offset = 0.0
    previous = None
    for point in points:
        if point.recorded_distance_m is None:
            continue
        if previous is not None and point.recorded_distance_m < previous - 1.0:
            offset += previous
        point.recorded_distance_m += offset
        previous = point.recorded_distance_m


def _last_distance(points: list[TrackPoint], attr: str) -> float:
    value = 0.0
    for point in points:
        current = getattr(point, attr)
        if current is not None and current > value:
            value = current
    return value


def _fill_distance_series(points: list[TrackPoint], attr: str) -> None:
    """Copy the chosen distance source into distance_m for the graph axis."""
    last = 0.0
    for point in points:
        value = getattr(point, attr)
        if value is None:
            point.distance_m = last
        else:
            point.distance_m = value
            last = value


def _compute_speeds(points: list[TrackPoint], source: str, gap_s: float) -> None:
    """Fill speed_mps from the chosen source. A pause becomes speed 0."""
    attr = "gps_distance_m" if source == "gps" else "recorded_distance_m"
    previous = None
    for point in points:
        point.speed_mps = None
        if source == "recorded" and point.recorded_speed_mps is not None:
            point.speed_mps = point.recorded_speed_mps
        current_distance = getattr(point, attr)
        if current_distance is None:
            continue
        if previous is not None:
            dt = None
            if point.time is not None and previous[1] is not None:
                dt = (point.time - previous[1]).total_seconds()
            if dt is not None:
                if dt > gap_s:
                    point.speed_mps = 0.0
                elif dt > 0:
                    point.speed_mps = max(0.0, (current_distance - previous[0]) / dt)
        previous = (current_distance, point.time)
    # Copy the first segment speed to the first point.
    if points and points[0].speed_mps is None:
        for point in points[1:]:
            if point.speed_mps is not None:
                points[0].speed_mps = point.speed_mps
                break


def _compute_moving_seconds(points: list[TrackPoint], source: str, gap_s: float) -> int:
    """Sum the time in segments that move."""
    attr = "gps_distance_m" if source == "gps" else "recorded_distance_m"
    moving = 0.0
    previous = None
    for point in points:
        current_distance = getattr(point, attr)
        if current_distance is None:
            continue
        if previous is not None:
            if point.time is not None and previous[1] is not None:
                dt = (point.time - previous[1]).total_seconds()
                if 0 < dt <= gap_s:
                    speed = max(0.0, (current_distance - previous[0]) / dt)
                    if speed >= MOVING_SPEED_MIN_MPS:
                        moving += dt
        previous = (current_distance, point.time)
    return int(round(moving))


def _prepare_points(points: list[TrackPoint], ele_band: float) -> _Prepared:
    _fix_recorded_distances(points)
    gap_s = _time_gap_threshold(points)
    _compute_gps_distances(points, gap_s)
    gps_total = _last_distance(points, "gps_distance_m")
    recorded_total = _last_distance(points, "recorded_distance_m")

    times = [point.time for point in points if point.time is not None]
    total_seconds = 0
    if len(times) >= 2:
        total_seconds = max(0, int(round((times[-1] - times[0]).total_seconds())))

    elevations = [point.elevation for point in points if point.elevation is not None]
    elevation_gain = (
        _elevation_gain_hysteresis(elevations, band=ele_band)
        if elevations else None
    )

    lats = [point.lat for point in points if point.lat is not None and point.lon is not None]
    lons = [point.lon for point in points if point.lat is not None and point.lon is not None]
    norm_points = _normalise_points(lats, lons)

    return _Prepared(
        gap_s=gap_s,
        gps_total_m=gps_total,
        recorded_total_m=recorded_total,
        total_seconds=total_seconds,
        norm_points=norm_points,
        elevation_gain_m=elevation_gain,
    )


def _pick_source(requested: str, prepared: _Prepared) -> tuple[str, float, str | None]:
    """Return (source, total_m, warning). Prefer the requested source."""
    gps = prepared.gps_total_m
    recorded = prepared.recorded_total_m
    if requested == "gps":
        if gps > 0:
            return "gps", gps, None
        if recorded > 0:
            return "recorded", recorded, "No GPS distance. The tool used the footpod distance."
        return "gps", 0.0, "No GPS distance in the file."
    if recorded > 0:
        return "recorded", recorded, None
    if gps > 0:
        return "gps", gps, "No footpod distance. The tool used the GPS distance."
    return "recorded", 0.0, "No footpod distance in the file."


def _build_run(
    points: list[TrackPoint],
    prepared: _Prepared,
    distance_source: str,
    pace_source: str,
    kind: str,
    warnings: list[str] | None = None,
) -> RunData:
    warnings = list(warnings or [])
    distance_kind, distance_m, warning = _pick_source(distance_source, prepared)
    if warning:
        warnings.append(warning)
    pace_kind, pace_m, warning = _pick_source(pace_source, prepared)
    if warning:
        warnings.append(warning)

    _fill_distance_series(points, "gps_distance_m" if distance_kind == "gps" else "recorded_distance_m")
    _compute_speeds(points, pace_kind, prepared.gap_s)
    moving_seconds = _compute_moving_seconds(points, pace_kind, prepared.gap_s)
    if moving_seconds <= 0:
        moving_seconds = prepared.total_seconds

    return RunData(
        points=points,
        total_seconds=prepared.total_seconds,
        moving_seconds=moving_seconds,
        distance_km=distance_m / 1000.0,
        pace_distance_km=pace_m / 1000.0,
        gps_distance_km=(prepared.gps_total_m / 1000.0) if prepared.gps_total_m > 0 else None,
        footpod_distance_km=(prepared.recorded_total_m / 1000.0) if prepared.recorded_total_m > 0 else None,
        elevation_gain_m=prepared.elevation_gain_m,
        norm_points=prepared.norm_points,
        warnings=list(dict.fromkeys(warnings)),
        kind=kind,
    )


# ---------------------------------------------------------------------------
# Elevation, route, and FIT helpers
# ---------------------------------------------------------------------------

def _elevation_gain_hysteresis(elevations: list, band: float) -> float:
    """Calculate total elevation gain with a hysteresis band.

    Only count a climb after the track rises at least ``band`` metres above
    the most recent low point. This matches Garmin-style filtering and
    suppresses the small height noise of a GPS track.
    """
    if not elevations:
        return 0.0
    gain = 0.0
    low = elevations[0]
    for elevation in elevations[1:]:
        if elevation < low:
            low = elevation
        elif elevation - low >= band:
            gain += elevation - low
            low = elevation
    return gain


def _normalise_points(lats, lons):
    """Map positions to [0, 1] with north up and the true shape of the track."""
    if not lats:
        return []
    lat_mid = (min(lats) + max(lats)) / 2
    k = math.cos(math.radians(lat_mid))
    xs = [lon * k for lon in lons]
    ys = list(lats)
    x0, x1 = min(xs), max(xs)
    y0, y1 = min(ys), max(ys)
    span = max(x1 - x0, y1 - y0) or 1e-9
    off_x = (1.0 - (x1 - x0) / span) / 2
    off_y = (1.0 - (y1 - y0) / span) / 2
    return [
        ((x - x0) / span + off_x, 1.0 - ((y - y0) / span + off_y))
        for x, y in zip(xs, ys)
    ]


def _fit_semicircles_to_degrees(value: float) -> float:
    return value * 180.0 / (2 ** 31)


# ---------------------------------------------------------------------------
# File readers
# ---------------------------------------------------------------------------

def parse_gpx(path: str, ele_band: float = 1.0) -> RunData:
    """Read a GPX file."""
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as exc:
        raise CliError(f"Cannot read the GPX file: {exc}") from exc

    points = []
    for elem in root.iter():
        if _local_name(elem.tag) != "trkpt":
            continue
        lat = _float_or_none(elem.attrib.get("lat"))
        lon = _float_or_none(elem.attrib.get("lon"))
        time_el = _child(elem, "time")
        ele_el = _child(elem, "ele")
        heart_rate = None
        for child in elem.iter():
            if _local_name(child.tag) in ("hr", "heartrate", "heart_rate"):
                heart_rate = _float_or_none(child.text)
                if heart_rate is not None:
                    break
        points.append(TrackPoint(
            lat=lat,
            lon=lon,
            time=_parse_time(time_el.text if time_el is not None else None),
            elevation=_float_or_none(ele_el.text if ele_el is not None else None),
            heart_rate=heart_rate,
        ))

    if not points:
        raise CliError("The GPX file has no track points.")
    prepared = _prepare_points(points, ele_band)
    return _build_run(points, prepared, "gps", "gps", "GPX")


def parse_fit(
    path: str,
    ele_band: float = 1.0,
    distance_source: str = "footpod",
    pace_source: str = "footpod",
) -> RunData:
    """Read a FIT file. The source names are gps or footpod."""
    try:
        from fitparse import FitFile
    except ImportError as exc:
        raise CliError("Missing: pip install fitparse") from exc

    try:
        fitfile = FitFile(path)
        points = []
        for message in fitfile.get_messages("record"):
            fields = {field.name: field.value for field in message}
            lat = fields.get("position_lat")
            lon = fields.get("position_long")
            if lat is not None:
                lat = _fit_semicircles_to_degrees(lat)
            if lon is not None:
                lon = _fit_semicircles_to_degrees(lon)
            elevation = fields.get("enhanced_altitude")
            if elevation is None:
                elevation = fields.get("altitude")
            speed = fields.get("enhanced_speed")
            if speed is None:
                speed = fields.get("speed")
            points.append(TrackPoint(
                lat=lat,
                lon=lon,
                time=fields.get("timestamp"),
                elevation=_float_or_none(elevation),
                heart_rate=_float_or_none(fields.get("heart_rate")),
                recorded_distance_m=_float_or_none(fields.get("distance")),
                recorded_speed_mps=_float_or_none(speed),
            ))
    except CliError:
        raise
    except Exception as exc:
        raise CliError(f"Cannot read the FIT file: {exc}") from exc

    if not points:
        raise CliError("The FIT file has no record messages.")
    prepared = _prepare_points(points, ele_band)
    internal_distance = "gps" if distance_source == "gps" else "recorded"
    internal_pace = "gps" if pace_source == "gps" else "recorded"
    return _build_run(points, prepared, internal_distance, internal_pace, "FIT")


def parse_tcx(path: str, ele_band: float = 1.0) -> RunData:
    """Read a TCX file."""
    try:
        root = ET.parse(path).getroot()
    except ET.ParseError as exc:
        raise CliError(f"Cannot read the TCX file: {exc}") from exc

    points = []
    for elem in root.iter():
        if _local_name(elem.tag) != "Trackpoint":
            continue
        position = _child(elem, "Position")
        hr_parent = _child(elem, "HeartRateBpm")
        points.append(TrackPoint(
            lat=_float_or_none(_child_text(position, "LatitudeDegrees")),
            lon=_float_or_none(_child_text(position, "LongitudeDegrees")),
            time=_parse_time(_child_text(elem, "Time")),
            elevation=_float_or_none(_child_text(elem, "AltitudeMeters")),
            heart_rate=_float_or_none(_child_text(hr_parent, "Value")),
            recorded_distance_m=_float_or_none(_child_text(elem, "DistanceMeters")),
        ))

    if not points:
        raise CliError("The TCX file has no track points.")
    prepared = _prepare_points(points, ele_band)
    source = "recorded" if prepared.recorded_total_m > 0 else "gps"
    return _build_run(points, prepared, source, source, "TCX")


def parse_file(path: Path, ele_band: float, distance_source: str, pace_source: str) -> RunData:
    suffix = path.suffix.lower()
    if suffix == ".gpx":
        return parse_gpx(str(path), ele_band=ele_band)
    if suffix == ".fit":
        return parse_fit(
            str(path),
            ele_band=ele_band,
            distance_source=distance_source,
            pace_source=pace_source,
        )
    if suffix == ".tcx":
        return parse_tcx(str(path), ele_band=ele_band)
    raise CliError(
        f"Unsupported file type '{suffix or '(none)'}'. Use GPX, FIT, or TCX."
    )


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------

def fmt_duration(seconds: int) -> str:
    hours = seconds // 3600
    minutes = (seconds % 3600) // 60
    secs = seconds % 60
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def fmt_pace_value(pace_min_unit: float | None) -> str:
    if pace_min_unit is None or pace_min_unit <= 0:
        return "--:--"
    total_seconds = int(round(pace_min_unit * 60))
    minutes, seconds = divmod(total_seconds, 60)
    return f"{minutes}:{seconds:02d}"


def fmt_pace(total_seconds: int, distance_km: float) -> str:
    """Average pace in min/km, rounded like the other pace output."""
    if total_seconds <= 0 or distance_km <= 0:
        return "--:--"
    return fmt_pace_value(total_seconds / 60.0 / distance_km)


def parse_time_input(text: str) -> int:
    parts = text.strip().split(":")
    try:
        if len(parts) == 3:
            return int(parts[0]) * 3600 + int(parts[1]) * 60 + int(parts[2])
        if len(parts) == 2:
            return int(parts[0]) * 60 + int(parts[1])
        if len(parts) == 1:
            return int(parts[0])
    except ValueError:
        pass
    raise ValueError(f"Cannot parse '{text}'. Use HH:MM:SS or MM:SS.")


# ---------------------------------------------------------------------------
# Font loading and text measurement
# ---------------------------------------------------------------------------

FONT_CANDIDATES_BOLD = [
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSansCondensed-Bold.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    "/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf",
    "/usr/share/fonts/TTF/DejaVuSans-Bold.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "C:/Windows/Fonts/arialbd.ttf",
    "C:/Windows/Fonts/segoeuib.ttf",
]
FONT_CANDIDATES_REG = [
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
    "/System/Library/Fonts/Helvetica.ttc",
    "C:/Windows/Fonts/arial.ttf",
]

_FONT_CACHE: dict[tuple[int, bool], object] = {}
_PROBE_IMAGE = Image.new("RGBA", (1, 1))
_PROBE_DRAW = ImageDraw.Draw(_PROBE_IMAGE)


def load_font(size: int, bold: bool = False):
    """Load a TrueType face. Bold falls back to any bold face on the system."""
    for path in (FONT_CANDIDATES_BOLD if bold else FONT_CANDIDATES_REG):
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            pass
    if bold:
        try:
            import subprocess
            found = subprocess.run(
                ["fc-match", "-f", "%{file}", "sans-serif:bold"],
                capture_output=True, text=True, timeout=5,
            ).stdout.strip()
            if found:
                return ImageFont.truetype(found, size)
        except Exception:
            pass
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _get_font(size: int, bold: bool):
    key = (size, bold)
    if key not in _FONT_CACHE:
        _FONT_CACHE[key] = load_font(size, bold)
    return _FONT_CACHE[key]


def _font_metrics(font, size: int) -> tuple[int, int]:
    try:
        ascent, descent = font.getmetrics()
        return ascent, descent
    except Exception:
        return size, 0


def _font_family(font) -> str:
    try:
        family, _style = font.getname()
        return family or "sans-serif"
    except Exception:
        return "sans-serif"


@dataclass
class _TextMetrics:
    width: int
    height: int
    left: int
    top: int


def _measure_text(text: str, font, outline: int = 0) -> _TextMetrics:
    left, top, right, bottom = _PROBE_DRAW.textbbox(
        (0, 0), text, font=font, stroke_width=outline
    )
    return _TextMetrics(right - left, bottom - top, left, top)


@dataclass
class TextItem:
    text: str
    x: float
    y: float
    size: int
    bold: bool
    color: tuple
    outline: int
    baseline: float
    family: str
    font: object


def _make_text(text, font, size, bold, ink_left, ink_top, color, outline):
    metrics = _measure_text(text, font, outline)
    ascent, _descent = _font_metrics(font, size)
    x = ink_left - metrics.left
    y = ink_top - metrics.top
    return TextItem(
        text=text,
        x=x,
        y=y,
        size=size,
        bold=bold,
        color=color,
        outline=outline,
        baseline=y + ascent,
        family=_font_family(font),
        font=font,
    )


# ---------------------------------------------------------------------------
# Stats and profile series
# ---------------------------------------------------------------------------

@dataclass
class Stat:
    label: str
    value: str
    unit: str


def _time_seconds(run: RunData, time_mode: str) -> int:
    if time_mode == "moving":
        return run.moving_seconds or run.total_seconds
    return run.total_seconds


def _pace_min_km(run: RunData, time_mode: str) -> float | None:
    if run.pace_min_km_override is not None:
        return run.pace_min_km_override
    seconds = _time_seconds(run, time_mode)
    if seconds <= 0 or run.pace_distance_km <= 0:
        return None
    return seconds / 60.0 / run.pace_distance_km


def _make_stats(run: RunData, units: str, metric: str, time_mode: str,
                gap_mode: str = "off") -> list[Stat]:
    imperial = units == "imperial"
    distance_factor = 1000.0 / METRES_PER_MILE if imperial else 1.0
    distance_unit = "mi" if imperial else "km"
    elevation_factor = FEET_PER_METRE if imperial else 1.0
    elevation_unit = "ft" if imperial else "m"
    seconds = _time_seconds(run, time_mode)
    distance = run.distance_km * distance_factor
    pace = _pace_min_km(run, time_mode)
    stats = []

    if distance > 0:
        stats.append(Stat("DISTANCE", f"{distance:.2f}", distance_unit))
    if seconds > 0:
        stats.append(Stat("TIME", fmt_duration(seconds), ""))

    third = None
    if metric == "speed":
        if pace is not None:
            speed = (60.0 / pace) * (0.621371 if imperial else 1.0)
            third = Stat("SPEED", f"{speed:.1f}", "mph" if imperial else "km/h")
        elif seconds > 0 and distance > 0:
            speed = distance / (seconds / 3600.0)
            third = Stat("SPEED", f"{speed:.1f}", "mph" if imperial else "km/h")
    elif pace is not None:
        shown = pace * (METRES_PER_MILE / 1000.0) if imperial else pace
        third = Stat("PACE", fmt_pace_value(shown), "/mi" if imperial else "/km")

    gap = None
    if gap_mode in ("add", "replace"):
        gap_pace = _gap_pace_min_km(run, time_mode)
        if gap_pace is not None:
            shown = gap_pace * (METRES_PER_MILE / 1000.0) if imperial else gap_pace
            gap = Stat("GAP", fmt_pace_value(shown), "/mi" if imperial else "/km")

    if third is not None and gap_mode != "replace":
        stats.append(third)
    if gap is not None:
        stats.append(gap)
    elif gap_mode == "replace" and third is not None:
        stats.append(third)

    if run.elevation_gain_m is not None:
        gain = run.elevation_gain_m * elevation_factor
        stats.append(Stat("ELEVATION", f"{gain:.0f}", elevation_unit))

    return stats


@dataclass
class ProfileSeries:
    samples: list[tuple[float, float]]
    formatter: object
    top_is_min: bool
    kind: str


def _smooth_values(values: list[float], window: int) -> list[float]:
    """Moving average, used to smooth a grade or a pace graph."""
    if window <= 1 or len(values) < 3:
        return values
    half = window // 2
    prefix = [0.0]
    for value in values:
        prefix.append(prefix[-1] + value)
    result = []
    for index in range(len(values)):
        low = max(0, index - half)
        high = min(len(values), index + half + 1)
        result.append((prefix[high] - prefix[low]) / (high - low))
    return result


def _grade_cost_factor(grade: float) -> float:
    """Return the relative running cost at a grade.

    The polynomial is the Minetti et al. (2002) energy cost of running. The
    grade is clipped at 30 % in each direction. The result divides the cost by
    the cost at zero grade, so flat ground is 1.0.
    """
    grade = max(-GAP_MAX_GRADE, min(GAP_MAX_GRADE, grade))
    cost = (
        155.4 * grade ** 5
        - 30.4 * grade ** 4
        - 43.3 * grade ** 3
        + 46.3 * grade ** 2
        + 19.5 * grade
        + MINETTI_FLAT_COST
    )
    return max(0.5, cost / MINETTI_FLAT_COST)


def _interpolate_elevation(distances: list[float], elevations: list[float],
                           position: float) -> float:
    if position <= distances[0]:
        return elevations[0]
    if position >= distances[-1]:
        return elevations[-1]
    index = bisect.bisect_left(distances, position)
    d0, d1 = distances[index - 1], distances[index]
    e0, e1 = elevations[index - 1], elevations[index]
    if d1 <= d0:
        return e1
    return e0 + (e1 - e0) * (position - d0) / (d1 - d0)


def _grade_adjusted_distance_km(run: RunData) -> float | None:
    """Return the flat-equivalent distance for the run, or None.

    The tool resamples the elevation profile every 20 m, smooths the grade over
    a short distance, and applies the Minetti cost curve. The result is the
    distance that the same effort would cover on flat ground.
    """
    samples = [
        (point.distance_m, point.elevation)
        for point in run.points
        if point.elevation is not None
    ]
    if len(samples) < 2:
        return None
    samples.sort(key=lambda item: item[0])

    cleaned = []
    for distance, elevation in samples:
        if cleaned and abs(distance - cleaned[-1][0]) < 1e-6:
            cleaned[-1] = (distance, elevation)
        else:
            cleaned.append((distance, elevation))
    if len(cleaned) < 2:
        return None

    distances = [item[0] for item in cleaned]
    elevations = [item[1] for item in cleaned]
    total_m = max(run.distance_km * 1000.0, distances[-1])
    if total_m <= 0:
        return None

    count = max(1, int(math.ceil(total_m / GAP_STEP_M)))
    positions = [min(index * GAP_STEP_M, total_m) for index in range(count + 1)]
    if positions[-1] < total_m:
        positions.append(total_m)
    profile = [
        _interpolate_elevation(distances, elevations, position)
        for position in positions
    ]

    deltas = []
    grades = []
    for index in range(1, len(positions)):
        delta = positions[index] - positions[index - 1]
        if delta <= 0:
            continue
        deltas.append(delta)
        grades.append((profile[index] - profile[index - 1]) / delta)
    if not deltas:
        return None

    smooth_m = min(GAP_SMOOTH_M, total_m / 8.0)
    half = max(0, int(smooth_m / (2 * GAP_STEP_M)))
    if half > 0:
        grades = _smooth_values(grades, 2 * half + 1)

    gap_m = sum(
        delta * _grade_cost_factor(grade)
        for delta, grade in zip(deltas, grades)
    )
    if gap_m <= 0:
        return None
    return gap_m / 1000.0


def _gap_pace_min_km(run: RunData, time_mode: str) -> float | None:
    seconds = _time_seconds(run, time_mode)
    gap_km = _grade_adjusted_distance_km(run)
    if seconds <= 0 or gap_km is None or gap_km <= 0:
        return None
    return (seconds / 60.0) / gap_km


def _profile_series(run: RunData, kind: str, units: str, metric: str) -> ProfileSeries | None:
    imperial = units == "imperial"
    samples = []
    if kind == "elevation":
        factor = FEET_PER_METRE if imperial else 1.0
        unit = "ft" if imperial else "m"
        for point in run.points:
            if point.elevation is not None:
                samples.append((point.distance_m, point.elevation * factor))
        if len(samples) < 2:
            return None
        return ProfileSeries(
            samples=samples,
            formatter=lambda value: f"{value:.0f} {unit}",
            top_is_min=False,
            kind="elevation",
        )

    if kind == "hr":
        for point in run.points:
            if point.heart_rate is not None:
                samples.append((point.distance_m, point.heart_rate))
        if len(samples) < 2:
            return None
        return ProfileSeries(
            samples=samples,
            formatter=lambda value: f"{value:.0f} bpm",
            top_is_min=False,
            kind="hr",
        )

    if kind == "pace":
        for point in run.points:
            if point.speed_mps is None or point.speed_mps < MOVING_SPEED_MIN_MPS:
                continue
            if metric == "speed":
                value = point.speed_mps * 3.6 * (0.621371 if imperial else 1.0)
                unit = "mph" if imperial else "km/h"
                samples.append((point.distance_m, value))
            else:
                value = (1000.0 / (point.speed_mps * 60.0))
                if imperial:
                    value *= METRES_PER_MILE / 1000.0
                samples.append((point.distance_m, value))
        if len(samples) < 2:
            return None
        window = max(3, min(61, (len(samples) // 30) | 1))
        if window > 1:
            smoothed = _smooth_values([sample[1] for sample in samples], window)
            samples = [
                (sample[0], value)
                for sample, value in zip(samples, smoothed)
            ]
        if metric == "speed":
            unit = "mph" if imperial else "km/h"
            return ProfileSeries(
                samples=samples,
                formatter=lambda value: f"{value:.1f} {unit}",
                top_is_min=False,
                kind="pace",
            )
        unit = "mi" if imperial else "km"
        return ProfileSeries(
            samples=samples,
            formatter=lambda value: f"{fmt_pace_value(value)} /{unit}",
            top_is_min=True,
            kind="pace",
        )

    return None


# ---------------------------------------------------------------------------
# Route and profile plans
# ---------------------------------------------------------------------------

@dataclass
class RoutePlan:
    x: int
    y: int
    w: int
    h: int
    points: list[tuple[float, float]]
    line_width: int
    accent: tuple
    start_r: int
    finish_r: int


@dataclass
class ProfilePlan:
    x: int
    y: int
    w: int
    h: int
    points: list[tuple[float, float]]
    line_width: int
    accent: tuple
    labels: list[TextItem]


def _decimate(points: list[tuple[float, float]], min_distance: float):
    if len(points) <= 2:
        return points
    out = [points[0]]
    for point in points[1:-1]:
        if math.hypot(point[0] - out[-1][0], point[1] - out[-1][1]) >= min_distance:
            out.append(point)
    out.append(points[-1])
    return out


def _bucket_samples(samples: list[tuple[float, float]], max_points: int):
    if len(samples) <= max_points:
        return samples
    xs = [sample[0] for sample in samples]
    span = max(xs) - min(xs)
    buckets = [[] for _ in range(max_points)]
    for index, (x, value) in enumerate(samples):
        if span > 0:
            bucket = int((x - min(xs)) / span * (max_points - 1))
        else:
            bucket = int(index / max(1, len(samples) - 1) * (max_points - 1))
        buckets[bucket].append((x, value))
    result = []
    for bucket in buckets:
        if not bucket:
            continue
        result.append((
            sum(item[0] for item in bucket) / len(bucket),
            sum(item[1] for item in bucket) / len(bucket),
        ))
    return result


def _build_route_plan(norm_points, box, line_width: int, accent: tuple):
    x, y, w, h = box
    margin = 0.06
    inner_w = w * (1 - 2 * margin)
    inner_h = h * (1 - 2 * margin)
    side = min(inner_w, inner_h)
    ox = w * margin + (inner_w - side) / 2
    oy = h * margin + (inner_h - side) / 2
    points = [
        (ox + nx * side, oy + ny * side)
        for nx, ny in norm_points
    ]
    points = _decimate(points, 1.0)
    if len(points) < 2:
        return None
    return RoutePlan(
        x=int(x),
        y=int(y),
        w=int(w),
        h=int(h),
        points=points,
        line_width=max(1, int(round(line_width))),
        accent=accent,
        start_r=max(8, round(max(side * 0.012, line_width * 1.2))),
        finish_r=max(10, round(max(side * 0.015, line_width * 1.5))),
    )


def _build_profile_plan(series: ProfileSeries, box, line_width: int,
                        accent: tuple, outline: int):
    x, y, w, h = box
    samples = _bucket_samples(series.samples, max(32, w // 2))
    xs = [sample[0] for sample in samples]
    values = [sample[1] for sample in samples]
    min_x, max_x = min(xs), max(xs)
    x_span = max_x - min_x
    min_v, max_v = min(values), max(values)
    v_span = max_v - min_v
    flat = v_span <= 1e-9

    label_size = max(10, h // 10)
    label_font = _get_font(label_size, True)
    sample_text = series.formatter(max_v)
    label_metrics = _measure_text(sample_text, label_font, outline)
    margin_x = max(4, int(w * 0.04))
    margin_top = label_metrics.height + max(4, h // 30)
    margin_bottom = label_metrics.height + max(6, h // 12)
    inner_w = max(1, w - 2 * margin_x)
    inner_h = max(1, h - margin_top - margin_bottom)

    def to_local(index: int, value: float):
        if x_span > 0:
            nx = (xs[index] - min_x) / x_span
        else:
            nx = index / max(1, len(samples) - 1)
        if flat:
            ny = 0.5
        elif series.top_is_min:
            # Pace: the fastest (lowest) value belongs at the top.
            ny = (value - min_v) / v_span
        else:
            # Elevation, heart rate, and speed: the highest value at the top.
            ny = 1.0 - (value - min_v) / v_span
        return margin_x + nx * inner_w, margin_top + ny * inner_h

    points = [to_local(index, value) for index, value in enumerate(values)]
    labels = []

    def place_label(text, px, py, above: bool):
        metrics = _measure_text(text, label_font, outline)
        left = px - metrics.width / 2
        top = py - metrics.height - 3 if above else py + 3
        left = max(2, min(left, w - metrics.width - 2))
        top = max(2, min(top, h - metrics.height - 2))
        labels.append(_make_text(
            text, label_font, label_size, True,
            x + left, y + top, (255, 255, 255, 255), outline,
        ))

    if not flat:
        top_value = min_v if series.top_is_min else max_v
        bottom_value = max_v if series.top_is_min else min_v
        top_index = values.index(top_value)
        bottom_index = values.index(bottom_value)
        place_label(series.formatter(top_value), *points[top_index], above=True)
        place_label(series.formatter(bottom_value), *points[bottom_index], above=False)
    else:
        place_label(series.formatter(max_v), *points[len(points) // 2], above=True)

    return ProfilePlan(
        x=int(x),
        y=int(y),
        w=int(w),
        h=int(h),
        points=points,
        line_width=max(1, int(round(line_width))),
        accent=accent,
        labels=labels,
    )


# ---------------------------------------------------------------------------
# PNG rendering
# ---------------------------------------------------------------------------

def _supersample(width: int, height: int, base: int) -> int:
    area = max(1, width * height)
    return max(1, min(base, int(math.sqrt(MAX_LAYER_PIXELS / area))))


def _render_route_png(plan: RoutePlan) -> Image.Image:
    scale = _supersample(plan.w, plan.h, 10)
    layer = Image.new("RGBA", (plan.w * scale, plan.h * scale), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    points = [(px * scale, py * scale) for px, py in plan.points]
    line_width = max(1, plan.line_width * scale)
    draw.line(
        points,
        fill=(0, 0, 0, 55),
        width=line_width + max(1, scale),
        joint="curve",
    )
    draw.line(
        points,
        fill=(*plan.accent, 255),
        width=line_width,
        joint="curve",
    )

    # Start marker.
    cx, cy = points[0]
    radius = plan.start_r * scale
    draw.ellipse(
        [cx - radius, cy - radius, cx + radius, cy + radius],
        fill=(0, 0, 0, 230),
    )
    inner = radius - max(3 * scale, radius // 3)
    draw.ellipse(
        [cx - inner, cy - inner, cx + inner, cy + inner],
        fill=(255, 255, 255, 255),
    )

    # Finish marker: a checkered disc with a white rim.
    cx, cy = points[-1]
    radius = plan.finish_r * scale
    size = 2 * radius + 1
    grid = 3
    tile = size / grid
    plate = Image.new("RGBA", (int(size), int(size)), (255, 255, 255, 255))
    plate_draw = ImageDraw.Draw(plate)
    for i in range(grid):
        for j in range(grid):
            if (i + j) % 2:
                plate_draw.rectangle(
                    [i * tile, j * tile, (i + 1) * tile - 1, (j + 1) * tile - 1],
                    fill=(0, 0, 0, 255),
                )
    mask = Image.new("L", (int(size), int(size)), 0)
    ImageDraw.Draw(mask).ellipse([0, 0, size - 1, size - 1], fill=255)
    left = int(round(cx - radius))
    top = int(round(cy - radius))
    rim = max(2 * scale, radius // 6)
    draw.ellipse(
        [left - rim, top - rim, left + size + rim - 1, top + size + rim - 1],
        fill=(255, 255, 255, 255),
    )
    layer.paste(plate, (left, top), mask)
    draw.ellipse(
        [left, top, left + size - 1, top + size - 1],
        outline=(0, 0, 0, 255),
        width=max(2, radius // 8),
    )

    return layer.resize((plan.w, plan.h), Image.LANCZOS)


def _render_profile_png(plan: ProfilePlan) -> Image.Image:
    scale = _supersample(plan.w, plan.h, 12)
    layer = Image.new("RGBA", (plan.w * scale, plan.h * scale), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    points = [(px * scale, py * scale) for px, py in plan.points]
    line_width = max(1, plan.line_width * scale)
    draw.line(
        points,
        fill=(0, 0, 0, 55),
        width=line_width + max(1, scale),
        joint="curve",
    )
    draw.line(
        points,
        fill=(*plan.accent, 255),
        width=line_width,
        joint="curve",
    )
    return layer.resize((plan.w, plan.h), Image.LANCZOS)


def _draw_text_png(draw, item: TextItem) -> None:
    draw.text(
        (item.x, item.y),
        item.text,
        font=item.font,
        fill=item.color,
        stroke_width=max(0, item.outline),
        stroke_fill=(0, 0, 0, 255),
    )


@dataclass
class CardLayout:
    width: int
    height: int
    texts: list[TextItem]
    route: RoutePlan | None
    profile: ProfilePlan | None
    separator: tuple | None
    warnings: list[str]


def render_card_png(layout: CardLayout) -> Image.Image:
    canvas = Image.new("RGBA", (layout.width, layout.height), (0, 0, 0, 0))
    if layout.route is not None:
        route_image = _render_route_png(layout.route)
        canvas.alpha_composite(route_image, (layout.route.x, layout.route.y))
    if layout.profile is not None:
        profile_image = _render_profile_png(layout.profile)
        canvas.alpha_composite(profile_image, (layout.profile.x, layout.profile.y))
    draw = ImageDraw.Draw(canvas)
    if layout.separator is not None:
        draw.line(
            layout.separator,
            fill=(255, 255, 255, 80),
            width=1,
        )
    for item in layout.texts:
        _draw_text_png(draw, item)
    return canvas


# ---------------------------------------------------------------------------
# Layout
# ---------------------------------------------------------------------------

def _stat_heights(stats, value_font, label_font, unit_font, outline, line_gap):
    heights = []
    for stat in stats:
        label = _measure_text(stat.label, label_font, outline)
        value = _measure_text(stat.value, value_font, outline)
        unit = _measure_text(stat.unit, unit_font, outline) if stat.unit else None
        heights.append(label.height + line_gap + max(value.height, unit.height if unit else 0))
    return heights


def _place_stat(texts, stat, cell_left, cell_width, ink_top,
                value_font, label_font, unit_font, value_size, label_size,
                unit_size, outline, line_gap, unit_gap):
    label = _measure_text(stat.label, label_font, outline)
    label_left = cell_left + (cell_width - label.width) / 2
    texts.append(_make_text(
        stat.label, label_font, label_size, True,
        label_left, ink_top, (255, 255, 255, 255), outline,
    ))
    value_top = ink_top + label.height + line_gap
    value = _measure_text(stat.value, value_font, outline)
    unit = _measure_text(stat.unit, unit_font, outline) if stat.unit else None
    group_width = value.width + (unit_gap + unit.width if unit else 0)
    value_left = cell_left + (cell_width - group_width) / 2
    texts.append(_make_text(
        stat.value, value_font, value_size, True,
        value_left, value_top, (255, 255, 255, 255), outline,
    ))
    if unit is not None:
        unit_left = value_left + value.width + unit_gap
        unit_top = value_top + value.height - unit.height
        texts.append(_make_text(
            stat.unit, unit_font, unit_size, True,
            unit_left, unit_top, (255, 255, 255, 200), outline,
        ))
    return label.height + line_gap + max(value.height, unit.height if unit else 0)


def _line_width_for(width: int, requested: int | None) -> int:
    if requested is not None:
        return max(1, int(requested))
    # Keep the line visible on a large card without making it heavy on a
    # banner. The square-root growth is a compromise between the two.
    return max(4, int(round(9 * math.sqrt(max(1, width) / 1200))))


def _layout_vertical(run: RunData, stats: list[Stat], series: ProfileSeries | None,
                     width: int | None, height: int | None, outline: int,
                     line_width: int | None, accent: tuple, warnings: list[str]):
    canvas_w = width or 1200
    pad = max(16, canvas_w // 24)
    value_size = max(32, canvas_w // 8)
    label_size = max(12, canvas_w // 30)
    unit_size = max(14, canvas_w // 22)
    line_gap = max(6, pad // 4)
    stat_gap = pad * 2
    unit_gap = max(4, pad // 3)

    value_font = _get_font(value_size, True)
    label_font = _get_font(label_size, True)
    unit_font = _get_font(unit_size, True)
    heights = _stat_heights(stats, value_font, label_font, unit_font, outline, line_gap)

    has_route = len(run.norm_points) >= 2
    has_profile = series is not None
    route_h = canvas_w if has_route else 0
    profile_h = canvas_w // 3 if has_profile else 0

    natural_h = (
        pad
        + sum(heights)
        + stat_gap * max(0, len(stats) - 1)
        + (pad // 2 + route_h if has_route else 0)
        + (pad + profile_h if has_profile else 0)
        + pad
    )

    offset = 0
    canvas_h = natural_h
    if height is not None:
        if height >= natural_h:
            canvas_h = height
            offset = (height - natural_h) // 2
        else:
            warnings.append(
                f"The content needs {natural_h} px. The requested {height} px "
                f"would clip it, so the card uses {natural_h} px. Use --preset "
                f"for a compact card."
            )

    texts = []
    y = pad + offset
    for index, stat in enumerate(stats):
        value = _measure_text(stat.value, value_font, outline)
        unit = _measure_text(stat.unit, unit_font, outline) if stat.unit else None
        group_width = value.width + (unit_gap + unit.width if unit else 0)
        cell_width = max(group_width, _measure_text(stat.label, label_font, outline).width)
        cell_left = (canvas_w - cell_width) / 2
        _place_stat(
            texts, stat, cell_left, cell_width, y,
            value_font, label_font, unit_font, value_size, label_size,
            unit_size, outline, line_gap, unit_gap,
        )
        y += heights[index]
        if index < len(stats) - 1:
            y += stat_gap

    text_width = canvas_w - 2 * pad
    line_px = _line_width_for(canvas_w, line_width)
    route = None
    profile = None
    if has_route:
        y += pad // 2
        route = _build_route_plan(
            run.norm_points, (pad, y, text_width, route_h), line_px, accent,
        )
        y += route_h
    if has_profile:
        y += pad
        profile = _build_profile_plan(
            series, (pad, y, text_width, profile_h), line_px, accent, outline,
        )
        if profile is not None:
            texts.extend(profile.labels)

    return CardLayout(
        width=canvas_w,
        height=canvas_h,
        texts=texts,
        route=route,
        profile=profile,
        separator=None,
        warnings=warnings,
    )


def _layout_preset(run: RunData, stats: list[Stat], series: ProfileSeries | None,
                   preset: str, outline: int, line_width: int | None,
                   accent: tuple, warnings: list[str]):
    canvas_w, canvas_h = PRESETS[preset]
    pad = max(24, round(canvas_w * 0.045))
    value_size = max(48, round(canvas_w * 0.10))
    label_size = max(16, round(canvas_w * 0.028))
    unit_size = max(20, round(canvas_w * 0.038))
    line_gap = max(8, round(pad * 0.30))
    stat_gap = max(12, round(pad * 0.60))
    col_gap = max(16, round(pad * 0.80))
    unit_gap = max(6, round(pad * 0.22))

    value_font = _get_font(value_size, True)
    label_font = _get_font(label_size, True)
    unit_font = _get_font(unit_size, True)
    heights = _stat_heights(stats, value_font, label_font, unit_font, outline, line_gap)

    has_route = len(run.norm_points) >= 2
    has_profile = series is not None
    content_w = canvas_w - 2 * pad

    rows = [list(range(i, min(i + 2, len(stats)))) for i in range(0, len(stats), 2)]
    row_heights = [
        max((heights[index] for index in row), default=0)
        for row in rows
    ]
    stats_h = sum(row_heights) + stat_gap * max(0, len(rows) - 1)

    gap_after_stats = pad
    gap_between = max(8, round(pad * 0.6))
    fixed = pad * 2 + stats_h + gap_after_stats
    if has_route and has_profile:
        fixed += gap_between
    available = canvas_h - fixed

    route_h = 0
    profile_h = 0
    if has_route and has_profile:
        min_graph = max(120, round(canvas_h * 0.14))
        route_h = min(content_w, max(0, available - min_graph))
        profile_h = min(canvas_w // 3, max(0, available - route_h))
    elif has_route:
        route_h = min(content_w, max(0, available))
    elif has_profile:
        profile_h = min(canvas_w // 3, max(0, available))

    leftover = max(0, available - route_h - profile_h)
    if available < 0:
        warnings.append(
            f"The preset '{preset}' is too small for the content. "
            f"The card uses its natural height."
        )
        fallback = _layout_vertical(
            run, stats, series, canvas_w, None, outline, line_width, accent, warnings,
        )
        return fallback

    texts = []
    y = pad + leftover // 2
    for row, row_h in zip(rows, row_heights):
        cell_count = len(row)
        if cell_count == 1:
            cell_w = content_w
            cell_x = pad
        else:
            cell_w = (content_w - col_gap) // 2
            cell_x = pad
        for position, stat_index in enumerate(row):
            cell_height = heights[stat_index]
            top = y + (row_h - cell_height) // 2
            left = cell_x + position * (cell_w + col_gap)
            _place_stat(
                texts, stats[stat_index], left, cell_w, top,
                value_font, label_font, unit_font, value_size, label_size,
                unit_size, outline, line_gap, unit_gap,
            )
        y += row_h + stat_gap

    y = pad + leftover // 2 + stats_h + gap_after_stats
    line_px = _line_width_for(canvas_w, line_width)
    route = None
    profile = None
    if has_route:
        route = _build_route_plan(
            run.norm_points, (pad, y, content_w, route_h), line_px, accent,
        )
        y += route_h
    if has_profile:
        if has_route:
            y += gap_between
        profile = _build_profile_plan(
            series, (pad, y, content_w, profile_h), line_px, accent, outline,
        )
        if profile is not None:
            texts.extend(profile.labels)

    return CardLayout(
        width=canvas_w,
        height=canvas_h,
        texts=texts,
        route=route,
        profile=profile,
        separator=None,
        warnings=warnings,
    )


def _layout_horizontal(run: RunData, stats: list[Stat], series: ProfileSeries | None,
                       width: int | None, height: int | None, outline: int,
                       line_width: int | None, accent: tuple, warnings: list[str]):
    canvas_w = width or 3200
    pad = max(12, canvas_w // 60)
    value_size = max(32, canvas_w // 18)
    label_size = max(11, canvas_w // 68)
    unit_size = max(12, canvas_w // 50)
    line_gap = max(4, pad // 4)
    stat_gap = pad * 2
    unit_gap = max(4, pad // 3)

    value_font = _get_font(value_size, True)
    label_font = _get_font(label_size, True)
    unit_font = _get_font(unit_size, True)
    heights = _stat_heights(stats, value_font, label_font, unit_font, outline, line_gap)

    widths = []
    for stat in stats:
        label = _measure_text(stat.label, label_font, outline)
        value = _measure_text(stat.value, value_font, outline)
        unit = _measure_text(stat.unit, unit_font, outline) if stat.unit else None
        widths.append(max(
            label.width,
            value.width + (unit_gap + unit.width if unit else 0),
        ))

    max_stat_h = max(heights) if heights else 0
    natural_row_h = max_stat_h + 2 * pad
    row_h = natural_row_h
    if height is not None:
        if height >= natural_row_h:
            row_h = height
        else:
            warnings.append(
                f"The stats row needs {natural_row_h} px. The requested "
                f"{height} px would clip it, so the row uses {natural_row_h} px."
            )

    has_route = len(run.norm_points) >= 2
    has_profile = series is not None

    profile_h = row_h // 2 if has_profile else 0
    canvas_h = row_h + (pad + profile_h + pad if has_profile else 0)

    texts = []
    x = pad
    for index, stat in enumerate(stats):
        block_h = heights[index]
        top = (row_h - block_h) // 2
        _place_stat(
            texts, stat, x, widths[index], top,
            value_font, label_font, unit_font, value_size, label_size,
            unit_size, outline, line_gap, unit_gap,
        )
        x += widths[index] + stat_gap

    separator = None
    if has_route:
        separator_x = x - pad // 2
        separator = ((separator_x, pad), (separator_x, row_h - pad))

    line_px = _line_width_for(canvas_w, line_width)
    route = None
    profile = None
    if has_route:
        route = _build_route_plan(
            run.norm_points,
            (x, 0, canvas_w - x - pad, row_h),
            line_px,
            accent,
        )
    if has_profile:
        profile = _build_profile_plan(
            series,
            (pad, row_h + pad, canvas_w - 2 * pad, profile_h),
            line_px,
            accent,
            outline,
        )
        if profile is not None:
            texts.extend(profile.labels)

    return CardLayout(
        width=canvas_w,
        height=canvas_h,
        texts=texts,
        route=route,
        profile=profile,
        separator=separator,
        warnings=warnings,
    )


def build_layout(
    run: RunData,
    *,
    layout: str = "v",
    width: int | None = None,
    height: int | None = None,
    preset: str | None = None,
    units: str = "metric",
    metric: str = "pace",
    time_mode: str = "elapsed",
    outline_width: int = 0,
    accent: tuple = ACCENT_DEFAULT_RGB,
    line_width: int | None = None,
    graph: str = "elevation",
    gap_mode: str = "off",
) -> CardLayout:
    warnings = list(run.warnings)
    stats = _make_stats(run, units, metric, time_mode, gap_mode)
    series = _profile_series(run, graph, units, metric)
    if series is None and graph == "elevation":
        warnings.append("No elevation data. The elevation graph is skipped.")
    elif series is None and graph == "hr":
        warnings.append("No heart rate data. The heart rate graph is skipped.")
    elif series is None and graph == "pace":
        warnings.append("No pace data. The pace graph is skipped.")

    if gap_mode in ("add", "replace") and _gap_pace_min_km(run, time_mode) is None:
        if gap_mode == "replace":
            warnings.append(
                "Grade-adjusted pace needs elevation data. "
                "The card keeps the normal pace or speed."
            )
        else:
            warnings.append(
                "Grade-adjusted pace needs elevation data. "
                "The GAP stat is skipped."
            )

    if not stats and len(run.norm_points) < 2 and series is None:
        raise CliError("The file has no data to draw.")

    if preset is not None:
        return _layout_preset(
            run, stats, series, preset, outline_width, line_width,
            accent, warnings,
        )
    if layout == "h":
        return _layout_horizontal(
            run, stats, series, width, height, outline_width, line_width,
            accent, warnings,
        )
    return _layout_vertical(
        run, stats, series, width, height, outline_width, line_width,
        accent, warnings,
    )


# ---------------------------------------------------------------------------
# SVG rendering
# ---------------------------------------------------------------------------

def _svg_text(item: TextItem) -> str:
    family = item.family.replace('"', "").replace("&", "and")
    attrs = [
        f'x="{item.x:.2f}"',
        f'y="{item.baseline:.2f}"',
        f'font-family="{family}, DejaVu Sans, Arial, Helvetica, sans-serif"',
        f'font-size="{item.size}"',
        f'font-weight="{"bold" if item.bold else "normal"}"',
        f'fill="{_hex_color(item.color)}"',
    ]
    if len(item.color) > 3 and item.color[3] < 255:
        attrs.append(f'fill-opacity="{item.color[3] / 255:.3f}"')
    if item.outline > 0:
        attrs.append(
            f'stroke="#000000" stroke-width="{item.outline * 2}" '
            f'paint-order="stroke" stroke-linejoin="round"'
        )
    return f'<text {" ".join(attrs)}>{escape(item.text)}</text>'


def _svg_route(plan: RoutePlan) -> list[str]:
    parts = [f'<g transform="translate({plan.x},{plan.y})">']
    points = " ".join(f"{x:.2f},{y:.2f}" for x, y in plan.points)
    parts.append(
        f'<polyline points="{points}" fill="none" stroke="#000000" '
        f'stroke-opacity="0.22" stroke-width="{plan.line_width + 1}" '
        f'stroke-linecap="round" stroke-linejoin="round"/>'
    )
    parts.append(
        f'<polyline points="{points}" fill="none" '
        f'stroke="{_hex_color(plan.accent)}" '
        f'stroke-width="{plan.line_width}" '
        f'stroke-linecap="round" stroke-linejoin="round"/>'
    )

    cx, cy = plan.points[0]
    parts.append(
        f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="{plan.start_r}" '
        f'fill="#000000" fill-opacity="0.90"/>'
    )
    inner = max(1, plan.start_r - max(3, plan.start_r // 3))
    parts.append(
        f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="{inner}" fill="#ffffff"/>'
    )

    cx, cy = plan.points[-1]
    radius = plan.finish_r
    left = cx - radius
    top = cy - radius
    size = 2 * radius
    tile = size / 3
    rim = max(1, radius // 6)
    parts.append(
        f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="{radius + rim}" fill="#ffffff"/>'
    )
    parts.append(
        f'<clipPath id="finish-checker"><circle cx="{cx:.2f}" '
        f'cy="{cy:.2f}" r="{radius}"/></clipPath>'
    )
    parts.append('<g clip-path="url(#finish-checker)">')
    parts.append(
        f'<rect x="{left:.2f}" y="{top:.2f}" width="{size:.2f}" '
        f'height="{size:.2f}" fill="#ffffff"/>'
    )
    for i in range(3):
        for j in range(3):
            if (i + j) % 2:
                parts.append(
                    f'<rect x="{left + i * tile:.2f}" '
                    f'y="{top + j * tile:.2f}" width="{tile:.2f}" '
                    f'height="{tile:.2f}" fill="#000000"/>'
                )
    parts.append("</g>")
    parts.append(
        f'<circle cx="{cx:.2f}" cy="{cy:.2f}" r="{radius}" fill="none" '
        f'stroke="#000000" stroke-width="{max(1, radius / 8):.2f}"/>'
    )
    parts.append("</g>")
    return parts


def _svg_profile(plan: ProfilePlan) -> list[str]:
    parts = [f'<g transform="translate({plan.x},{plan.y})">']
    points = " ".join(f"{x:.2f},{y:.2f}" for x, y in plan.points)
    parts.append(
        f'<polyline points="{points}" fill="none" stroke="#000000" '
        f'stroke-opacity="0.22" stroke-width="{plan.line_width + 1}" '
        f'stroke-linecap="round" stroke-linejoin="round"/>'
    )
    parts.append(
        f'<polyline points="{points}" fill="none" '
        f'stroke="{_hex_color(plan.accent)}" '
        f'stroke-width="{plan.line_width}" '
        f'stroke-linecap="round" stroke-linejoin="round"/>'
    )
    parts.append("</g>")
    return parts


def _background_svg(path: Path, blur: float):
    try:
        with Image.open(path) as source:
            image = source.convert("RGB")
            if blur > 0:
                image = image.filter(ImageFilter.GaussianBlur(blur))
            width, height = image.size
            buffer = io.BytesIO()
            image.save(buffer, "JPEG", quality=90, optimize=True)
    except OSError as exc:
        raise CliError(f"Cannot read the background image: {exc}") from exc
    data = base64.b64encode(buffer.getvalue()).decode("ascii")
    return width, height, data


def _place_card(frame_w: int, frame_h: int, card_w: int, card_h: int,
                position: str):
    aspect = card_w / max(1, card_h)
    width_share = 0.55 if aspect < 0.9 else 0.94
    scale = min(
        0.88 * frame_h / max(1, card_h),
        width_share * frame_w / max(1, card_w),
        1.0,
    )
    width = round(card_w * scale)
    height = round(card_h * scale)
    margin = round(frame_w * 0.02)
    if position == "right":
        x = frame_w - width - margin
    elif position == "center":
        x = (frame_w - width) // 2
    else:
        x = margin
    y = (frame_h - height) // 2
    return x, y, scale


def render_svg(layout: CardLayout, background: Path | None = None,
               position: str = "left", blur: float = 0.0) -> str:
    if background is not None:
        frame_w, frame_h, data = _background_svg(background, blur)
        x, y, scale = _place_card(frame_w, frame_h, layout.width, layout.height, position)
        width, height = frame_w, frame_h
        image = (
            f'<image x="0" y="0" width="{frame_w}" height="{frame_h}" '
            f'href="data:image/jpeg;base64,{data}"/>'
        )
        group = f'<g transform="translate({x},{y}) scale({scale:.5f})">'
    else:
        width, height = layout.width, layout.height
        image = ""
        group = "<g>"

    parts = [
        '<?xml version="1.0" encoding="UTF-8"?>',
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" '
        f'height="{height}" viewBox="0 0 {width} {height}">',
    ]
    if image:
        parts.append(image)
    parts.append(group)
    if layout.route is not None:
        parts.extend(_svg_route(layout.route))
    if layout.profile is not None:
        parts.extend(_svg_profile(layout.profile))
    if layout.separator is not None:
        (x1, y1), (x2, y2) = layout.separator
        parts.append(
            f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" '
            f'stroke="#ffffff" stroke-opacity="0.31" stroke-width="1"/>'
        )
    for item in layout.texts:
        parts.append(_svg_text(item))
    parts.append("</g>")
    parts.append("</svg>")
    return "\n".join(parts)


# ---------------------------------------------------------------------------
# Public card functions
# ---------------------------------------------------------------------------

def _run_from_values(total_seconds: int, distance_km: float,
                     elevation_gain_m: float | None, norm_points,
                     elevations, pace_min_km: float | None,
                     heart_rates=None) -> RunData:
    elevations = list(elevations or [])
    heart_rates = list(heart_rates or [])
    count = max(len(elevations), len(heart_rates))
    points = []
    if count:
        total_m = max(0.0, distance_km) * 1000.0
        speed = 1000.0 / (pace_min_km * 60.0) if pace_min_km else None
        for index in range(count):
            fraction = index / (count - 1) if count > 1 else 0.0
            points.append(TrackPoint(
                elevation=elevations[index] if index < len(elevations) else None,
                heart_rate=heart_rates[index] if index < len(heart_rates) else None,
                distance_m=total_m * fraction,
                speed_mps=speed,
            ))
    return RunData(
        points=points,
        total_seconds=total_seconds,
        moving_seconds=total_seconds,
        distance_km=distance_km,
        pace_distance_km=distance_km,
        elevation_gain_m=elevation_gain_m,
        norm_points=list(norm_points or []),
        pace_min_km_override=pace_min_km,
        kind="card",
    )


def generate_card(
    total_seconds: int,
    distance_km: float,
    elevation_gain_m: float | None = 0.0,
    norm_points=None,
    elevations=None,
    layout: str = "v",
    width: int | None = None,
    height: int | None = None,
    output: str = "running_card.png",
    pace_min_km: float | None = None,
    metric: str = "pace",
    outline_width: int = 0,
    units: str = "metric",
    time_mode: str = "elapsed",
    graph: str = "elevation",
    gap_mode: str = "off",
    accent=DEFAULT_ACCENT,
    line_width: int | None = None,
    heart_rates=None,
    preset: str | None = None,
):
    """Build one card from already-known values and save it as PNG."""
    if metric not in ("pace", "speed"):
        raise ValueError(f"Unknown metric '{metric}'. Use 'pace' or 'speed'.")
    if layout not in ("v", "h"):
        raise ValueError(f"Unknown layout '{layout}'. Use 'v' or 'h'.")
    if preset is not None and preset not in PRESETS:
        raise ValueError(f"Unknown preset '{preset}'.")
    if gap_mode not in GAP_MODES:
        raise ValueError(f"Unknown gap mode '{gap_mode}'. Use off, add, or replace.")
    accent_rgb = _parse_color(accent) if isinstance(accent, str) else tuple(accent)
    run = _run_from_values(
        total_seconds, distance_km, elevation_gain_m, norm_points,
        elevations, pace_min_km, heart_rates,
    )
    card = build_layout(
        run,
        layout=layout,
        width=width,
        height=height,
        preset=preset,
        units=units,
        metric=metric,
        time_mode=time_mode,
        outline_width=outline_width,
        accent=accent_rgb,
        line_width=line_width,
        graph=graph,
        gap_mode=gap_mode,
    )
    for warning in card.warnings:
        print(f"Warning: {warning}")
    image = render_card_png(card)
    image.save(output, "PNG")
    print(f"Saved: {output}  ({image.width}×{image.height} px)")


# ---------------------------------------------------------------------------
# Background compositing
# ---------------------------------------------------------------------------

def _composite_background(card: Image.Image, background: Path,
                          position: str, blur: float) -> Image.Image:
    try:
        with Image.open(background) as source:
            frame = source.convert("RGB")
            if blur > 0:
                frame = frame.filter(ImageFilter.GaussianBlur(blur))
            frame = frame.convert("RGBA")
    except OSError as exc:
        raise CliError(f"Cannot read the background image: {exc}") from exc

    x, y, scale = _place_card(frame.width, frame.height, card.width, card.height, position)
    if scale != 1.0:
        size = (max(1, round(card.width * scale)), max(1, round(card.height * scale)))
        card = card.resize(size, Image.LANCZOS)
    frame.alpha_composite(card, (x, y))
    return frame.convert("RGB")


# ---------------------------------------------------------------------------
# Interactive prompt
# ---------------------------------------------------------------------------

def enable_line_editing() -> None:
    """Python gives scripts readline editing only when interactive."""
    try:
        import readline
    except ImportError:
        return
    readline.parse_and_bind(r'"\C-h": unix-word-rubout')
    readline.parse_and_bind(r'"\C-w": unix-word-rubout')


def prompt_manual(units: str = "metric") -> RunData:
    enable_line_editing()
    imperial = units == "imperial"
    distance_unit = "mi" if imperial else "km"
    elevation_unit = "ft" if imperial else "m"
    print("\nRunning Card Generator")
    while True:
        text = input("Total time (HH:MM:SS or MM:SS): ").strip()
        try:
            total_seconds = parse_time_input(text)
            break
        except ValueError as exc:
            print(f"  {exc}")
    while True:
        text = input(f"Distance ({distance_unit}): ").strip().replace(",", ".")
        try:
            distance = float(text)
            break
        except ValueError:
            print("  Please enter a number, e.g. 10.5")
    while True:
        text = input(f"Elevation gain ({elevation_unit}) [0]: ").strip().replace(",", ".")
        if text == "":
            elevation = 0.0
            break
        try:
            elevation = float(text)
            break
        except ValueError:
            print("  Please enter a number, e.g. 320")
    distance_km = distance * (METRES_PER_MILE / 1000.0) if imperial else distance
    elevation_m = elevation / FEET_PER_METRE if imperial else elevation
    return RunData(
        total_seconds=total_seconds,
        moving_seconds=total_seconds,
        distance_km=distance_km,
        pace_distance_km=distance_km,
        elevation_gain_m=elevation_m,
        kind="manual",
    )


# ---------------------------------------------------------------------------
# CLI helpers
# ---------------------------------------------------------------------------

def _positive_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Enter a whole number.") from exc
    if number <= 0:
        raise argparse.ArgumentTypeError("Enter a number greater than zero.")
    return number


def _non_negative_int(value: str) -> int:
    try:
        number = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Enter a whole number.") from exc
    if number < 0:
        raise argparse.ArgumentTypeError("Enter zero or a larger number.")
    return number


def _non_negative_float(value: str) -> float:
    try:
        number = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("Enter a number.") from exc
    if number < 0:
        raise argparse.ArgumentTypeError("Enter zero or a larger number.")
    return number


def _color_arg(value: str) -> tuple:
    try:
        return _parse_color(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Generate a transparent-background running card.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
        allow_abbrev=False,
    )
    parser.add_argument(
        "input", metavar="FILE", nargs="?",
        help="GPX, FIT, or TCX file, a directory, or a glob. "
             "When you omit it, the tool asks for the stats by hand.",
    )
    parser.add_argument(
        "--distance-source", default=None, choices=["gps", "footpod"],
        help="Distance source for FIT files (default: footpod)",
    )
    parser.add_argument(
        "--pace-source", default=None, choices=["gps", "footpod"],
        help="Pace source for FIT files (default: footpod)",
    )
    parser.add_argument(
        "--time", default="elapsed", choices=TIME_MODES, dest="time_mode",
        help="Show elapsed or moving time (default: elapsed)",
    )
    parser.add_argument(
        "--metric", default="pace", choices=["pace", "speed"],
        help="Show pace in min/km (default) or speed in km/h",
    )
    parser.add_argument(
        "--units", default="metric", choices=UNIT_SYSTEMS,
        help="Metric or imperial units (default: metric)",
    )
    parser.add_argument(
        "--layout", metavar="v|h", default="v", choices=["v", "h"],
        help="Vertical (v) or horizontal (h) layout",
    )
    parser.add_argument("--width", metavar="PX", type=_positive_int,
                        help="Canvas width in pixels")
    parser.add_argument("--height", metavar="PX", type=_positive_int,
                        help="Canvas height in pixels")
    parser.add_argument(
        "--preset", choices=sorted(PRESETS),
        help="Social canvas: square (1080×1080), portrait (1080×1350), "
             "or story (1080×1920)",
    )
    parser.add_argument(
        "--outline-width", "--outline", metavar="PX", type=_non_negative_int,
        default=0, dest="outline_width",
        help="Text outline width in pixels (default: 0; 0 disables)",
    )
    parser.add_argument(
        "--ele-band", metavar="M", type=_non_negative_float, default=1.0,
        dest="ele_band",
        help="Elevation hysteresis band in metres (default 1.0; 8.0 is stronger)",
    )
    parser.add_argument(
        "--accent", metavar="HEX", type=_color_arg, default=ACCENT_DEFAULT_RGB,
        help=f"Route and graph colour (default: {DEFAULT_ACCENT})",
    )
    parser.add_argument(
        "--line-width", metavar="PX", type=_positive_int, default=None,
        help="Route and graph line width (default: grows with the card width)",
    )
    parser.add_argument(
        "--graph", default="elevation", choices=GRAPH_KINDS,
        help="Profile graph: elevation (default), hr, or pace",
    )
    parser.add_argument(
        "--gap", default="off", choices=GAP_MODES,
        help="Grade-adjusted pace: off (default), add, or replace",
    )
    parser.add_argument(
        "--background", metavar="PATH", default=None,
        help="Photo to put the card on",
    )
    parser.add_argument(
        "--position", default="left", choices=["left", "right", "center"],
        help="Card position on the background (default: left)",
    )
    parser.add_argument(
        "--blur", metavar="PX", type=_non_negative_float, default=0.0,
        help="Blur the background with this radius (default: 0)",
    )
    parser.add_argument(
        "--format", metavar="FMT", choices=["png", "jpg", "svg"], default=None,
        help="Output format: png, jpg, or svg. The output suffix also sets it.",
    )
    parser.add_argument(
        "--output", metavar="PATH", default=None,
        help="Output path or directory (default: input name with a new ending)",
    )
    return parser


def _resolve_format(args) -> str:
    requested = None
    if args.format == "jpg":
        requested = "jpeg"
    elif args.format is not None:
        requested = args.format

    inferred = None
    if args.output and not Path(args.output).is_dir() and not args.output.endswith(("/", "\\")):
        suffix = Path(args.output).suffix.lower()
        if suffix:
            mapping = {".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg", ".svg": "svg"}
            if suffix not in mapping:
                raise CliError(
                    f"Unsupported output suffix '{suffix}'. Use .png, .jpg, or .svg."
                )
            inferred = mapping[suffix]

    if requested is not None and inferred is not None and requested != inferred:
        raise CliError(
            "The output suffix and --format disagree. Use one format."
        )
    selected = requested or inferred
    if selected is None:
        selected = "jpeg" if args.background else "png"
    if selected == "jpeg" and args.background is None:
        raise CliError(
            "A JPEG has no transparency. Add --background or use PNG."
        )
    return selected


def _expand_inputs(value: str | None) -> tuple[list[Path], bool]:
    if value is None:
        return [None], False
    if any(char in value for char in "*?["):
        matches = sorted(
            path for path in (Path(item) for item in glob.glob(value, recursive=True))
            if path.is_file() and path.suffix.lower() in SUPPORTED_SUFFIXES
        )
        if not matches:
            raise CliError(f"No GPX, FIT, or TCX files match: {value}")
        return matches, True
    path = Path(value)
    if not path.exists():
        raise CliError(f"File not found: {value}")
    if path.is_dir():
        matches = sorted(
            item for item in path.iterdir()
            if item.is_file() and item.suffix.lower() in SUPPORTED_SUFFIXES
        )
        if not matches:
            raise CliError(f"No GPX, FIT, or TCX files in: {value}")
        return matches, True
    if path.suffix.lower() not in SUPPORTED_SUFFIXES:
        raise CliError(
            f"Unsupported file type '{path.suffix or '(none)'}'. "
            f"Use GPX, FIT, or TCX."
        )
    return [path], False


def _resolve_outputs(inputs: list[Path], args, fmt: str, is_container: bool) -> list[Path]:
    extension = FORMAT_EXTENSIONS[fmt]
    directory_hint = bool(args.output) and args.output.endswith(("/", "\\"))
    if is_container:
        if args.output:
            out_dir = Path(args.output)
            if out_dir.suffix.lower() in FORMAT_SUFFIXES and not out_dir.is_dir():
                raise CliError("With several inputs, --output must be a directory.")
            if out_dir.exists() and not out_dir.is_dir():
                raise CliError("With several inputs, --output must be a directory.")
            out_dir.mkdir(parents=True, exist_ok=True)
        else:
            out_dir = None
        outputs = [
            (out_dir / (path.stem + extension)) if out_dir else path.with_suffix(extension)
            for path in inputs
        ]
        if len(set(outputs)) != len(outputs):
            raise CliError(
                "Two or more inputs map to the same output name. "
                "Rename the inputs or use separate folders."
            )
        return outputs

    path = inputs[0]
    if args.output:
        output = Path(args.output)
        if directory_hint or output.is_dir():
            output.mkdir(parents=True, exist_ok=True)
            name = (path.stem if path is not None else "running_card") + extension
            return [output / name]
        if not output.suffix:
            output = output.with_suffix(extension)
        return [output]
    if path is None:
        return [Path("running_card" + extension)]
    return [path.with_suffix(extension)]


def _validate_args(args) -> None:
    if args.preset is not None:
        if args.width is not None or args.height is not None:
            raise CliError("--preset sets the size. Do not use --width or --height.")
        if args.layout != "v":
            raise CliError("--preset uses the vertical layout. Do not use --layout h.")
    if args.background is None:
        if args.position != "left":
            raise CliError("--position needs --background.")
        if args.blur > 0:
            raise CliError("--blur needs --background.")


def _print_run(path: Path | None, run: RunData, args) -> None:
    label = run.kind or "card"
    if path is not None:
        print(f"Reading {label}: {path}")
    stats = _make_stats(run, args.units, args.metric, args.time_mode, args.gap)
    for stat in stats:
        value = f"{stat.value} {stat.unit}".strip()
        print(f"  {stat.label.title():<10}: {value}")
    if args.time_mode == "moving" and run.moving_seconds != run.total_seconds:
        print(f"  {'Elapsed':<10}: {fmt_duration(run.total_seconds)}")
    if run.norm_points:
        print(f"  {'Points':<10}: {len(run.norm_points)}")


def _save_card(card: CardLayout, output: Path, fmt: str, args) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    if fmt == "svg":
        text = render_svg(
            card,
            background=Path(args.background) if args.background else None,
            position=args.position,
            blur=args.blur,
        )
        output.write_text(text, encoding="utf-8")
        print(f"Saved: {output}  (SVG)")
        return

    image = render_card_png(card)
    if args.background:
        image = _composite_background(
            image, Path(args.background), args.position, args.blur,
        )
    if fmt == "jpeg":
        image.convert("RGB").save(
            output, "JPEG", quality=92, optimize=True, progressive=True,
        )
    else:
        image.save(output, "PNG")
    print(f"Saved: {output}  ({image.width}×{image.height} px)")


def _background_width(args) -> int | None:
    if args.background is None or args.width is not None or args.preset is not None:
        return args.width
    try:
        with Image.open(args.background) as image:
            if args.layout == "h":
                return max(1600, min(3200, round(image.width * 0.90)))
            return max(900, min(1600, round(image.width * 0.45)))
    except OSError as exc:
        raise CliError(f"Cannot read the background image: {exc}") from exc


def main(argv=None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    try:
        _validate_args(args)
        fmt = _resolve_format(args)
        inputs, is_container = _expand_inputs(args.input)
        outputs = _resolve_outputs(inputs, args, fmt, is_container)
        width = _background_width(args)
    except CliError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    failures = 0
    distance_source = args.distance_source or "footpod"
    pace_source = args.pace_source or "footpod"
    if (
        (args.distance_source is not None or args.pace_source is not None)
        and any(path is not None and path.suffix.lower() != ".fit" for path in inputs)
    ):
        print(
            "Warning: --distance-source and --pace-source apply only to FIT files.",
            file=sys.stderr,
        )
    for index, (path, output) in enumerate(zip(inputs, outputs)):
        if index and is_container:
            print()
        try:
            if path is None:
                run = prompt_manual(args.units)
            else:
                run = parse_file(path, args.ele_band, distance_source, pace_source)
            _print_run(path, run, args)
            card = build_layout(
                run,
                layout=args.layout,
                width=width,
                height=args.height,
                preset=args.preset,
                units=args.units,
                metric=args.metric,
                time_mode=args.time_mode,
                outline_width=args.outline_width,
                accent=args.accent,
                line_width=args.line_width,
                graph=args.graph,
                gap_mode=args.gap,
            )
            for warning in card.warnings:
                print(f"Warning: {warning}", file=sys.stderr)
            _save_card(card, output, fmt, args)
        except (CliError, OSError) as exc:
            failures += 1
            print(f"error: {path or 'input'}: {exc}", file=sys.stderr)
            if not is_container:
                return 2
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
