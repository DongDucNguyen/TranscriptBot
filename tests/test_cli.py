import json

import pytest

import main
from services.errors import ErrorCode, TranscriptError
from services.transcript_service import TranscriptService
from tests.conftest import make_raw


class FakeApi:
    def __init__(self):
        self.calls = []

    def __call__(self, video_id, lang, settings, **opts):
        self.calls.append(video_id)
        if video_id == "unavailabl1":
            raise TranscriptError(ErrorCode.VIDEO_UNAVAILABLE, "gone")
        return make_raw(language=lang or "en", segments=None) | {
            "segments": [{"text": "ภาษาไทย", "start": 0, "duration": 1}]
        }


def none(*a, **k):
    raise TranscriptError(ErrorCode.NO_TRANSCRIPT, "none")


@pytest.fixture
def svc(settings, cache):
    return TranscriptService(settings, cache=cache, extractors={"api": FakeApi(), "ytdlp": none, "whisper": none})


def test_single_url(svc, capsys, settings):
    code = main.main(["https://youtu.be/dQw4w9WgXcQ", "--lang", "th"], service=svc)
    out = capsys.readouterr().out
    assert code == 0 and "✓ dQw4w9WgXcQ" in out and "lang=th" in out
    assert (settings.output_dir / "dQw4w9WgXcQ" / "th.txt").read_text(encoding="utf-8") == "ภาษาไทย\n"
    assert (settings.output_dir / "dQw4w9WgXcQ" / "th.srt").exists()


def test_video_id_starting_with_dash(svc, capsys):
    code = main.main(["-yctEs-LEmE", "--formats", "json"], service=svc)
    assert code == 0 and "✓ -yctEs-LEmE" in capsys.readouterr().out
    assert svc.extractors["api"].calls == ["-yctEs-LEmE"]


def test_batch_dedupe_state_and_json(svc, capsys, settings, tmp_path):
    batch = tmp_path / "urls.txt"
    batch.write_text(
        "﻿# danh sách\n"
        "https://www.youtube.com/watch?v=dQw4w9WgXcQ\n"
        "\n"
        "https://youtu.be/dQw4w9WgXcQ\n"
        "unavailabl1\n"
        "https://evil.com/x\n",
        encoding="utf-8",
    )
    code = main.main(["--batch", str(batch), "--json", "--formats", "txt"], service=svc)
    captured = capsys.readouterr()
    assert code == 1
    assert svc.extractors["api"].calls == ["dQw4w9WgXcQ", "unavailabl1"]
    results = json.loads(captured.out[captured.out.index("["): captured.out.rindex("]") + 1])
    assert [r["status"] for r in results] == ["ok", "error", "error"]
    assert results[1]["error"]["code"] == "video_unavailable"
    assert "Done: 1/3 succeeded" in captured.out
    state = json.loads((settings.output_dir / "batch_state.json").read_text(encoding="utf-8"))
    assert state["dQw4w9WgXcQ|auto"]["status"] == "ok"
    assert state["unavailabl1|auto"] == {"status": "error", "error": "video_unavailable"}


@pytest.mark.parametrize(
    "argv",
    [[], ["dQw4w9WgXcQ", "--formats", "pdf"], ["dQw4w9WgXcQ", "--audio-file", "nope.wav"],
     ["--batch", "missing-file.txt"]],
)
def test_usage_errors(svc, argv):
    assert main.main(argv, service=svc) == 2


def test_error_exit_code(svc, capsys):
    assert main.main(["unavailabl1"], service=svc) == 1
    assert "video_unavailable" in capsys.readouterr().err


def test_read_batch(tmp_path):
    f = tmp_path / "b.txt"
    f.write_text("a\n # c\n\n b \n", encoding="utf-8")
    assert main.read_batch(f) == ["a", "b"]
