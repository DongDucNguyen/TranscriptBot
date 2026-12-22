import time

import pytest
from fastapi.testclient import TestClient

from app import create_app
from services.errors import ErrorCode, TranscriptError
from services.transcript_service import TranscriptService
from tests.conftest import make_raw

VID = "dQw4w9WgXcQ"


@pytest.fixture
def client(settings, cache):
    def api_extractor(video_id, lang, settings, **opts):
        if video_id == "unavailabl1":
            raise TranscriptError(ErrorCode.VIDEO_UNAVAILABLE, "gone")
        time.sleep(0.05)
        return make_raw(language=lang or "en")

    def none(*a, **k):
        raise TranscriptError(ErrorCode.NO_TRANSCRIPT, "none")

    svc = TranscriptService(settings, cache=cache, extractors={"api": api_extractor, "ytdlp": none, "whisper": none})
    with TestClient(create_app(service=svc)) as c:
        yield c


def wait(client, job_id, timeout=5):
    deadline = time.time() + timeout
    while time.time() < deadline:
        job = client.get(f"/jobs/{job_id}").json()
        if job["status"] in ("succeeded", "failed"):
            return job
        time.sleep(0.02)
    raise AssertionError("job did not finish")


def test_health(client):
    assert client.get("/health").json() == {"status": "ok"}


def test_job_lifecycle(client):
    r = client.post("/jobs", json={"url": f"https://youtu.be/{VID}", "language": "th"})
    assert r.status_code == 202
    job = r.json()
    assert job["video_id"] == VID and job["status"] in ("queued", "running", "succeeded")
    done = wait(client, job["id"])
    assert done["status"] == "succeeded"
    assert done["summary"]["segment_count"] == 3 and done["summary"]["language"] == "th"

    res = client.get(f"/jobs/{job['id']}/result")
    assert res.status_code == 200 and res.json()["text"] == "line 0\nline 1\nline 2"
    assert "files" not in res.json()  # không lộ đường dẫn file của server
    txt = client.get(f"/jobs/{job['id']}/result", params={"format": "txt", "timestamps": True})
    assert txt.text.startswith("[00:00:00.000] line 0")
    srt = client.get(f"/jobs/{job['id']}/result", params={"format": "srt"})
    assert srt.text.startswith("1\n00:00:00,000 --> 00:00:01,500\nline 0")
    assert client.get(f"/jobs/{job['id']}/result", params={"format": "exe"}).status_code == 422


def test_duplicate_active_job_is_reused(client):
    a = client.post("/jobs", json={"url": VID}).json()
    b = client.post("/jobs", json={"url": f"https://www.youtube.com/watch?v={VID}"}).json()
    if a["status"] in ("queued", "running") and b["status"] in ("queued", "running"):
        assert a["id"] == b["id"]
    wait(client, a["id"])


def test_result_before_finish_returns_409(client):
    job = client.post("/jobs", json={"url": "aaaaaaaaaa9"}).json()
    r = client.get(f"/jobs/{job['id']}/result")
    assert r.status_code in (200, 409)
    wait(client, job["id"])


def test_failed_job(client):
    job = client.post("/jobs", json={"url": "unavailabl1"}).json()
    done = wait(client, job["id"])
    assert done["status"] == "failed" and done["error"]["code"] == "video_unavailable"
    r = client.get(f"/jobs/{job['id']}/result")
    assert r.status_code == 422 and r.json()["error"]["code"] == "video_unavailable"


@pytest.mark.parametrize(
    "payload",
    [
        {"url": "https://evil.com/watch?v=dQw4w9WgXcQ"},
        {"url": "http://169.254.169.254/latest/meta-data"},
        {"url": "file:///C:/Windows/win.ini"},
    ],
)
def test_ssrf_and_invalid_urls_rejected(client, payload):
    r = client.post("/jobs", json=payload)
    assert r.status_code == 400 and r.json()["detail"]["code"] == "invalid_url"


@pytest.mark.parametrize("payload", [{"url": VID, "language": "../../x"}, {"url": VID, "audio_file": "C:/x.wav"},
                                     {}, {"url": "x" * 3000}])
def test_bad_payloads(client, payload):
    r = client.post("/jobs", json=payload)
    if "audio_file" in payload:
        # Trường lạ bị bỏ qua: client không thể truyền đường dẫn file
        assert r.status_code == 202
        wait(client, r.json()["id"])
    else:
        assert r.status_code == 422


def test_audio_download_disabled_by_default(client):
    r = client.post("/jobs", json={"url": VID, "allow_audio_download": True})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "access_restricted"


def test_batch(client):
    r = client.post("/jobs/batch", json={"urls": [VID, "https://evil.com/x", "aaaaaaaaaa8"], "language": "en"})
    assert r.status_code == 202
    jobs = r.json()["jobs"]
    assert jobs[1]["status"] == "rejected" and jobs[1]["error"]["code"] == "invalid_url"
    for j in (jobs[0], jobs[2]):
        assert wait(client, j["id"])["status"] == "succeeded"


def test_unknown_job(client):
    assert client.get("/jobs/nope").status_code == 404
    assert client.get("/jobs/nope/result").status_code == 404


def test_interrupted_jobs_marked_failed(settings, cache):
    from services.cache import JobStore

    store = JobStore(settings.cache_path)
    store.create("old", VID, None)
    store.close()
    svc = TranscriptService(settings, cache=cache, extractors={"api": lambda *a, **k: make_raw()})
    with TestClient(create_app(service=svc)) as c:
        job = c.get("/jobs/old").json()
        assert job["status"] == "failed" and "interrupted" in job["error"]["message"]


def test_result_clean_param(settings, cache):
    def api_extractor(video_id, lang, settings, **opts):
        return make_raw(segments=None) | {"segments": [
            {"text": "[Music]", "start": 0, "duration": 1},
            {"text": "hello [Applause] world", "start": 1, "duration": 1},
        ]}

    def none(*a, **k):
        raise TranscriptError(ErrorCode.NO_TRANSCRIPT, "none")

    svc = TranscriptService(settings, cache=cache, extractors={"api": api_extractor, "ytdlp": none, "whisper": none})
    with TestClient(create_app(service=svc)) as c:
        job = c.post("/jobs", json={"url": VID}).json()
        wait(c, job["id"])
        raw = c.get(f"/jobs/{job['id']}/result", params={"format": "txt"}).text
        assert raw == "[Music]\nhello [Applause] world\n"
        assert c.get(f"/jobs/{job['id']}/result", params={"format": "txt", "clean": True}).text == "hello world\n"
        data = c.get(f"/jobs/{job['id']}/result", params={"clean": True}).json()
        assert data["segment_count"] == 1 and data["cleaning"]["removed_total"] == 2


def test_result_sentences_param(client):
    job = client.post("/jobs", json={"url": VID}).json()
    wait(client, job["id"])
    url = f"/jobs/{job['id']}/result"
    assert client.get(url, params={"format": "txt", "sentences": True}).text == "line 0 line 1 line 2\n"
    assert client.get(url, params={"sentences": True}).json()["sentences"] == ["line 0 line 1 line 2"]
    r = client.get(url, params={"format": "txt", "sentences": True, "timestamps": True})
    assert r.status_code == 422
