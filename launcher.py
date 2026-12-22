"""Điểm vào của file TranscriptBot.exe.

    TranscriptBot.exe                      -> mở giao diện đồ họa
    TranscriptBot.exe --cli URL [options]  -> chạy CLI (như main.py) trong cửa sổ terminal đang mở
    TranscriptBot.exe --api [--port 8000]  -> chạy API server không giao diện
    TranscriptBot.exe --run-yt-dlp ...     -> (nội bộ) chạy yt-dlp; extractor gọi bằng subprocess
"""
from __future__ import annotations

import os
import sys


def _std_streams_from_handles():
    """Bản .exe dạng cửa sổ có thể có sys.stdout = None dù tiến trình cha đã nối pipe."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        import msvcrt

        kernel32 = ctypes.windll.kernel32
        kernel32.GetStdHandle.restype = ctypes.c_void_p
        for name, num in (("stdout", -11), ("stderr", -12)):
            if getattr(sys, name) is not None:
                continue
            handle = kernel32.GetStdHandle(num)
            if handle in (None, 0, ctypes.c_void_p(-1).value):
                continue
            fd = msvcrt.open_osfhandle(handle, os.O_WRONLY)
            setattr(sys, name, open(fd, "w", encoding="utf-8", errors="replace", buffering=1))
    except Exception:  # noqa: BLE001
        pass


def _attach_parent_console():
    """Cho phép dùng --cli/--api từ cmd/PowerShell dù exe được build dạng cửa sổ."""
    if sys.platform != "win32" or sys.stdout is not None:
        return
    try:
        import ctypes

        if ctypes.windll.kernel32.AttachConsole(-1):
            sys.stdout = open("CONOUT$", "w", encoding="utf-8", errors="replace", buffering=1)
            sys.stderr = open("CONOUT$", "w", encoding="utf-8", errors="replace", buffering=1)
            sys.stdout.write("\n")
    except Exception:  # noqa: BLE001
        pass


def _utf8_streams():
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass


def main() -> int:
    argv = sys.argv[1:]

    if argv[:1] == ["--run-yt-dlp"]:
        _std_streams_from_handles()
        _utf8_streams()
        import yt_dlp

        try:
            yt_dlp.main(argv[1:])
        except SystemExit as exc:
            return exc.code if isinstance(exc.code, int) else (0 if exc.code is None else 1)
        return 0

    if argv[:1] == ["--cli"]:
        _std_streams_from_handles()
        _attach_parent_console()
        from main import main as cli_main

        return cli_main(argv[1:])

    if argv[:1] == ["--api"]:
        _std_streams_from_handles()
        _attach_parent_console()
        import argparse

        import uvicorn

        from app import create_app

        p = argparse.ArgumentParser(prog="TranscriptBot.exe --api")
        p.add_argument("--host", default="127.0.0.1")
        p.add_argument("--port", type=int, default=8000)
        args = p.parse_args(argv[1:])
        uvicorn.run(create_app(), host=args.host, port=args.port, log_config=None if sys.stderr is None else
                    uvicorn.config.LOGGING_CONFIG)
        return 0

    from gui import run

    run()
    return 0


if __name__ == "__main__":
    import multiprocessing

    multiprocessing.freeze_support()
    sys.exit(main())
