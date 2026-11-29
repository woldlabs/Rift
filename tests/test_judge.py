import pytest

from rift.integrations.judge import (
    NYC_DEFAULT_LAT,
    NYC_DEFAULT_LON,
    SiteCoordinateError,
    import_judge_report,
    is_judge_report,
    prepare_for_judge,
    resolve_judge_site_coords,
)
from rift.core.events import Event


def test_is_judge_report():
    assert is_judge_report({"session_id": "abc", "events": []})
    assert is_judge_report({"events": [{"modality": "video", "file_path": "a.mp4", "event_id": "1"}]})
    assert not is_judge_report([{"lat": 1, "lon": 2, "title": "x"}])
    assert not is_judge_report({"events": [{"lat": 1, "lon": 2, "title": "x"}]})


def test_import_judge_report_offsets_pins():
    report = {
        "session_id": "s1",
        "timestamp": "2026-06-22T00:00:00Z",
        "events": [
            {"event_id": "e1", "modality": "video", "description": "kinematic transient", "score": 8.0, "file_path": "a.mp4"},
            {"event_id": "e2", "modality": "audio", "description": "acoustic spike", "score": 12.0, "file_path": "b.wav"},
        ],
    }
    evs = import_judge_report(report, default_lat=47.66, default_lon=-122.35)
    assert len(evs) == 2
    assert all(e.source == "judge" for e in evs)
    assert evs[0].lat != evs[1].lat or evs[0].lon != evs[1].lon
    assert evs[0].meta["judge_session_id"] == "s1"


def test_prepare_for_judge_ranks_by_score():
    evs = [
        Event(id="low", title="n", description="", lat=1, lon=1, source="user",
              timestamp="2026-01-01T00:00:00Z", tags=[], fracture_score=10),
        Event(id="high", title="portal", description="rift", lat=2, lon=2, source="user",
              timestamp="2026-01-01T00:00:00Z", tags=[], fracture_score=90),
    ]
    man = prepare_for_judge(evs)
    assert man["generated_for"] == "Judge"
    assert man["rift_events"][0]["rift_id"] == "high"
    assert "suggested_media" in man["rift_events"][0]



def _report(*, site=None, top=None, events=None):
    data = {
        "session_id": "s1",
        "timestamp": "2026-06-22T00:00:00Z",
        "events": events or [
            {"event_id": "e1", "modality": "video", "description": "kinematic transient", "score": 8.0, "file_path": "a.mp4"},
        ],
    }
    if top is not None:
        data["default_lat"], data["default_lon"] = top
    if site is not None:
        data.setdefault("parameters", {})["site"] = {"lat": site[0], "lon": site[1]}
    return data


def _near(ev, lat, lon, tol=0.01):
    return abs(ev.lat - lat) <= tol and abs(ev.lon - lon) <= tol


def test_import_uses_top_level_embedded_coords():
    evs = import_judge_report(_report(top=(47.66, -122.35)))
    assert len(evs) == 1
    assert _near(evs[0], 47.66, -122.35)
    assert evs[0].meta["judge_site_origin"] == "report"
    # Must not silently land near NYC when the report declared Fremont.
    assert not _near(evs[0], NYC_DEFAULT_LAT, NYC_DEFAULT_LON)


def test_import_uses_parameters_site_when_top_level_absent():
    evs = import_judge_report(_report(site=(47.66, -122.35)))
    assert len(evs) == 1
    assert _near(evs[0], 47.66, -122.35)
    assert evs[0].meta["judge_site_origin"] == "report"


def test_import_request_coords_override_embedded():
    evs = import_judge_report(
        _report(top=(47.66, -122.35), site=(47.66, -122.35)),
        default_lat=34.05,
        default_lon=-118.25,
    )
    assert _near(evs[0], 34.05, -118.25)
    assert evs[0].meta["judge_site_origin"] == "request"


def test_import_without_coords_defaults_to_nyc():
    evs = import_judge_report(_report())
    assert _near(evs[0], NYC_DEFAULT_LAT, NYC_DEFAULT_LON)
    assert evs[0].meta["judge_site_origin"] == "default"


def test_import_half_pair_refused():
    with pytest.raises(SiteCoordinateError, match="complete"):
        import_judge_report({**_report(), "default_lat": 47.66})
    with pytest.raises(SiteCoordinateError, match="complete"):
        import_judge_report(_report(), default_lat=47.66)


def test_import_out_of_range_and_nonfinite_refused():
    with pytest.raises(SiteCoordinateError, match="range"):
        import_judge_report(_report(top=(91.0, 0.0)))
    with pytest.raises(SiteCoordinateError, match="range"):
        import_judge_report(_report(site=(0.0, 181.0)))
    with pytest.raises(SiteCoordinateError, match="finite"):
        import_judge_report(_report(top=(float("nan"), 0.0)))
    with pytest.raises(SiteCoordinateError, match="finite"):
        import_judge_report(_report(), default_lat=float("inf"), default_lon=0.0)


def test_import_conflicting_report_fields_refused():
    with pytest.raises(SiteCoordinateError, match="conflict"):
        import_judge_report(_report(top=(47.66, -122.35), site=(34.05, -118.25)))


def test_resolve_agrees_on_matching_field_locations():
    lat, lon, origin = resolve_judge_site_coords(_report(top=(47.66, -122.35), site=(47.66, -122.35)))
    assert (lat, lon, origin) == (47.66, -122.35, "report")
