"""CLI: lấy transcript YouTube (giữ timestamp) và xuất TXT/JSON/SRT.

Ví dụ:
    python main.py "https://www.youtube.com/watch?v=VIDEO_ID"
    python main.py "https://youtu.be/VIDEO_ID" --lang th
    python main.py --batch urls.txt --lang th
    python main.py URL --list-langs
"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from pathlib import Path

from config import Settings
from services.cleaner import cleaning_summary
from services.errors import TranscriptError
from services.output import SUPPORTED_FORMATS

log = logging.getLogger("transcript-bot")


def _configure_stdio():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="main.py", description="YouTube Transcript Bot")
    p.add_argument("urls", nargs="*", help="YouTube URL(s) hoặc video ID")
    p.add_argument("--batch", type=Path, help="File chứa danh sách URL (mỗi dòng một URL, # là chú thích)")
    p.add_argument("--lang", default=None, help="Mã ngôn ngữ cần lấy, ví dụ: th, en, vi")
    p.add_argument("--formats", default="json,txt,srt", help="Định dạng xuất, ví dụ: json,txt")
    p.add_argument("--timestamps", action="store_true", help="Thêm [hh:mm:ss.mmm] vào mỗi dòng TXT")
    p.add_argument("--clean", action="store_true",
                   help="Lọc bỏ chú thích không phải lời nói: [âm nhạc], [Music], [vỗ tay], ♪, >>, (laughs)...")
    p.add_argument("--sentences", action="store_true",
                   help="TXT: ghép segment rồi tách thành từng câu hoàn chỉnh, mỗi dòng một câu "
                        "(không dùng chung với --timestamps)")
    p.add_argument("--output-dir", type=Path, default=None, help="Thư mục kết quả (mặc định ./outputs)")
    p.add_argument("--no-cache", action="store_true", help="Bỏ qua cache, lấy lại từ nguồn")
    p.add_argument("--source", choices=["auto", "api", "ytdlp", "whisper"], default="auto",
                   help="Ép dùng một extractor cụ thể (mặc định: auto với fallback)")
    p.add_argument("--allow-audio", action="store_true",
                   help="Cho phép tải audio để chạy Whisper khi không có phụ đề "
                        "(chỉ dùng khi bạn có quyền với audio đó)")
    p.add_argument("--audio-file", type=Path, default=None, help="File audio cục bộ (được phép sử dụng) cho Whisper")
    p.add_argument("--gpu", action="store_true", help="Chạy Whisper trên GPU NVIDIA (CUDA)")
    p.add_argument("--list-langs", action="store_true", help="Chỉ liệt kê các track phụ đề hiện có")
    p.add_argument("--json", action="store_true", help="In kết quả tóm tắt dạng JSON ra stdout")
    p.add_argument("-v", "--verbose", action="store_true")
    return p


def read_batch(path: Path) -> list[str]:
    lines = path.read_text(encoding="utf-8-sig").splitlines()
    return [ln.strip() for ln in lines if ln.strip() and not ln.strip().startswith("#")]


def _summary(data: dict) -> dict:
    return {
        "video_id": data["video_id"],
        "status": "ok",
        "source": data["source"],
        "language": data["language"],
        "is_generated": data["is_generated"],
        "segment_count": data["segment_count"],
        "last_caption_end": data["last_caption_end"],
        "validation": data["validation"]["status"],
        "warnings": data["validation"]["warnings"],
        "from_cache": data.get("from_cache", False),
        "files": data.get("files", {}),
    } | ({"cleaning": data["cleaning"]} if data.get("cleaning") else {})


def _list_langs(urls, settings) -> int:
    from extractors.transcript_api import list_tracks
    from services.url import get_video_id

    code = 0
    for url in urls:
        try:
            vid = get_video_id(url)
            tracks = list_tracks(vid, settings.request_timeout)
            print(f"{vid}:")
            for t in tracks:
                kind = "auto" if t["is_generated"] else "manual"
                print(f"  {t['language_code']:<10} {kind:<7} {t['language'] or ''}")
        except TranscriptError as exc:
            print(f"{url}: {exc}", file=sys.stderr)
            code = 1
    return code


def _save_state(path: Path, state: dict):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def main(argv=None, service=None) -> int:
    _configure_stdio()
    parser = build_parser()
    argv = list(sys.argv[1:] if argv is None else argv)
    # Video ID có thể bắt đầu bằng "-" (vd. -yctEs-LEmE): đổi thành URL để argparse không coi là option
    from services.url import VIDEO_ID_RE, canonical_url

    argv = [
        canonical_url(a) if a.startswith("-") and VIDEO_ID_RE.fullmatch(a)
        and a not in parser._option_string_actions else a
        for a in argv
    ]
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.ERROR,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )

    urls = list(args.urls)
    if args.batch:
        try:
            urls += read_batch(args.batch)
        except OSError as exc:
            print(f"Cannot read batch file: {exc}", file=sys.stderr)
            return 2
    if not urls:
        parser.print_usage(sys.stderr)
        print("error: cần ít nhất một URL hoặc --batch", file=sys.stderr)
        return 2

    formats = tuple(f.strip().lower() for f in args.formats.split(",") if f.strip())
    bad = [f for f in formats if f not in SUPPORTED_FORMATS]
    if bad or not formats:
        print(f"error: định dạng không hỗ trợ: {', '.join(bad) or '(trống)'}", file=sys.stderr)
        return 2
    if args.sentences and args.timestamps:
        print("error: --sentences không dùng chung với --timestamps "
              "(câu được ghép lại nên không có timestamp chính xác)", file=sys.stderr)
        return 2
    if args.audio_file and not args.audio_file.is_file():
        print(f"error: không tìm thấy file audio: {args.audio_file}", file=sys.stderr)
        return 2
    if args.audio_file and len(urls) > 1:
        print("error: --audio-file chỉ dùng với một URL", file=sys.stderr)
        return 2

    settings = Settings.from_env()
    if args.output_dir:
        settings = settings.with_overrides(output_dir=args.output_dir, cache_path=args.output_dir / "cache.sqlite3")
    if args.gpu:
        settings = settings.with_overrides(whisper_gpu=True)

    if args.list_langs:
        return _list_langs(urls, settings)

    if service is None:
        from services.transcript_service import TranscriptService

        service = TranscriptService(settings)

    # Loại trùng theo video ID nhưng giữ thứ tự
    from services.url import get_video_id

    state_path = Path(service.settings.output_dir) / "batch_state.json" if len(urls) > 1 else None
    state = {}
    if state_path and state_path.exists():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            state = {}

    results, seen, failures = [], set(), 0
    for url in urls:
        try:
            vid = get_video_id(url)
        except TranscriptError as exc:
            failures += 1
            results.append({"input": url, "status": "error", "error": exc.to_dict()})
            print(f"✗ {url}: {exc}", file=sys.stderr)
            continue
        if vid in seen:
            continue
        seen.add(vid)
        t0 = time.monotonic()
        try:
            data = service.get_transcript(
                vid, args.lang,
                use_cache=not args.no_cache,
                source=args.source,
                allow_audio_download=args.allow_audio,
                audio_file=str(args.audio_file) if args.audio_file else None,
                gpu=True if args.gpu else None,
                formats=formats,
                timestamps=args.timestamps,
                clean=args.clean,
                sentences=args.sentences,
            )
            summary = _summary(data)
            results.append(summary)
            tag = " (cache)" if summary["from_cache"] else ""
            folder = Path(next(iter(summary["files"].values()))).parent if summary["files"] else ""
            print(
                f"✓ {vid}: {summary['segment_count']} segments, lang={summary['language']}"
                f"{' auto' if summary['is_generated'] else ''}, source={summary['source']}{tag} -> {folder}"
            )
            for w in summary["warnings"]:
                print(f"  ! {w}")
            if summary.get("cleaning"):
                print(f"  {cleaning_summary(summary['cleaning'])}")
            state[f"{vid}|{args.lang or 'auto'}"] = {"status": "ok", "language": summary["language"],
                                                    "seconds": round(time.monotonic() - t0, 2)}
        except TranscriptError as exc:
            failures += 1
            results.append({"video_id": vid, "status": "error", "error": exc.to_dict()})
            print(f"✗ {vid}: {exc}", file=sys.stderr)
            for a in exc.attempts:
                print(f"    - {a['source']}: {a['code']}: {a['message']}", file=sys.stderr)
            if exc.code.value == "no_transcript" and not (args.allow_audio or args.audio_file):
                print("    Gợi ý: nếu bạn có quyền với audio, dùng --allow-audio hoặc --audio-file "
                      "để chạy Speech-to-Text (Whisper).", file=sys.stderr)
            state[f"{vid}|{args.lang or 'auto'}"] = {"status": "error", "error": exc.code.value}
        if state_path:
            _save_state(state_path, state)

    if args.json:
        print(json.dumps(results, ensure_ascii=False, indent=2))
    if len(results) > 1:
        print(f"Done: {len(results) - failures}/{len(results)} succeeded")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
