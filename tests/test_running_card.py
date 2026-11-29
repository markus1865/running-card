"""Tests for running_card.py.

Run from the repository root:
    python -m pytest
"""

import importlib.util
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
SPEC = importlib.util.spec_from_file_location("running_card", ROOT / "running_card.py")
rc = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(rc)

DEMO_GPX = ROOT / "examples" / "demo.gpx"
RACE_FIT = ROOT / "examples" / "dagersheim-waldlauf.fit"

TCX = """<?xml version="1.0" encoding="UTF-8"?>
<TrainingCenterDatabase
    xmlns="http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2">
  <Activities>
    <Activity Sport="Running">
      <Id>2026-11-22T09:00:00Z</Id>
      <Lap StartTime="2026-11-22T09:00:00Z">
        <TotalTimeSeconds>20</TotalTimeSeconds>
        <DistanceMeters>60</DistanceMeters>
        <Track>
          <Trackpoint>
            <Time>2026-11-22T09:00:00Z</Time>
            <Position>
              <LatitudeDegrees>48.0000</LatitudeDegrees>
              <LongitudeDegrees>9.0000</LongitudeDegrees>
            </Position>
            <AltitudeMeters>500</AltitudeMeters>
            <DistanceMeters>0</DistanceMeters>
            <HeartRateBpm><Value>140</Value></HeartRateBpm>
          </Trackpoint>
          <Trackpoint>
            <Time>2026-11-22T09:00:10Z</Time>
            <Position>
              <LatitudeDegrees>48.0001</LatitudeDegrees>
              <LongitudeDegrees>9.0000</LongitudeDegrees>
            </Position>
            <AltitudeMeters>505</AltitudeMeters>
            <DistanceMeters>30</DistanceMeters>
            <HeartRateBpm><Value>150</Value></HeartRateBpm>
          </Trackpoint>
          <Trackpoint>
            <Time>2026-11-22T09:00:20Z</Time>
            <Position>
              <LatitudeDegrees>48.0002</LatitudeDegrees>
              <LongitudeDegrees>9.0000</LongitudeDegrees>
            </Position>
            <AltitudeMeters>510</AltitudeMeters>
            <DistanceMeters>60</DistanceMeters>
            <HeartRateBpm><Value>160</Value></HeartRateBpm>
          </Trackpoint>
        </Track>
      </Lap>
    </Activity>
  </Activities>
</TrainingCenterDatabase>
"""

PAUSED_GPX = """<?xml version="1.0" encoding="UTF-8"?>
<gpx version="1.1" creator="test" xmlns="http://www.topografix.com/GPX/1/1">
  <trk><trkseg>
    <trkpt lat="48.0000" lon="9.0000">
      <ele>500</ele><time>2026-11-22T09:00:00Z</time>
    </trkpt>
    <trkpt lat="48.0001" lon="9.0000">
      <ele>501</ele><time>2026-11-22T09:00:10Z</time>
    </trkpt>
    <trkpt lat="48.0005" lon="9.0000">
      <ele>503</ele><time>2026-11-22T09:02:10Z</time>
    </trkpt>
    <trkpt lat="48.0006" lon="9.0000">
      <ele>504</ele><time>2026-11-22T09:02:20Z</time>
    </trkpt>
  </trkseg></trk>
</gpx>
"""

NO_ELEVATION_GPX = """<?xml version="1.0" encoding="UTF-8"?>
<gpx version="1.1" creator="test" xmlns="http://www.topografix.com/GPX/1/1">
  <trk><trkseg>
    <trkpt lat="48.0000" lon="9.0000">
      <time>2026-11-22T09:00:00Z</time>
    </trkpt>
    <trkpt lat="48.0001" lon="9.0000">
      <time>2026-11-22T09:00:10Z</time>
    </trkpt>
  </trkseg></trk>
</gpx>
"""

TCX_NO_GPS = """<?xml version="1.0" encoding="UTF-8"?>
<TrainingCenterDatabase
    xmlns="http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2">
  <Activities>
    <Activity Sport="Running">
      <Lap StartTime="2026-11-22T09:00:00Z">
        <Track>
          <Trackpoint>
            <Time>2026-11-22T09:00:00Z</Time>
            <AltitudeMeters>500</AltitudeMeters>
            <DistanceMeters>0</DistanceMeters>
            <HeartRateBpm><Value>140</Value></HeartRateBpm>
          </Trackpoint>
          <Trackpoint>
            <Time>2026-11-22T09:00:10Z</Time>
            <AltitudeMeters>505</AltitudeMeters>
            <DistanceMeters>30</DistanceMeters>
            <HeartRateBpm><Value>150</Value></HeartRateBpm>
          </Trackpoint>
        </Track>
      </Lap>
    </Activity>
  </Activities>
</TrainingCenterDatabase>
"""

HR_GPX = """<?xml version="1.0" encoding="UTF-8"?>
<gpx version="1.1" creator="test"
     xmlns="http://www.topografix.com/GPX/1/1"
     xmlns:gpxtpx="http://www.garmin.com/xmlschemas/TrackPointExtension/v1">
  <trk><trkseg>
    <trkpt lat="48.0000" lon="9.0000">
      <ele>500</ele><time>2026-11-22T09:00:00Z</time>
      <extensions><gpxtpx:TrackPointExtension>
        <gpxtpx:hr>145</gpxtpx:hr>
      </gpxtpx:TrackPointExtension></extensions>
    </trkpt>
    <trkpt lat="48.0001" lon="9.0000">
      <ele>501</ele><time>2026-11-22T09:00:10Z</time>
      <extensions><gpxtpx:TrackPointExtension>
        <gpxtpx:hr>150</gpxtpx:hr>
      </gpxtpx:TrackPointExtension></extensions>
    </trkpt>
  </trkseg></trk>
</gpx>
"""


@pytest.fixture(scope="module")
def demo_gpx():
    return rc.parse_gpx(str(DEMO_GPX))


@pytest.fixture(scope="module")
def race_fit():
    return rc.parse_fit(str(RACE_FIT))


@pytest.fixture()
def tcx_file(tmp_path):
    path = tmp_path / "run.tcx"
    path.write_text(TCX, encoding="utf-8")
    return path


@pytest.fixture()
def paused_gpx(tmp_path):
    path = tmp_path / "paused.gpx"
    path.write_text(PAUSED_GPX, encoding="utf-8")
    return path


def slope_run(grade: float, total_m: float = 1000.0, seconds: int = 300,
              moving_seconds: int | None = None) -> rc.RunData:
    """A straight 1 km track with a constant grade."""
    points = []
    for index in range(11):
        distance = total_m * index / 10
        points.append(rc.TrackPoint(
            distance_m=distance,
            elevation=100.0 + grade * distance,
        ))
    return rc.RunData(
        points=points,
        total_seconds=seconds,
        moving_seconds=moving_seconds if moving_seconds is not None else seconds,
        distance_km=total_m / 1000.0,
        pace_distance_km=total_m / 1000.0,
    )


# ---------------------------------------------------------------------------
# Elevation gain
# ---------------------------------------------------------------------------

def test_elevation_gain_empty():
    assert rc._elevation_gain_hysteresis([], 1.0) == 0.0


def test_elevation_gain_ignores_noise_below_the_band():
    assert rc._elevation_gain_hysteresis([100, 100.5, 100.2, 100.8, 100.4], 1.0) == 0.0


def test_elevation_gain_counts_a_climb():
    assert rc._elevation_gain_hysteresis([100, 101, 102, 103], 1.0) == 3.0


def test_elevation_gain_ignores_a_descent():
    assert rc._elevation_gain_hysteresis([100, 90, 91, 92], 1.0) == 2.0


def test_elevation_gain_wide_band():
    assert rc._elevation_gain_hysteresis([100, 105, 103, 110], 8.0) == 10.0


# ---------------------------------------------------------------------------
# Route normalisation and FIT helpers
# ---------------------------------------------------------------------------

def test_normalise_points_empty():
    assert rc._normalise_points([], []) == []


def test_normalise_points_north_up():
    points = rc._normalise_points([48.0, 48.01], [9.0, 9.0])
    assert points[0][1] > points[1][1]


def test_normalise_points_keeps_the_shape():
    points = rc._normalise_points([0.0, 0.01], [0.0, 0.02])
    xs = [point[0] for point in points]
    ys = [point[1] for point in points]
    assert min(xs) == pytest.approx(0.0)
    assert max(xs) == pytest.approx(1.0)
    assert min(ys) == pytest.approx(0.25)
    assert max(ys) == pytest.approx(0.75)


def test_fit_semicircles_to_degrees():
    assert rc._fit_semicircles_to_degrees(0) == pytest.approx(0.0)
    assert rc._fit_semicircles_to_degrees(2**30) == pytest.approx(90.0)
    assert rc._fit_semicircles_to_degrees(2**31) == pytest.approx(180.0)
    assert rc._fit_semicircles_to_degrees(-2**31) == pytest.approx(-180.0)


def test_supersample_respects_the_layer_pixel_cap():
    width, height = 1100, 1200
    scale = rc._supersample(width, height, 10)
    assert 1 <= scale <= 10
    assert width * scale * height * scale <= rc.MAX_LAYER_PIXELS


# ---------------------------------------------------------------------------
# Formatting
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("seconds,expected", [
    (0, "0:00"),
    (59, "0:59"),
    (60, "1:00"),
    (2242, "37:22"),
    (3600, "1:00:00"),
    (3723, "1:02:03"),
])
def test_fmt_duration(seconds, expected):
    assert rc.fmt_duration(seconds) == expected


def test_fmt_pace_rounds_like_the_other_pace_output():
    assert rc.fmt_pace(2242, 10.28) == "3:38"
    assert rc.fmt_pace(2396, 10) == "4:00"
    assert rc.fmt_pace(100, 0) == "--:--"


@pytest.mark.parametrize("pace,expected", [
    (3.636, "3:38"),
    (3.999, "4:00"),
    (None, "--:--"),
    (0, "--:--"),
])
def test_fmt_pace_value(pace, expected):
    assert rc.fmt_pace_value(pace) == expected


@pytest.mark.parametrize("text,expected", [
    ("1:02:03", 3723),
    ("37:22", 2242),
    ("90", 90),
])
def test_parse_time_input(text, expected):
    assert rc.parse_time_input(text) == expected


@pytest.mark.parametrize("text", ["", "abc", "1:2:3:4"])
def test_parse_time_input_rejects_bad_text(text):
    with pytest.raises(ValueError):
        rc.parse_time_input(text)


# ---------------------------------------------------------------------------
# File readers
# ---------------------------------------------------------------------------

def test_parse_gpx_demo(demo_gpx):
    assert demo_gpx.total_seconds == 3600
    assert demo_gpx.distance_km == pytest.approx(12.0, abs=0.01)
    assert demo_gpx.elevation_gain_m == pytest.approx(56.0, abs=0.5)
    assert len(demo_gpx.norm_points) == 721
    assert len(demo_gpx.points) == 721
    assert all(
        0.0 <= x <= 1.0 and 0.0 <= y <= 1.0
        for x, y in demo_gpx.norm_points
    )


def test_parse_gpx_uses_distance_for_the_profile_axis(demo_gpx):
    distances = [point.distance_m for point in demo_gpx.points]
    assert distances[0] == pytest.approx(0.0)
    assert distances == sorted(distances)
    assert distances[-1] == pytest.approx(12000.0, abs=20.0)


def test_parse_gpx_without_elevation(tmp_path):
    path = tmp_path / "flat.gpx"
    path.write_text(NO_ELEVATION_GPX, encoding="utf-8")
    run = rc.parse_gpx(str(path))
    assert run.elevation_gain_m is None
    assert run.total_seconds == 10
    assert run.distance_km > 0


def test_parse_gpx_with_heart_rate(tmp_path):
    path = tmp_path / "hr.gpx"
    path.write_text(HR_GPX, encoding="utf-8")
    run = rc.parse_gpx(str(path))
    assert [point.heart_rate for point in run.points] == [145.0, 150.0]
    assert rc._profile_series(run, "hr", "metric", "pace") is not None


def test_parse_gpx_pause_gap_and_moving_time(paused_gpx):
    run = rc.parse_gpx(str(paused_gpx))
    assert run.total_seconds == 140
    assert run.moving_seconds == 20
    assert run.distance_km == pytest.approx(0.0222, abs=0.002)
    moving_stats = {
        stat.label: stat for stat in rc._make_stats(run, "metric", "pace", "moving")
    }
    assert moving_stats["TIME"].value == "0:20"


def test_parse_fit_race(race_fit):
    assert race_fit.total_seconds == 2242
    assert race_fit.distance_km == pytest.approx(10.28, abs=0.01)
    assert race_fit.elevation_gain_m == pytest.approx(56.0, abs=0.5)
    assert len(race_fit.norm_points) == 2243
    assert len(race_fit.points) == 2243
    assert race_fit.points[0].heart_rate is not None


def test_parse_fit_uses_the_gps_distance():
    run = rc.parse_fit(str(RACE_FIT), distance_source="gps")
    assert run.distance_km == pytest.approx(10.098, abs=0.01)


def test_parse_fit_gps_pace_does_not_use_the_footpod_distance():
    run = rc.parse_fit(
        str(RACE_FIT), distance_source="footpod", pace_source="gps",
    )
    assert run.distance_km == pytest.approx(10.28, abs=0.01)
    assert run.pace_distance_km == pytest.approx(10.098, abs=0.01)
    stats = {stat.label: stat for stat in rc._make_stats(run, "metric", "pace", "elapsed")}
    assert stats["PACE"].value == "3:42"


def test_parse_fit_default_has_no_warnings(race_fit):
    assert race_fit.warnings == []


def test_pick_source_falls_back_to_the_other_source():
    prepared = rc._Prepared(
        gap_s=30.0,
        gps_total_m=0.0,
        recorded_total_m=1000.0,
        total_seconds=300,
        norm_points=[],
        elevation_gain_m=None,
    )
    kind, total, warning = rc._pick_source("gps", prepared)
    assert (kind, total) == ("recorded", 1000.0)
    assert warning is not None and "footpod" in warning

    prepared = rc._Prepared(
        gap_s=30.0,
        gps_total_m=1000.0,
        recorded_total_m=0.0,
        total_seconds=300,
        norm_points=[],
        elevation_gain_m=None,
    )
    kind, total, warning = rc._pick_source("footpod", prepared)
    assert (kind, total) == ("gps", 1000.0)
    assert warning is not None and "GPS" in warning


def test_parse_tcx(tcx_file):
    run = rc.parse_tcx(str(tcx_file))
    assert run.total_seconds == 20
    assert run.distance_km == pytest.approx(0.06)
    assert run.elevation_gain_m == pytest.approx(10.0)
    assert len(run.norm_points) == 3
    assert [point.heart_rate for point in run.points] == [140.0, 150.0, 160.0]
    assert run.moving_seconds == 20


def test_parse_tcx_without_gps_has_no_route(tmp_path):
    path = tmp_path / "indoor.tcx"
    path.write_text(TCX_NO_GPS, encoding="utf-8")
    run = rc.parse_tcx(str(path))
    assert run.norm_points == []
    assert run.distance_km == pytest.approx(0.03)
    card = rc.build_layout(run, width=400)
    assert card.route is None
    assert card.profile is not None


def test_parse_tcx_rejects_a_file_without_track_points(tmp_path):
    path = tmp_path / "empty.tcx"
    path.write_text(
        '<TrainingCenterDatabase><Activities/></TrainingCenterDatabase>',
        encoding="utf-8",
    )
    with pytest.raises(rc.CliError):
        rc.parse_tcx(str(path))


# ---------------------------------------------------------------------------
# Stats and series
# ---------------------------------------------------------------------------

def test_stats_metric_and_imperial():
    run = rc._run_from_values(2242, 10.28, 56.0, None, None, 3.638)
    metric = {
        stat.label: stat for stat in rc._make_stats(run, "metric", "pace", "elapsed")
    }
    imperial = {
        stat.label: stat for stat in rc._make_stats(run, "imperial", "pace", "elapsed")
    }
    assert metric["DISTANCE"].value == "10.28"
    assert metric["PACE"].value == "3:38"
    assert metric["ELEVATION"].value == "56"
    assert imperial["DISTANCE"].value == "6.39"
    assert imperial["DISTANCE"].unit == "mi"
    assert imperial["PACE"].value == "5:51"
    assert imperial["PACE"].unit == "/mi"
    assert imperial["ELEVATION"].value == "184"
    assert imperial["ELEVATION"].unit == "ft"


def test_speed_stats_in_both_unit_systems():
    run = rc._run_from_values(2242, 10.28, 56.0, None, None, 3.638)
    metric = {
        stat.label: stat for stat in rc._make_stats(run, "metric", "speed", "elapsed")
    }
    imperial = {
        stat.label: stat for stat in rc._make_stats(run, "imperial", "speed", "elapsed")
    }
    assert metric["SPEED"].value == "16.5"
    assert metric["SPEED"].unit == "km/h"
    assert imperial["SPEED"].value == "10.2"
    assert imperial["SPEED"].unit == "mph"


def test_missing_elevation_is_not_shown():
    run = rc._run_from_values(600, 2.0, None, None, None, None)
    labels = [stat.label for stat in rc._make_stats(run, "metric", "pace", "elapsed")]
    assert "ELEVATION" not in labels
    assert "DISTANCE" in labels


# ---------------------------------------------------------------------------
# Grade-adjusted pace
# ---------------------------------------------------------------------------

def test_grade_cost_factor_is_flat_at_zero():
    assert rc._grade_cost_factor(0.0) == pytest.approx(1.0)


def test_grade_cost_factor_for_climbs_and_descents():
    assert rc._grade_cost_factor(0.05) == pytest.approx(1.3014, abs=0.001)
    assert rc._grade_cost_factor(-0.05) == pytest.approx(0.7628, abs=0.001)
    assert rc._grade_cost_factor(0.05) > 1.0
    assert rc._grade_cost_factor(-0.05) < 1.0


def test_grade_cost_factor_clips_the_grade():
    assert rc._grade_cost_factor(1.0) == rc._grade_cost_factor(rc.GAP_MAX_GRADE)
    assert rc._grade_cost_factor(-1.0) == rc._grade_cost_factor(-rc.GAP_MAX_GRADE)


def test_grade_adjusted_distance_is_flat_ground_distance():
    assert rc._grade_adjusted_distance_km(slope_run(0.0)) == pytest.approx(1.0)
    assert rc._grade_adjusted_distance_km(slope_run(0.05)) == pytest.approx(1.3014, abs=0.002)
    assert rc._grade_adjusted_distance_km(slope_run(-0.05)) == pytest.approx(0.7628, abs=0.002)


def test_grade_adjusted_distance_needs_elevation():
    run = rc._run_from_values(300, 1.0, None, None, None, None)
    assert rc._grade_adjusted_distance_km(run) is None
    assert rc._gap_pace_min_km(run, "elapsed") is None


def test_gap_pace_uses_the_selected_time():
    assert rc._gap_pace_min_km(slope_run(0.05), "elapsed") == pytest.approx(3.8419, abs=0.001)
    assert rc._gap_pace_min_km(slope_run(0.05, seconds=300, moving_seconds=240),
                               "moving") == pytest.approx(3.0735, abs=0.001)


def test_gap_stat_add_keeps_the_pace():
    stats = {
        stat.label: stat
        for stat in rc._make_stats(slope_run(0.05), "metric", "pace", "elapsed", "add")
    }
    assert stats["PACE"].value == "5:00"
    assert stats["GAP"].value == "3:51"
    assert stats["GAP"].unit == "/km"


def test_gap_stat_replace_drops_the_pace():
    stats = {
        stat.label: stat
        for stat in rc._make_stats(slope_run(0.05), "metric", "pace", "elapsed", "replace")
    }
    assert "PACE" not in stats
    assert stats["GAP"].value == "3:51"


def test_gap_stat_off_is_the_default():
    stats = {
        stat.label: stat
        for stat in rc._make_stats(slope_run(0.05), "metric", "pace", "elapsed")
    }
    assert "GAP" not in stats
    assert stats["PACE"].value == "5:00"


def test_gap_stat_uses_imperial_pace():
    stats = {
        stat.label: stat
        for stat in rc._make_stats(slope_run(0.05), "imperial", "pace", "elapsed", "add")
    }
    assert stats["GAP"].value == "6:11"
    assert stats["GAP"].unit == "/mi"


def test_gap_stat_uses_moving_time():
    stats = {
        stat.label: stat
        for stat in rc._make_stats(
            slope_run(0.05, seconds=300, moving_seconds=240),
            "metric", "pace", "moving", "add",
        )
    }
    assert stats["PACE"].value == "4:00"
    assert stats["GAP"].value == "3:04"


def test_gap_stat_with_speed_metric():
    add = {
        stat.label: stat
        for stat in rc._make_stats(slope_run(0.05), "metric", "speed", "elapsed", "add")
    }
    assert "SPEED" in add
    assert "GAP" in add
    replace = {
        stat.label: stat
        for stat in rc._make_stats(slope_run(0.05), "metric", "speed", "elapsed", "replace")
    }
    assert "SPEED" not in replace
    assert "GAP" in replace


def test_profile_series_elevation_and_hr(demo_gpx, race_fit):
    elevation = rc._profile_series(demo_gpx, "elevation", "metric", "pace")
    assert elevation is not None
    assert min(value for _, value in elevation.samples) == pytest.approx(498.0, abs=1.0)
    assert rc._profile_series(demo_gpx, "hr", "metric", "pace") is None

    heart_rate = rc._profile_series(race_fit, "hr", "metric", "pace")
    assert heart_rate is not None
    assert min(value for _, value in heart_rate.samples) == 102
    assert max(value for _, value in heart_rate.samples) == 189

    pace = rc._profile_series(race_fit, "pace", "metric", "pace")
    assert pace is not None
    assert all(value > 0 for _, value in pace.samples)


def test_profile_series_imperial_labels(race_fit):
    elevation = rc._profile_series(race_fit, "elevation", "imperial", "pace")
    pace = rc._profile_series(race_fit, "pace", "imperial", "pace")
    assert elevation is not None and elevation.formatter(328) == "328 ft"
    assert pace is not None and "/mi" in pace.formatter(5.5)


# ---------------------------------------------------------------------------
# Layout
# ---------------------------------------------------------------------------

def test_vertical_layout(demo_gpx):
    card = rc.build_layout(demo_gpx, width=400, graph="elevation")
    assert card.width == 400
    assert card.route is not None
    assert card.profile is not None
    assert card.separator is None
    assert card.texts
    assert all(item.outline == 0 for item in card.texts)


def test_vertical_layout_centres_content_in_a_fixed_height(demo_gpx):
    natural = rc.build_layout(demo_gpx, width=400)
    tall = rc.build_layout(demo_gpx, width=400, height=natural.height + 200)
    assert tall.height == natural.height + 200
    assert tall.texts[0].y > natural.texts[0].y


def test_vertical_layout_does_not_clip_a_small_height(demo_gpx):
    card = rc.build_layout(demo_gpx, width=400, height=100)
    assert card.height > 100
    assert any("would clip" in warning for warning in card.warnings)


def test_horizontal_layout(demo_gpx):
    card = rc.build_layout(demo_gpx, layout="h", width=1200, height=400)
    assert card.width == 1200
    # --height sets the stats row. The profile graph sits below it.
    assert card.height == 400 + 20 + 200 + 20
    assert card.route is not None
    assert card.profile is not None
    assert card.separator is not None


def test_horizontal_layout_without_a_height(demo_gpx):
    card = rc.build_layout(demo_gpx, layout="h", width=1200)
    assert card.width == 1200
    assert card.height > 100
    assert card.route is not None
    assert card.profile is not None


def test_presets_have_the_exact_size(demo_gpx):
    for name, (width, height) in rc.PRESETS.items():
        card = rc.build_layout(demo_gpx, preset=name)
        assert (card.width, card.height) == (width, height)
        assert card.route is not None
        assert card.profile is not None


def test_accent_and_line_width(demo_gpx):
    card = rc.build_layout(
        demo_gpx, width=400, accent=(1, 2, 3), line_width=7,
    )
    assert card.route is not None and card.route.accent == (1, 2, 3)
    assert card.route.line_width == 7
    assert card.profile is not None and card.profile.accent == (1, 2, 3)
    assert card.profile.line_width == 7


def test_outline_width_reaches_every_text(demo_gpx):
    card = rc.build_layout(demo_gpx, width=400, outline_width=4)
    assert card.texts
    assert all(item.outline == 4 for item in card.texts)


def test_missing_elevation_skips_the_elevation_stat_and_graph(tmp_path):
    path = tmp_path / "flat.gpx"
    path.write_text(NO_ELEVATION_GPX, encoding="utf-8")
    run = rc.parse_gpx(str(path))
    card = rc.build_layout(run, width=400, graph="elevation")
    labels = [item.text for item in card.texts]
    assert "ELEVATION" not in labels
    assert card.profile is None
    assert any("No elevation data" in warning for warning in card.warnings)


def test_hr_graph(demo_gpx, race_fit):
    card = rc.build_layout(race_fit, width=500, graph="hr")
    assert card.profile is not None
    assert any("bpm" in item.text for item in card.profile.labels)
    missing = rc.build_layout(demo_gpx, width=500, graph="hr")
    assert missing.profile is None
    assert any("No heart rate data" in warning for warning in missing.warnings)


def test_pace_graph(demo_gpx, race_fit):
    card = rc.build_layout(race_fit, width=500, graph="pace")
    assert card.profile is not None
    assert any("/km" in item.text for item in card.profile.labels)
    speed = rc.build_layout(race_fit, width=500, graph="pace", metric="speed")
    assert speed.profile is not None
    assert any("km/h" in item.text for item in speed.profile.labels)


def test_pace_graph_is_inverted(demo_gpx):
    card = rc.build_layout(demo_gpx, width=500, graph="pace")
    assert card.profile is not None
    top_label = card.profile.labels[0]
    bottom_label = card.profile.labels[1]
    assert top_label.y < bottom_label.y


def test_gap_layout_adds_and_replaces_the_pace_stat():
    add = rc.build_layout(slope_run(0.05), width=400, gap_mode="add")
    add_labels = [item.text for item in add.texts]
    assert "PACE" in add_labels and "GAP" in add_labels
    replace = rc.build_layout(slope_run(0.05), width=400, gap_mode="replace")
    replace_labels = [item.text for item in replace.texts]
    assert "PACE" not in replace_labels and "GAP" in replace_labels


def test_gap_without_elevation_warns_and_falls_back(tmp_path):
    path = tmp_path / "flat.gpx"
    path.write_text(NO_ELEVATION_GPX, encoding="utf-8")
    run = rc.parse_gpx(str(path))
    add = rc.build_layout(run, width=400, gap_mode="add")
    assert "GAP" not in [item.text for item in add.texts]
    assert any("GAP stat is skipped" in warning for warning in add.warnings)
    replace = rc.build_layout(run, width=400, gap_mode="replace")
    assert "PACE" in [item.text for item in replace.texts]
    assert any("normal pace" in warning for warning in replace.warnings)


def test_gap_preset_with_five_stats():
    run = slope_run(0.05)
    run.elevation_gain_m = 50.0
    card = rc.build_layout(run, preset="square", gap_mode="add")
    assert (card.width, card.height) == (1080, 1080)
    assert "GAP" in [item.text for item in card.texts]


# ---------------------------------------------------------------------------
# PNG and SVG output
# ---------------------------------------------------------------------------

def test_generate_card_vertical(tmp_path, demo_gpx):
    out = tmp_path / "vertical.png"
    elevations = [
        point.elevation for point in demo_gpx.points
        if point.elevation is not None
    ]
    rc.generate_card(
        demo_gpx.total_seconds, demo_gpx.distance_km, demo_gpx.elevation_gain_m,
        demo_gpx.norm_points, elevations, width=400, output=str(out),
    )
    with Image.open(out) as image:
        assert image.mode == "RGBA"
        assert image.width == 400
        assert image.height > 400
        assert image.getpixel((0, 0))[3] == 0


def test_generate_card_horizontal(tmp_path):
    out = tmp_path / "horizontal.png"
    rc.generate_card(
        2242, 10.28, 56.0,
        layout="h", width=800, height=400,
        metric="speed", pace_min_km=3.638,
        output=str(out),
    )
    with Image.open(out) as image:
        assert image.size == (800, 400)
        assert image.mode == "RGBA"
        assert image.getpixel((0, 0))[3] == 0


def test_generate_card_preset(tmp_path):
    out = tmp_path / "square.png"
    rc.generate_card(
        2242, 10.28, 56.0, preset="square", output=str(out),
    )
    with Image.open(out) as image:
        assert image.size == (1080, 1080)


def test_generate_card_rejects_an_unknown_metric(tmp_path):
    with pytest.raises(ValueError):
        rc.generate_card(2242, 10.28, metric="bogus", output=str(tmp_path / "x.png"))


def test_generate_card_accepts_gap_mode(tmp_path):
    elevations = [100.0 + 5.0 * index for index in range(11)]
    out = tmp_path / "gap.png"
    rc.generate_card(
        300, 1.0, 50.0, None, elevations, width=400,
        gap_mode="add", output=str(out),
    )
    assert out.exists()
    with Image.open(out) as image:
        assert image.mode == "RGBA"


def test_svg_output(demo_gpx, tmp_path):
    card = rc.build_layout(demo_gpx, width=400, graph="elevation")
    text = rc.render_svg(card)
    root = ET.fromstring(text)
    namespace = "{http://www.w3.org/2000/svg}"
    assert root.tag == f"{namespace}svg"
    assert root.attrib["width"] == "400"
    assert len(list(root.iter(f"{namespace}text"))) == len(card.texts)
    assert len(list(root.iter(f"{namespace}polyline"))) >= 2


def test_svg_output_with_a_background(demo_gpx, tmp_path):
    photo = tmp_path / "photo.png"
    Image.new("RGB", (200, 300), (10, 20, 30)).save(photo)
    card = rc.build_layout(demo_gpx, width=200)
    text = rc.render_svg(card, background=photo, position="center", blur=1)
    root = ET.fromstring(text)
    namespace = "{http://www.w3.org/2000/svg}"
    assert root.attrib["width"] == "200"
    assert root.attrib["height"] == "300"
    assert list(root.iter(f"{namespace}image"))


def test_svg_cli_format(tmp_path, demo_gpx):
    out = tmp_path / "card.svg"
    result = rc.main([
        str(DEMO_GPX), "--format", "svg", "--width", "400",
        "--output", str(out),
    ])
    assert result == 0
    assert out.exists()
    assert out.read_text(encoding="utf-8").startswith("<?xml")


# ---------------------------------------------------------------------------
# Background compositing
# ---------------------------------------------------------------------------

def test_composite_background_keeps_the_photo_size(demo_gpx, tmp_path):
    photo = tmp_path / "photo.png"
    Image.new("RGB", (400, 600), (10, 20, 30)).save(photo)
    card = rc.render_card_png(rc.build_layout(demo_gpx, width=200))
    out = rc._composite_background(card, photo, "center", 0)
    assert out.size == (400, 600)
    assert out.mode == "RGB"
    assert out.getpixel((0, 0)) == (10, 20, 30)


def test_background_cli_writes_a_jpeg_with_the_default_name(tmp_path):
    gpx = tmp_path / "run.gpx"
    gpx.write_text(DEMO_GPX.read_text(encoding="utf-8"), encoding="utf-8")
    photo = tmp_path / "photo.png"
    Image.new("RGB", (300, 400), (10, 20, 30)).save(photo)
    result = rc.main([
        str(gpx), "--background", str(photo), "--width", "300",
    ])
    assert result == 0
    output = tmp_path / "run.jpg"
    assert output.exists()
    with Image.open(output) as image:
        assert image.size == (300, 400)
        assert image.mode == "RGB"


# ---------------------------------------------------------------------------
# Batch mode and CLI
# ---------------------------------------------------------------------------

def test_batch_directory(tmp_path):
    source = tmp_path / "in"
    source.mkdir()
    (source / "a.gpx").write_text(DEMO_GPX.read_text(encoding="utf-8"), encoding="utf-8")
    (source / "b.gpx").write_text(DEMO_GPX.read_text(encoding="utf-8"), encoding="utf-8")
    output = tmp_path / "out"
    result = rc.main([
        str(source), "--output", str(output), "--preset", "square",
    ])
    assert result == 0
    assert sorted(path.name for path in output.iterdir()) == ["a.png", "b.png"]
    for path in output.iterdir():
        with Image.open(path) as image:
            assert image.size == (1080, 1080)


def test_batch_rejects_a_file_as_output(tmp_path):
    source = tmp_path / "in"
    source.mkdir()
    (source / "a.gpx").write_text(DEMO_GPX.read_text(encoding="utf-8"), encoding="utf-8")
    result = rc.main([
        str(source), "--output", str(tmp_path / "out.png"),
    ])
    assert result == 2


def test_batch_rejects_colliding_output_names(tmp_path, capsys):
    source = tmp_path / "in"
    source.mkdir()
    (source / "run.gpx").write_text(DEMO_GPX.read_text(encoding="utf-8"), encoding="utf-8")
    (source / "run.fit").write_bytes(b"")
    result = rc.main([
        str(source), "--output", str(tmp_path / "out"),
    ])
    assert result == 2
    assert "same output name" in capsys.readouterr().err


def test_cli_reports_a_missing_file(capsys):
    result = rc.main(["missing.gpx"])
    assert result == 2
    assert "File not found" in capsys.readouterr().err


def test_cli_rejects_an_unknown_suffix(tmp_path, capsys):
    path = tmp_path / "run.txt"
    path.write_text("hello", encoding="utf-8")
    result = rc.main([str(path)])
    assert result == 2
    assert "Unsupported file type" in capsys.readouterr().err


def test_cli_rejects_a_jpeg_without_a_background(capsys):
    result = rc.main([str(DEMO_GPX), "--format", "jpg"])
    assert result == 2
    assert "JPEG" in capsys.readouterr().err


def test_cli_rejects_position_without_a_background(capsys):
    result = rc.main([str(DEMO_GPX), "--position", "right"])
    assert result == 2
    assert "--background" in capsys.readouterr().err


def test_cli_rejects_a_preset_with_a_size(capsys):
    result = rc.main([str(DEMO_GPX), "--preset", "square", "--width", "100"])
    assert result == 2
    assert "--preset" in capsys.readouterr().err


def test_cli_rejects_a_preset_with_the_horizontal_layout(capsys):
    result = rc.main([str(DEMO_GPX), "--preset", "square", "--layout", "h"])
    assert result == 2
    assert "--preset" in capsys.readouterr().err


def test_cli_rejects_an_unknown_output_suffix(capsys, tmp_path):
    result = rc.main([str(DEMO_GPX), "--output", str(tmp_path / "card.webp")])
    assert result == 2
    assert "Unsupported output suffix" in capsys.readouterr().err


def test_cli_rejects_a_format_conflict(capsys, tmp_path):
    result = rc.main([
        str(DEMO_GPX), "--format", "svg", "--output", str(tmp_path / "card.png"),
    ])
    assert result == 2
    assert "disagree" in capsys.readouterr().err


def test_cli_moving_time_summary(paused_gpx, tmp_path, capsys):
    out = tmp_path / "moving.png"
    result = rc.main([
        str(paused_gpx), "--time", "moving", "--width", "400",
        "--output", str(out),
    ])
    assert result == 0
    stdout = capsys.readouterr().out
    assert "Time" in stdout
    assert "0:20" in stdout
    assert "Elapsed" in stdout
    assert out.exists()


def test_cli_unknown_graph_falls_back_with_a_warning(demo_gpx, tmp_path, capsys):
    out = tmp_path / "no-hr.png"
    result = rc.main([
        str(DEMO_GPX), "--graph", "hr", "--width", "400",
        "--output", str(out),
    ])
    assert result == 0
    assert "No heart rate data" in capsys.readouterr().err
    assert out.exists()


def test_cli_gap_add_keeps_the_pace(tmp_path, capsys):
    out = tmp_path / "gap-add.png"
    result = rc.main([
        str(DEMO_GPX), "--gap", "add", "--width", "400",
        "--output", str(out),
    ])
    assert result == 0
    stdout = capsys.readouterr().out
    assert "Gap" in stdout
    assert "Pace" in stdout
    assert out.exists()


def test_cli_gap_replace_drops_the_pace(tmp_path, capsys):
    out = tmp_path / "gap-replace.png"
    result = rc.main([
        str(DEMO_GPX), "--gap", "replace", "--width", "400",
        "--output", str(out),
    ])
    assert result == 0
    stdout = capsys.readouterr().out
    assert "Gap" in stdout
    assert "Pace" not in stdout
    assert out.exists()


def test_cli_gap_without_elevation_warns(tmp_path, capsys):
    path = tmp_path / "flat.gpx"
    path.write_text(NO_ELEVATION_GPX, encoding="utf-8")
    out = tmp_path / "gap.png"
    result = rc.main([
        str(path), "--gap", "add", "--width", "400",
        "--output", str(out),
    ])
    assert result == 0
    assert "Grade-adjusted pace needs elevation data" in capsys.readouterr().err
    assert out.exists()


def test_generate_card_rejects_an_unknown_gap_mode(tmp_path):
    with pytest.raises(ValueError):
        rc.generate_card(
            300, 1.0, gap_mode="sometimes",
            output=str(tmp_path / "gap.png"),
        )


# ---------------------------------------------------------------------------
# Argument helpers
# ---------------------------------------------------------------------------

def test_expand_inputs_accepts_a_glob():
    paths, is_container = rc._expand_inputs(str(ROOT / "examples" / "*.gpx"))
    assert is_container is True
    assert [path.name for path in paths] == ["demo.gpx"]


def test_expand_inputs_accepts_a_directory():
    paths, is_container = rc._expand_inputs(str(ROOT / "examples"))
    assert is_container is True
    assert any(path.name == "demo.gpx" for path in paths)
    assert any(path.name.endswith(".fit") for path in paths)


def test_expand_inputs_rejects_an_empty_glob():
    with pytest.raises(rc.CliError):
        rc._expand_inputs(str(ROOT / "examples" / "*.nothing"))


def test_parser_accepts_the_outline_alias():
    parser = rc._build_parser()
    args = parser.parse_args(["--outline", "4"])
    assert args.outline_width == 4


def test_parser_accepts_an_accent_color():
    parser = rc._build_parser()
    args = parser.parse_args(["--accent", "#010203"])
    assert args.accent == (1, 2, 3)


def test_parser_accepts_gap_modes():
    parser = rc._build_parser()
    assert parser.parse_args([]).gap == "off"
    assert parser.parse_args(["--gap", "add"]).gap == "add"
    assert parser.parse_args(["--gap", "replace"]).gap == "replace"


def test_parser_rejects_a_bad_gap_mode():
    parser = rc._build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args(["--gap", "sometimes"])


def test_parser_rejects_a_bad_accent_color():
    parser = rc._build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args(["--accent", "orange"])


def test_script_runs_a_smoke_check(tmp_path):
    out = tmp_path / "smoke.png"
    result = subprocess.run(
        [
            sys.executable, str(ROOT / "running_card.py"),
            str(DEMO_GPX), "--width", "300", "--output", str(out),
        ],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0
    assert out.exists()
