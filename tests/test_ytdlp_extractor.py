import json
import subprocess
from pathlib import Path

import pytest

from extractors import ytdlp_extractor as yx
from services.errors import ErrorCode, TranscriptError

MANUAL_VTT = """WEBVTT
Kind: captions
Language: en

00:00:01.000 --> 00:00:02.500
Hello &amp; welcome

00:00:02.500 --> 00:00:04.000
<i>second</i> line
continues

00:00:04.000 --> 00:00:05.000
no

00:00:05.000 --> 00:00:06.000
no
"""

# Cấu trúc thật của phụ đề tự động YouTube (rút gọn), có [เพลง] lặp lại thật ở 2 cue.
# "~" là dòng chỉ chứa một dấu cách (YouTube giữ các dòng này).
ROLLING_VTT = """WEBVTT
Kind: captions
Language: th

00:00:00.320 --> 00:00:03.990 align:start position:0%
~
ที่<00:00:00.520><c>โคราช</c><00:00:01.040><c>นะ</c>

00:00:03.990 --> 00:00:04.000 align:start position:0%
ที่โคราชนะ
~

00:00:04.000 --> 00:00:07.070 align:start position:0%
ที่โคราชนะ
ควร<00:00:04.200><c>จะ</c><00:00:04.359><c>ขึ้น</c>

00:00:07.070 --> 00:00:07.080 align:start position:0%
ควรจะขึ้น
~

00:00:07.080 --> 00:00:07.090 align:start position:0%
~
~

00:00:07.090 --> 00:00:20.000 align:start position:0%
~
[เพลง]

00:00:20.000 --> 00:00:20.010 align:start position:0%
~
~

00:00:20.010 --> 00:00:30.000 align:start position:0%
~
[เพลง]

00:00:30.000 --> 00:00:30.010 align:start position:0%
~
~

00:00:30.010 --> 00:00:30.300 align:start position:0%
~
โห

00:00:30.300 --> 00:00:30.310 align:start position:0%
โห
~

00:00:30.310 --> 00:00:33.000 align:start position:0%
โห
พูด<00:00:31.000><c>ซ้ำ</c>

00:00:33.000 --> 00:00:36.000 align:start position:0%
พูดซ้ำ
พูด<00:00:34.000><c>ซ้ำ</c>
"""
ROLLING_VTT = "\n".join(" " if line == "~" else line for line in ROLLING_VTT.split("\n"))


def test_parse_manual_vtt():
    segs = yx.parse_vtt(MANUAL_VTT)
    assert [s["text"] for s in segs] == ["Hello & welcome", "second line\ncontinues", "no", "no"]
    assert segs[0]["start"] == 1.0 and segs[0]["duration"] == 1.5  # không bị làm tròn xuống giây


def test_parse_rolling_vtt():
    segs = yx.parse_vtt(ROLLING_VTT)
    texts = [s["text"] for s in segs]
    assert texts == ["ที่โคราชนะ", "ควรจะขึ้น", "[เพลง]", "[เพลง]", "โห", "พูดซ้ำ", "พูดซ้ำ"]
    assert segs[0]["start"] == pytest.approx(0.32)
    assert segs[1]["start"] == pytest.approx(4.0)
    assert segs[3]["start"] == pytest.approx(20.01)


def test_parse_invalid_vtt():
    with pytest.raises(TranscriptError) as exc:
        yx.parse_vtt("not a vtt file at all")
    assert exc.value.code == ErrorCode.EXTRACTOR_FAILED


def _fmt():
    return [{"ext": "vtt", "url": "https://example.invalid"}]


def test_choose_manual_requested():
    info = {"subtitles": {"en": _fmt(), "th": _fmt(), "live_chat": _fmt()}, "automatic_captions": {}}
    assert yx.choose_track(info, "th") == ("th", False, "requested language 'th' (manual)")


def test_choose_auto_requested_orig_only():
    info = {"subtitles": {}, "language": "en",
            "automatic_captions": {"en-orig": _fmt(), "en": _fmt(), "th": _fmt()}}
    key, gen, _ = yx.choose_track(info, "en")
    assert (key, gen) == ("en-orig", True)
    # "th" chỉ là bản dịch máy của ASR tiếng Anh -> không chấp nhận
    with pytest.raises(TranscriptError) as exc:
        yx.choose_track(info, "th")
    assert exc.value.code == ErrorCode.NO_TRANSCRIPT


def test_choose_without_orig_marker_uses_video_language():
    info = {"subtitles": {}, "language": "th", "automatic_captions": {"th": _fmt(), "en": _fmt()}}
    assert yx.choose_track(info, "th")[:2] == ("th", True)
    with pytest.raises(TranscriptError):
        yx.choose_track(info, "en")


def test_choose_default_dubbed_video_uses_info_language():
    info = {"subtitles": {}, "language": "th",
            "automatic_captions": {"en-orig": _fmt(), "th-orig": _fmt(), "fr": _fmt()}}
    assert yx.choose_track(info)[:2] == ("th-orig", True)


def test_choose_default_prefers_manual_in_spoken_language():
    info = {"subtitles": {"de": _fmt(), "en-US": _fmt()}, "language": "en",
            "automatic_captions": {"en-orig": _fmt()}}
    assert yx.choose_track(info)[:2] == ("en-US", False)


def test_choose_default_fallbacks():
    assert yx.choose_track({"subtitles": {"ja": _fmt()}, "automatic_captions": {}})[:2] == ("ja", False)
    info = {"subtitles": {}, "language": "xx", "automatic_captions": {"vi-orig": _fmt()}}
    assert yx.choose_track(info)[:2] == ("vi-orig", True)
    with pytest.raises(TranscriptError) as exc:
        yx.choose_track({"subtitles": {"live_chat": _fmt()}, "automatic_captions": {}})
    assert exc.value.code == ErrorCode.NO_TRANSCRIPT


@pytest.mark.parametrize(
    "stderr,code",
    [
        ("ERROR: [youtube] x: Sign in to confirm your age.", ErrorCode.ACCESS_RESTRICTED),
        ("ERROR: [youtube] x: Private video. Sign in", ErrorCode.ACCESS_RESTRICTED),
        ("ERROR: Join this channel to get access to members-only content", ErrorCode.ACCESS_RESTRICTED),
        ("ERROR: [youtube] x: Sign in to confirm you're not a bot", ErrorCode.RATE_LIMITED),
        ("ERROR: Unable to download: HTTP Error 429: Too Many Requests", ErrorCode.RATE_LIMITED),
        ("ERROR: [youtube] x: Video unavailable", ErrorCode.VIDEO_UNAVAILABLE),
        ("ERROR: Unable to download webpage: <urlopen error [Errno 11001] getaddrinfo failed>", ErrorCode.NETWORK),
        ("ERROR: read operation timed out", ErrorCode.TIMEOUT),
        ("something odd", ErrorCode.EXTRACTOR_FAILED),
    ],
)
def test_classify_stderr(stderr, code):
    assert yx.classify_stderr(stderr) == code


def test_run_ytdlp_errors(monkeypatch):
    def timeout(*a, **k):
        raise subprocess.TimeoutExpired(cmd="yt-dlp", timeout=1)

    monkeypatch.setattr(subprocess, "run", timeout)
    with pytest.raises(TranscriptError) as exc:
        yx.run_ytdlp(["x"], 1)
    assert exc.value.code == ErrorCode.TIMEOUT

    def failed(*a, **k):
        raise subprocess.CalledProcessError(1, "yt-dlp", stderr="WARNING: x\nERROR: [youtube] abc: Video unavailable")

    monkeypatch.setattr(subprocess, "run", failed)
    with pytest.raises(TranscriptError) as exc:
        yx.run_ytdlp(["x"], 1)
    assert exc.value.code == ErrorCode.VIDEO_UNAVAILABLE
    assert exc.value.message.startswith("ERROR: [youtube] abc")


def test_run_ytdlp_uses_arg_list_without_shell(monkeypatch):
    seen = {}

    def fake_run(cmd, **kwargs):
        seen["cmd"], seen["kwargs"] = cmd, kwargs
        return subprocess.CompletedProcess(cmd, 0, "{}", "")

    monkeypatch.setattr(subprocess, "run", fake_run)
    yx.run_ytdlp(["--version"], 5)
    assert isinstance(seen["cmd"], list) and "--ignore-config" in seen["cmd"]
    assert seen["kwargs"]["timeout"] == 5 and seen["kwargs"]["check"] is True
    assert not seen["kwargs"].get("shell")


def test_extract_end_to_end_with_fake_ytdlp(monkeypatch):
    info = {"id": "abcdefghijk", "title": "T", "duration": 40, "language": "th",
            "subtitles": {}, "automatic_captions": {"th-orig": _fmt()}}
    calls = []

    def fake_run(args, timeout, source=yx.SOURCE):
        calls.append(args)
        if "--dump-single-json" in args:
            return subprocess.CompletedProcess(args, 0, json.dumps(info), "")
        out_tpl = args[args.index("-o") + 1]
        assert "--write-auto-subs" in args
        assert args[args.index("--sub-langs") + 1] == r"^th\-orig$"
        Path(out_tpl.replace("%(ext)s", "th-orig.vtt")).write_text(ROLLING_VTT, encoding="utf-8")
        return subprocess.CompletedProcess(args, 0, "", "")

    monkeypatch.setattr(yx, "run_ytdlp", fake_run)
    data = yx.extract("abcdefghijk")
    assert data["language"] == "th" and data["is_generated"] is True
    assert data["video_duration"] == 40 and data["title"] == "T"
    assert data["raw_subtitle"] == ROLLING_VTT
    assert len(data["segments"]) == 7
    assert len(calls) == 2


def test_extract_no_file_produced(monkeypatch):
    info = {"subtitles": {"en": _fmt()}, "automatic_captions": {}}

    def fake_run(args, timeout, source=yx.SOURCE):
        return subprocess.CompletedProcess(args, 0, json.dumps(info), "")

    monkeypatch.setattr(yx, "run_ytdlp", fake_run)
    with pytest.raises(TranscriptError) as exc:
        yx.extract("abcdefghijk")
    assert exc.value.code == ErrorCode.NO_TRANSCRIPT
