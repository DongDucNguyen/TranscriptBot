from types import SimpleNamespace

import pytest

from extractors import whisper_extractor as wx
from services.errors import ErrorCode, TranscriptError


class FakeModel:
    def __init__(self):
        self.calls = []

    def transcribe(self, path, language=None, beam_size=5):
        self.calls.append((path, language))
        segs = iter([
            SimpleNamespace(text=" สวัสดี ", start=0.0, end=1.5),
            SimpleNamespace(text=" ครับ", start=1.5, end=2.0),
        ])
        return segs, SimpleNamespace(language=language or "th", language_probability=0.98765, duration=2.0)


@pytest.fixture
def fake_model(monkeypatch):
    model = FakeModel()
    loaded = []
    monkeypatch.setattr(wx, "_load_model", lambda name, gpu: loaded.append((name, gpu)) or model)
    monkeypatch.setattr(wx, "decode_audio", lambda path: [0.0] * 16000)
    model.loaded = loaded
    return model


def _write_wav(path, seconds=1.0, rate=22050):
    import math
    import struct
    import wave

    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(rate)
        frames = b"".join(
            struct.pack("<hh", v, v)
            for v in (int(8000 * math.sin(2 * math.pi * 440 * i / rate)) for i in range(int(rate * seconds)))
        )
        w.writeframes(frames)


def test_decode_real_wav_resamples_to_16k_mono(tmp_path):
    pytest.importorskip("av")
    pytest.importorskip("faster_whisper")
    wav = tmp_path / "tone.wav"
    _write_wav(wav, seconds=1.0)
    audio = wx.decode_audio(str(wav))
    assert abs(len(audio) - 16000) < 400
    assert str(audio.dtype) == "float32" and float(abs(audio).max()) <= 1.0
    fallback = wx._decode_with_pyav(str(wav))
    assert abs(len(fallback) - 16000) < 400


def test_empty_audio_rejected(tmp_path, monkeypatch, settings):
    monkeypatch.setattr(wx, "_load_model", lambda name, gpu: FakeModel())
    monkeypatch.setattr(wx, "decode_audio", lambda path: [])
    audio = tmp_path / "a.wav"
    audio.write_bytes(b"x")
    with pytest.raises(TranscriptError) as exc:
        wx.transcribe_audio(audio, settings=settings)
    assert exc.value.code == ErrorCode.EXTRACTOR_FAILED


def test_transcribe_audio(tmp_path, fake_model, settings):
    audio = tmp_path / "a.wav"
    audio.write_bytes(b"x")
    data = wx.transcribe_audio(audio, language="th", settings=settings)
    assert data["source"] == "faster-whisper" and data["language"] == "th"
    assert data["segments"] == [
        {"text": "สวัสดี", "start": 0.0, "duration": 1.5},
        {"text": "ครับ", "start": 1.5, "duration": 0.5},
    ]
    assert data["text"] == "สวัสดี\nครับ"
    assert data["language_probability"] == 0.9877
    assert fake_model.loaded == [("small", False)]


def test_gpu_model_choice(tmp_path, fake_model, settings):
    audio = tmp_path / "a.wav"
    audio.write_bytes(b"x")
    wx.transcribe_audio(audio, gpu=True, settings=settings)
    assert fake_model.loaded == [("large-v3", True)]


def test_missing_audio_file(settings):
    with pytest.raises(TranscriptError):
        wx.transcribe_audio("does-not-exist.wav", settings=settings)


def test_extract_requires_permission(settings):
    with pytest.raises(TranscriptError) as exc:
        wx.extract("abcdefghijk", None, settings)
    assert exc.value.code == ErrorCode.NO_TRANSCRIPT
    assert "--allow-audio" in exc.value.message


def test_extract_with_audio_file(tmp_path, fake_model, settings):
    audio = tmp_path / "a.m4a"
    audio.write_bytes(b"x")
    data = wx.extract("abcdefghijk", "th", settings, audio_file=str(audio))
    assert data["segments"][0]["text"] == "สวัสดี"


def test_extract_downloads_audio_when_allowed(tmp_path, fake_model, settings, monkeypatch):
    pytest.importorskip("faster_whisper")
    downloaded = []

    def fake_download(video_id, workdir, timeout):
        p = workdir / "audio.webm"
        p.write_bytes(b"x")
        downloaded.append((video_id, p, timeout))
        return p

    monkeypatch.setattr(wx, "download_audio", fake_download)
    data = wx.extract("abcdefghijk", None, settings, allow_audio_download=True)
    assert data["language"] == "th"
    assert downloaded[0][0] == "abcdefghijk" and downloaded[0][2] == settings.audio_download_timeout
    assert not downloaded[0][1].exists()  # thư mục tạm đã được dọn


def test_model_failure_is_wrapped(tmp_path, monkeypatch, settings):
    class Broken:
        def transcribe(self, *a, **k):
            raise RuntimeError("cuda missing")

    monkeypatch.setattr(wx, "_load_model", lambda name, gpu: Broken())
    monkeypatch.setattr(wx, "decode_audio", lambda path: [0.0] * 10)
    audio = tmp_path / "a.wav"
    audio.write_bytes(b"x")
    with pytest.raises(TranscriptError) as exc:
        wx.transcribe_audio(audio, settings=settings)
    assert exc.value.code == ErrorCode.EXTRACTOR_FAILED
