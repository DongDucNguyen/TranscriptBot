import json
import time

from services import output
from services.cache import JobStore, TranscriptCache


def test_cache_roundtrip_and_keys(cache):
    data = {"video_id": "abcdefghijk", "text": "สวัสดี"}
    assert cache.get("abcdefghijk", None) is None
    cache.set("abcdefghijk", None, data)
    assert cache.get("abcdefghijk", None) == data
    assert cache.get("abcdefghijk", "AUTO") == data  # key không phân biệt hoa thường
    assert cache.get("abcdefghijk", "th") is None
    cache.set("abcdefghijk", "th", {"x": 1})
    cache.delete("abcdefghijk", "th")
    assert cache.get("abcdefghijk", "th") is None
    cache.delete("abcdefghijk")
    assert cache.get("abcdefghijk", None) is None


def test_cache_ttl(tmp_path, monkeypatch):
    c = TranscriptCache(tmp_path / "c.db", ttl_days=1)
    c.set("abcdefghijk", "en", {"a": 1})
    real = time.time
    monkeypatch.setattr(time, "time", lambda: real() + 2 * 86400)
    assert c.get("abcdefghijk", "en") is None
    c.close()


def test_cache_no_ttl(tmp_path, monkeypatch):
    c = TranscriptCache(tmp_path / "c.db", ttl_days=0)
    c.set("abcdefghijk", "en", {"a": 1})
    real = time.time
    monkeypatch.setattr(time, "time", lambda: real() + 1000 * 86400)
    assert c.get("abcdefghijk", "en") == {"a": 1}
    c.close()


def test_cache_persists(tmp_path):
    path = tmp_path / "c.db"
    c = TranscriptCache(path)
    c.set("abcdefghijk", "en", {"a": 1})
    c.close()
    c2 = TranscriptCache(path)
    assert c2.get("abcdefghijk", "en") == {"a": 1}
    c2.close()


def test_job_store(tmp_path):
    store = JobStore(tmp_path / "j.db")
    store.create("j1", "abcdefghijk", "th")
    assert store.get("j1")["status"] == "queued"
    assert store.find_active("abcdefghijk", "th")["id"] == "j1"
    assert store.find_active("abcdefghijk", None) is None
    store.update("j1", "succeeded", result={"text": "ไทย"})
    job = store.get("j1")
    assert job["result"] == {"text": "ไทย"} and job["status"] == "succeeded"
    assert store.find_active("abcdefghijk", "th") is None
    store.create("j2", "abcdefghijk", None)
    assert store.fail_interrupted() == 1
    assert store.get("j2")["error"]["code"] == "internal"
    assert store.get("missing") is None
    store.close()


DATA = {
    "video_id": "_wSQ2IWqPGU",
    "language": "th",
    "source": "youtube-transcript-api",
    "segments": [
        {"text": "สวัสดีครับ", "start": 0.0, "duration": 1.25},
        {"text": "ทดสอบ", "start": 3661.5, "duration": 0.0},
        {"text": "จบ", "start": 3700.0, "duration": 0.0},
    ],
}


def test_timestamps():
    assert output.format_timestamp(3661.5) == "01:01:01.500"
    assert output.format_timestamp(3661.5, srt=True) == "01:01:01,500"
    assert output.format_timestamp(-1) == "00:00:00.000"
    assert output.format_timestamp(59.9996) == "00:01:00.000"


def test_to_txt_and_srt():
    assert output.to_txt(DATA) == "สวัสดีครับ\nทดสอบ\nจบ\n"
    assert output.to_txt(DATA, timestamps=True).splitlines()[1] == "[01:01:01.500] ทดสอบ"
    srt = output.to_srt(DATA)
    blocks = srt.strip().split("\n\n")
    assert blocks[0] == "1\n00:00:00,000 --> 00:00:01,250\nสวัสดีครับ"
    assert "01:01:01,500 --> 01:01:40,000" in blocks[1]  # duration 0 -> tới segment kế tiếp
    assert "01:01:40,000 --> 01:01:42,000" in blocks[2]  # segment cuối duration 0 -> +2s


def test_srt_trims_overlapping_cues():
    data = {"segments": [
        {"text": "a", "start": 5.64, "duration": 5.44},
        {"text": "b", "start": 8.36, "duration": 2.72},
        {"text": "c", "start": 8.36, "duration": 1.0},  # cùng thời điểm bắt đầu -> giữ nguyên
    ]}
    blocks = output.to_srt(data).strip().split("\n\n")
    assert "00:00:05,640 --> 00:00:08,360" in blocks[0]
    assert "00:00:08,360 --> 00:00:11,080" in blocks[1]
    assert "00:00:08,360 --> 00:00:09,360" in blocks[2]


def test_save_unicode_and_names(tmp_path):
    files = output.save(DATA, tmp_path, timestamps=False, raw_subtitle="WEBVTT\n")
    folder = tmp_path / "_wSQ2IWqPGU"  # giữ dấu "_" ở đầu video ID
    assert set(files) == {"json", "txt", "srt", "source_vtt"}
    assert (folder / "th.txt").read_text(encoding="utf-8") == "สวัสดีครับ\nทดสอบ\nจบ\n"
    loaded = json.loads((folder / "th.json").read_text(encoding="utf-8"))
    assert loaded["segments"][0]["text"] == "สวัสดีครับ"
    assert "สวัสดี" in (folder / "th.json").read_text(encoding="utf-8")  # ensure_ascii=False
    # Lần lưu sau từ nguồn khác: xóa VTT cũ không còn khớp
    output.save(DATA, tmp_path, formats=("txt",))
    assert not (folder / "th.source.vtt").exists()


def test_safe_name():
    assert output.safe_name("-yctEs-LEmE") == "-yctEs-LEmE"
    assert output.safe_name("../../etc") == "_.._etc"
    assert output.safe_name("..") == "unknown"
    assert output.safe_name("zh-Hans") == "zh-Hans"
    assert output.safe_name("") == "unknown"
