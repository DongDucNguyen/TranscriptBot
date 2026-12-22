import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from config import Settings  # noqa: E402
from services.cache import TranscriptCache  # noqa: E402


def pytest_configure(config):
    config.addinivalue_line("markers", "network: cần Internet/YouTube (bật bằng RUN_NETWORK_TESTS=1)")


@pytest.fixture
def settings(tmp_path):
    return Settings(
        output_dir=tmp_path / "out",
        cache_path=tmp_path / "out" / "cache.sqlite3",
        max_retries=2,
        backoff_base=0.0,
    )


@pytest.fixture
def cache(settings):
    c = TranscriptCache(settings.cache_path, settings.cache_ttl_days)
    yield c
    c.close()


def make_raw(source="youtube-transcript-api", language="en", n=3, generated=False, **extra):
    data = {
        "source": source,
        "language": language,
        "is_generated": generated,
        "segments": [{"text": f"line {i}", "start": i * 2.0, "duration": 1.5} for i in range(n)],
    }
    data.update(extra)
    return data
