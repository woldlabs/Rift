import io
import json

import pytest

from rift.web.app import create_app


@pytest.fixture
def client(tmp_path):
    app = create_app(store_path=str(tmp_path / "session.json"), seed=True)
    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c


def test_index(client):
    res = client.get("/")
    assert res.status_code == 200
    assert b"RIFT" in res.data


def test_seeded_events_and_portals(client):
    res = client.get("/api/events")
    data = res.get_json()
    assert len(data["events"]) >= 5
    geo = data["geojson"]
    assert geo["type"] == "FeatureCollection"

    portals = client.get("/api/portals").get_json()
    assert portals["count"] >= 1
    assert portals["clusters"][0]["portal_likelihood"] > 0
    assert "sources" in portals["clusters"][0]


def test_add_scan_export(client):
    bad = client.post("/api/add", json={"title": "x", "lat": 200, "lon": 0})
    assert bad.status_code == 400

    ok = client.post("/api/add", json={
        "title": "Field note portal",
        "description": "glowing rift",
        "lat": 47.66,
        "lon": -122.35,
        "source": "user",
    })
    assert ok.status_code == 200
    assert ok.get_json()["event"]["id"]

    scan = client.post("/api/scan", json={"count": 3})
    assert scan.get_json()["added"] == 3

    exp = client.get("/api/export")
    payload = json.loads(exp.data)
    assert "events" in payload

    kml = client.get("/api/export?format=kml")
    assert b"<kml" in kml.data

    geo = client.get("/api/export?format=geojson")
    assert json.loads(geo.data)["type"] == "FeatureCollection"

    man = client.get("/api/judge_manifest")
    body = json.loads(man.data)
    assert body["generated_for"] == "Judge"


def test_upload_local_json(client):
    data = json.dumps([
        {"title": "Hiker", "lat": 48.85, "lon": 2.35, "description": "stone arch vanished"}
    ]).encode()
    res = client.post(
        "/api/upload",
        data={"file": (io.BytesIO(data), "sightings.json")},
        content_type="multipart/form-data",
    )
    assert res.status_code == 200
    assert res.get_json()["added"] == 1


def test_upload_judge_report(client):
    report = {
        "session_id": "abc",
        "events": [
            {"event_id": "j1", "modality": "video", "description": "flow spike", "score": 9, "file_path": "a.mp4"}
        ],
    }
    raw = json.dumps(report).encode()
    res = client.post(
        "/api/upload",
        data={"file": (io.BytesIO(raw), "demo_report.json")},
        content_type="multipart/form-data",
    )
    body = res.get_json()
    assert body["added"] == 1
    assert body["events"][0]["source"] == "judge"


def test_stats_and_clear(client):
    stats = client.get("/api/stats").get_json()
    assert stats["total"] >= 5
    assert "by_source" in stats
    cleared = client.post("/api/clear").get_json()
    assert cleared["remaining"] >= 1


def test_scan_missing_fixture_is_400(client, tmp_path, monkeypatch):
    monkeypatch.setenv("RIFT_WEB_INTEL_FIXTURE", str(tmp_path / "missing.json"))
    res = client.post("/api/scan", json={"provider": "fixture", "count": 3})
    assert res.status_code == 400
    assert "fixture" in (res.get_json().get("error") or "").lower()


def test_scan_fixture_provider(client):
    res = client.post("/api/scan", json={"provider": "fixture", "count": 3})
    body = res.get_json()
    assert res.status_code == 200
    assert body["provider"] == "fixture"
    assert body["added"] == 3
    assert all(e["source"] == "internet" for e in body["events"])
    assert any("fixture" in (e.get("tags") or []) for e in body["events"])


def test_bad_query_params_and_source(client):
    bad_score = client.get("/api/events?min_score=nope")
    assert bad_score.status_code == 400
    bad_count = client.post("/api/scan", json={"count": "x"})
    assert bad_count.status_code == 400
    bad_src = client.post("/api/add", json={"title": "x", "lat": 1, "lon": 2, "source": "twitter"})
    assert bad_src.status_code == 400


def test_index_template_shipped():
    from pathlib import Path
    from rift.web import app as webapp

    template = Path(webapp.__file__).parent / "templates" / "index.html"
    assert template.is_file()



def _judge_report(**kwargs):
    data = {
        "session_id": "abc",
        "events": [
            {"event_id": "j1", "modality": "video", "description": "flow spike", "score": 9, "file_path": "a.mp4"}
        ],
    }
    data.update(kwargs)
    return data


def _near_pin(event, lat, lon, tol=0.01):
    return abs(event["lat"] - lat) <= tol and abs(event["lon"] - lon) <= tol


def test_upload_judge_report_uses_embedded_site(client):
    report = _judge_report(default_lat=47.66, default_lon=-122.35)
    raw = json.dumps(report).encode()
    res = client.post(
        "/api/upload",
        data={"file": (io.BytesIO(raw), "demo_report.json")},
        content_type="multipart/form-data",
    )
    body = res.get_json()
    assert res.status_code == 200
    assert body["added"] == 1
    ev = body["events"][0]
    assert ev["source"] == "judge"
    assert _near_pin(ev, 47.66, -122.35)
    assert ev["meta"]["judge_site_origin"] == "report"
    assert not _near_pin(ev, 40.71, -74.0)


def test_import_judge_json_uses_parameters_site(client):
    report = _judge_report(parameters={"site": {"lat": 47.66, "lon": -122.35}})
    res = client.post("/api/import_judge", json=report)
    body = res.get_json()
    assert res.status_code == 200
    ev = body["events"][0]
    assert _near_pin(ev, 47.66, -122.35)
    assert ev["meta"]["judge_site_origin"] == "report"


def test_import_judge_form_overrides_embedded(client):
    report = _judge_report(default_lat=47.66, default_lon=-122.35)
    res = client.post(
        "/api/import_judge?default_lat=34.05&default_lon=-118.25",
        json=report,
    )
    ev = res.get_json()["events"][0]
    assert res.status_code == 200
    assert _near_pin(ev, 34.05, -118.25)
    assert ev["meta"]["judge_site_origin"] == "request"


def test_import_judge_without_coords_defaults_to_nyc(client):
    res = client.post("/api/import_judge", json=_judge_report())
    ev = res.get_json()["events"][0]
    assert res.status_code == 200
    assert _near_pin(ev, 40.71, -74.0)
    assert ev["meta"]["judge_site_origin"] == "default"


def test_import_judge_invalid_embedded_is_400(client):
    bad = _judge_report(default_lat=91.0, default_lon=0.0)
    res = client.post("/api/import_judge", json=bad)
    assert res.status_code == 400
    assert "range" in (res.get_json().get("error") or "").lower()

    half = _judge_report(default_lat=47.66)
    res2 = client.post("/api/import_judge", json=half)
    assert res2.status_code == 400
    assert "complete" in (res2.get_json().get("error") or "").lower()
