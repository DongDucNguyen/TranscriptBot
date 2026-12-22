import pytest

from services.errors import ErrorCode, TranscriptError
from services.url import canonical_url, get_video_id

VID = "dQw4w9WgXcQ"


@pytest.mark.parametrize(
    "value",
    [
        VID,
        f"https://www.youtube.com/watch?v={VID}",
        f"https://youtube.com/watch?v={VID}&t=42s&list=PL123",
        f"http://m.youtube.com/watch?feature=share&v={VID}",
        f"https://music.youtube.com/watch?v={VID}",
        f"https://youtu.be/{VID}",
        f"https://youtu.be/{VID}?si=abc",
        f"https://www.youtube.com/shorts/{VID}",
        f"https://www.youtube.com/live/{VID}?feature=share",
        f"https://www.youtube.com/embed/{VID}",
        f"https://www.youtube-nocookie.com/embed/{VID}",
        f"https://WWW.YOUTUBE.COM/watch?v={VID}",
        f"www.youtube.com/watch?v={VID}",
        f"youtu.be/{VID}",
        f"  https://youtu.be/{VID}  ",
    ],
)
def test_valid_urls(value):
    assert get_video_id(value) == VID


@pytest.mark.parametrize("vid", ["-yctEs-LEmE", "_wSQ2IWqPGU"])
def test_ids_starting_with_dash_or_underscore(vid):
    assert get_video_id(vid) == vid
    assert get_video_id(f"https://youtu.be/{vid}") == vid


@pytest.mark.parametrize(
    "value",
    [
        "",
        "   ",
        "abc",
        "https://example.com/watch?v=dQw4w9WgXcQ",
        "https://youtube.com.evil.com/watch?v=dQw4w9WgXcQ",
        "https://evil.com/youtu.be/dQw4w9WgXcQ",
        "https://youtube.com@evil.com/watch?v=dQw4w9WgXcQ",
        "https://user:pass@www.youtube.com/watch?v=dQw4w9WgXcQ",
        "https://www.youtube.com:8080/watch?v=dQw4w9WgXcQ",
        "ftp://youtube.com/watch?v=dQw4w9WgXcQ",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "https://www.youtube.com/watch?v=short",
        "https://www.youtube.com/watch?v=dQw4w9WgXcQX",
        "https://www.youtube.com/channel/UC123",
        "https://www.youtube.com/watch",
        "https://youtu.be/",
        "http://127.0.0.1/watch?v=dQw4w9WgXcQ",
    ],
)
def test_invalid_urls(value):
    with pytest.raises(TranscriptError) as exc:
        get_video_id(value)
    assert exc.value.code == ErrorCode.INVALID_URL


def test_non_string():
    with pytest.raises(TranscriptError):
        get_video_id(None)


def test_canonical_url():
    assert canonical_url(VID) == f"https://www.youtube.com/watch?v={VID}"
