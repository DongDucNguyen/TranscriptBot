"""Giao diện đồ họa (Tkinter) cho YouTube Transcript Bot.

Tab "Lấy transcript": dán URL (mỗi dòng một URL), chọn ngôn ngữ/nguồn/định dạng, bấm chạy.
Tab "API server": bật/tắt HTTP API (FastAPI + Uvicorn) ngay trong ứng dụng.
"""
from __future__ import annotations

import logging
import os
import queue
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from config import Settings
from version import __version__

APP_TITLE = f"YouTube Transcript Bot {__version__}"
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")


class _QueueWriter:
    """Thay cho stdout/stderr (bản .exe không có console): đẩy chữ vào khung log."""

    def __init__(self, q: queue.Queue):
        self.q = q

    def write(self, text):
        text = text.replace("\r", "").rstrip()
        if text:
            self.q.put(("log", text))
        return len(text)

    def flush(self):
        pass

    def isatty(self):
        return False


class _QueueHandler(logging.Handler):
    def __init__(self, q: queue.Queue):
        super().__init__()
        self.q = q
        self.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s", "%H:%M:%S"))

    def emit(self, record):
        try:
            self.q.put(("log", self.format(record)))
        except Exception:  # noqa: BLE001
            pass


def open_path(path: Path):
    path.mkdir(parents=True, exist_ok=True)
    if sys.platform == "win32":
        os.startfile(str(path))  # noqa: S606
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


class TranscriptApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.q: queue.Queue = queue.Queue()
        self.settings = Settings.from_env()
        try:
            # Tạo sẵn thư mục kết quả để người dùng thấy ngay, kể cả trước lần lấy transcript đầu tiên
            Path(self.settings.output_dir).mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        self.busy = False
        self.server = None
        self.server_thread = None

        self._setup_logging()
        root.title(APP_TITLE)
        root.geometry("980x700")
        root.minsize(760, 560)
        try:
            ttk.Style().theme_use("vista" if sys.platform == "win32" else "clam")
        except tk.TclError:
            pass

        nb = ttk.Notebook(root)
        nb.pack(fill="both", expand=True, padx=8, pady=8)
        self._build_transcript_tab(nb)
        self._build_server_tab(nb)

        status = ttk.Frame(root)
        status.pack(fill="x", padx=8, pady=(0, 6))
        self.status_var = tk.StringVar(value="Sẵn sàng")
        ttk.Label(status, textvariable=self.status_var).pack(side="left")
        self.progress = ttk.Progressbar(status, mode="determinate", length=180, value=0)
        self.progress.pack(side="right")

        root.protocol("WM_DELETE_WINDOW", self.on_close)
        root.after(100, self._poll_queue)

    # ------------------------------------------------------------------ setup
    def _setup_logging(self):
        handler = _QueueHandler(self.q)
        root_logger = logging.getLogger()
        root_logger.handlers[:] = [handler]
        root_logger.setLevel(logging.WARNING)
        for name in ("extractors", "services", "transcript-bot", "uvicorn", "uvicorn.error", "uvicorn.access"):
            logging.getLogger(name).setLevel(logging.INFO)
        if sys.stdout is None or getattr(sys, "frozen", False):
            sys.stdout = _QueueWriter(self.q)
        if sys.stderr is None or getattr(sys, "frozen", False):
            sys.stderr = _QueueWriter(self.q)

    def _build_transcript_tab(self, nb):
        tab = ttk.Frame(nb, padding=8)
        nb.add(tab, text="  Lấy transcript  ")
        tab.columnconfigure(1, weight=1)

        ttk.Label(tab, text="URL YouTube\n(mỗi dòng 1 URL)").grid(row=0, column=0, sticky="nw", pady=2, padx=(0, 8))
        self.urls = tk.Text(tab, height=4, wrap="none", font=("Consolas", 10), undo=True)
        self.urls.grid(row=0, column=1, columnspan=3, sticky="ew", pady=2)
        self.urls.bind("<Control-Return>", lambda e: (self.start_extract(), "break")[1])

        opts = ttk.Frame(tab)
        opts.grid(row=1, column=1, columnspan=3, sticky="w", pady=4)
        ttk.Label(opts, text="Ngôn ngữ:").pack(side="left")
        self.lang_var = tk.StringVar()
        ttk.Entry(opts, textvariable=self.lang_var, width=8).pack(side="left", padx=(4, 2))
        ttk.Label(opts, text="(vd. th, en, vi — để trống = ngôn ngữ gốc)", foreground="#666").pack(side="left")
        ttk.Label(opts, text="   Nguồn:").pack(side="left")
        self.source_var = tk.StringVar(value="auto")
        ttk.Combobox(opts, textvariable=self.source_var, values=["auto", "api", "ytdlp", "whisper"],
                     width=8, state="readonly").pack(side="left", padx=4)

        fmt = ttk.Frame(tab)
        fmt.grid(row=2, column=1, columnspan=3, sticky="w", pady=2)
        ttk.Label(fmt, text="Xuất:").pack(side="left")
        self.fmt_vars = {f: tk.BooleanVar(value=True) for f in ("json", "txt", "srt")}
        for f, var in self.fmt_vars.items():
            ttk.Checkbutton(fmt, text=f.upper(), variable=var).pack(side="left", padx=4)
        self.ts_var = tk.BooleanVar(value=False)
        self.ts_check = ttk.Checkbutton(fmt, text="Timestamp trong TXT", variable=self.ts_var)
        self.ts_check.pack(side="left", padx=(12, 4))
        self.sent_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(fmt, text="Tách thành câu hoàn chỉnh (TXT)", variable=self.sent_var,
                        command=self._on_sentences_toggle).pack(side="left", padx=4)
        self.nocache_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(fmt, text="Bỏ qua cache", variable=self.nocache_var).pack(side="left", padx=4)
        self.clean_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(fmt, text="Lọc [âm nhạc], ♪, >>…", variable=self.clean_var).pack(side="left", padx=(12, 4))

        wh = ttk.LabelFrame(tab, text="Speech-to-Text (Whisper) — chỉ dùng audio bạn có quyền sử dụng", padding=6)
        wh.grid(row=3, column=0, columnspan=4, sticky="ew", pady=6)
        wh.columnconfigure(3, weight=1)
        self.allow_audio_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(wh, text="Cho phép tải audio khi video không có phụ đề",
                        variable=self.allow_audio_var).grid(row=0, column=0, sticky="w")
        self.gpu_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(wh, text="Dùng GPU (NVIDIA)", variable=self.gpu_var).grid(row=0, column=1, padx=12)
        ttk.Label(wh, text="File audio:").grid(row=0, column=2, padx=(12, 4))
        self.audio_var = tk.StringVar()
        ttk.Entry(wh, textvariable=self.audio_var).grid(row=0, column=3, sticky="ew")
        ttk.Button(wh, text="Chọn…", command=self._pick_audio).grid(row=0, column=4, padx=4)

        ttk.Label(tab, text="Thư mục kết quả").grid(row=4, column=0, sticky="w", padx=(0, 8))
        self.out_var = tk.StringVar(value=str(self.settings.output_dir))
        ttk.Entry(tab, textvariable=self.out_var).grid(row=4, column=1, columnspan=2, sticky="ew", pady=2)
        ttk.Button(tab, text="Chọn…", command=self._pick_output).grid(row=4, column=3, sticky="w", padx=4)

        btns = ttk.Frame(tab)
        btns.grid(row=5, column=0, columnspan=4, sticky="w", pady=6)
        self.run_btn = ttk.Button(btns, text="▶  Lấy transcript", command=self.start_extract)
        self.run_btn.pack(side="left")
        self.list_btn = ttk.Button(btns, text="Liệt kê ngôn ngữ phụ đề", command=self.start_list)
        self.list_btn.pack(side="left", padx=6)
        ttk.Button(btns, text="Mở thư mục kết quả", command=lambda: open_path(Path(self.out_var.get()))
                   ).pack(side="left", padx=6)
        ttk.Button(btns, text="Xóa log", command=lambda: self._clear(self.log)).pack(side="left", padx=6)

        panes = ttk.PanedWindow(tab, orient="horizontal")
        panes.grid(row=6, column=0, columnspan=4, sticky="nsew")
        tab.rowconfigure(6, weight=1)
        left = ttk.LabelFrame(panes, text="Nhật ký", padding=4)
        right = ttk.LabelFrame(panes, text="Xem trước transcript", padding=4)
        panes.add(left, weight=1)
        panes.add(right, weight=1)
        self.log = ScrolledText(left, height=12, wrap="word", font=("Consolas", 9), state="disabled")
        self.log.pack(fill="both", expand=True)
        self.log.tag_configure("ok", foreground="#0a7d22")
        self.log.tag_configure("err", foreground="#b00020")
        self.log.tag_configure("warn", foreground="#a66300")
        self.preview = ScrolledText(right, height=12, wrap="word", font=("Segoe UI", 10), state="disabled")
        self.preview.pack(fill="both", expand=True)

    def _build_server_tab(self, nb):
        tab = ttk.Frame(nb, padding=12)
        nb.add(tab, text="  API server  ")
        ttk.Label(tab, text="Chạy HTTP API trên máy này (chỉ lắng nghe 127.0.0.1).").grid(
            row=0, column=0, columnspan=4, sticky="w", pady=(0, 8))
        ttk.Label(tab, text="Cổng (port):").grid(row=1, column=0, sticky="w")
        self.port_var = tk.StringVar(value="8000")
        ttk.Entry(tab, textvariable=self.port_var, width=8).grid(row=1, column=1, sticky="w", padx=4)
        self.api_audio_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(tab, text="Cho phép client yêu cầu tải audio (Whisper)",
                        variable=self.api_audio_var).grid(row=2, column=0, columnspan=3, sticky="w", pady=4)
        btns = ttk.Frame(tab)
        btns.grid(row=3, column=0, columnspan=4, sticky="w", pady=8)
        self.start_srv_btn = ttk.Button(btns, text="▶  Bật server", command=self.start_server)
        self.start_srv_btn.pack(side="left")
        self.stop_srv_btn = ttk.Button(btns, text="■  Tắt server", command=self.stop_server, state="disabled")
        self.stop_srv_btn.pack(side="left", padx=6)
        self.docs_btn = ttk.Button(btns, text="Mở tài liệu API (/docs)", state="disabled",
                                   command=lambda: webbrowser.open(f"http://127.0.0.1:{self.port_var.get()}/docs"))
        self.docs_btn.pack(side="left", padx=6)
        self.srv_status = tk.StringVar(value="Server đang tắt")
        ttk.Label(tab, textvariable=self.srv_status, font=("Segoe UI", 10, "bold")).grid(
            row=4, column=0, columnspan=4, sticky="w", pady=4)
        help_text = (
            "Endpoint:\n"
            "  POST /jobs           {\"url\": \"https://youtu.be/…\", \"language\": \"th\"}\n"
            "  POST /jobs/batch     {\"urls\": [\"…\", \"…\"], \"language\": \"th\"}\n"
            "  GET  /jobs/{id}      trạng thái job\n"
            "  GET  /jobs/{id}/result?format=json|txt|srt&clean=true&sentences=true\n"
            "  GET  /health\n\n"
            "Nhật ký server hiển thị ở tab \"Lấy transcript\"."
        )
        ttk.Label(tab, text=help_text, font=("Consolas", 9), justify="left").grid(
            row=5, column=0, columnspan=4, sticky="w", pady=8)

    # ---------------------------------------------------------------- helpers
    def _on_sentences_toggle(self):
        # Câu được ghép lại từ nhiều segment nên không có timestamp chính xác -> khóa ô timestamp
        if self.sent_var.get():
            self.ts_var.set(False)
            self.ts_check.configure(state="disabled")
        else:
            self.ts_check.configure(state="normal")

    def _pick_audio(self):
        path = filedialog.askopenfilename(
            title="Chọn file audio",
            filetypes=[("Audio/Video", "*.mp3 *.m4a *.wav *.webm *.ogg *.opus *.flac *.mp4 *.mkv"), ("Tất cả", "*.*")],
        )
        if path:
            self.audio_var.set(path)

    def _pick_output(self):
        path = filedialog.askdirectory(title="Chọn thư mục kết quả", initialdir=self.out_var.get())
        if path:
            self.out_var.set(path)

    @staticmethod
    def _clear(widget):
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.configure(state="disabled")

    def _append(self, text, tag=None):
        self.log.configure(state="normal")
        self.log.insert("end", text + "\n", tag or ())
        self.log.see("end")
        self.log.configure(state="disabled")

    def _set_preview(self, text):
        self.preview.configure(state="normal")
        self.preview.delete("1.0", "end")
        self.preview.insert("1.0", text)
        self.preview.configure(state="disabled")

    def _poll_queue(self):
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "log":
                    tag = "err" if (" ERROR " in payload or payload.startswith("✗")) else (
                        "warn" if (" WARNING " in payload or payload.lstrip().startswith("!")) else (
                            "ok" if payload.startswith("✓") else None))
                    self._append(payload, tag)
                elif kind == "preview":
                    self._set_preview(payload)
                elif kind == "done":
                    self._set_busy(False, payload)
                elif kind == "server":
                    self._server_state(payload)
        except queue.Empty:
            pass
        self.root.after(100, self._poll_queue)

    def _set_busy(self, busy: bool, message: str = ""):
        self.busy = busy
        state = "disabled" if busy else "normal"
        self.run_btn.configure(state=state)
        self.list_btn.configure(state=state)
        if busy:
            self.progress.configure(mode="indeterminate")
            self.progress.start(12)
        else:
            self.progress.stop()
            self.progress.configure(mode="determinate", value=0)
        self.status_var.set(message or ("Đang xử lý…" if busy else "Sẵn sàng"))

    def _urls(self) -> list[str]:
        lines = self.urls.get("1.0", "end").splitlines()
        return [ln.strip() for ln in lines if ln.strip() and not ln.strip().startswith("#")]

    def _make_settings(self) -> Settings:
        out = Path(self.out_var.get().strip() or self.settings.output_dir)
        return self.settings.with_overrides(
            output_dir=out, cache_path=out / "cache.sqlite3", whisper_gpu=self.gpu_var.get()
        )

    def log_line(self, text):
        self.q.put(("log", text))

    # ------------------------------------------------------------ extraction
    def start_extract(self):
        if self.busy:
            return
        urls = self._urls()
        if not urls:
            messagebox.showwarning(APP_TITLE, "Hãy dán ít nhất một URL YouTube.")
            return
        formats = tuple(f for f, v in self.fmt_vars.items() if v.get())
        if not formats:
            messagebox.showwarning(APP_TITLE, "Chọn ít nhất một định dạng xuất.")
            return
        audio = self.audio_var.get().strip() or None
        if audio and not Path(audio).is_file():
            messagebox.showerror(APP_TITLE, f"Không tìm thấy file audio:\n{audio}")
            return
        if audio and len(urls) > 1:
            messagebox.showerror(APP_TITLE, "File audio chỉ dùng với một URL.")
            return
        opts = dict(
            lang=self.lang_var.get().strip() or None,
            source=self.source_var.get(),
            formats=formats,
            timestamps=self.ts_var.get() and not self.sent_var.get(),
            sentences=self.sent_var.get(),
            use_cache=not self.nocache_var.get(),
            clean=self.clean_var.get(),
            allow_audio=self.allow_audio_var.get(),
            audio=audio,
            gpu=True if self.gpu_var.get() else None,
        )
        self._set_busy(True, f"Đang xử lý {len(urls)} URL…")
        threading.Thread(target=self._extract_worker, args=(urls, self._make_settings(), opts), daemon=True).start()

    def _extract_worker(self, urls, settings, o):
        from services.cleaner import cleaning_summary
        from services.errors import TranscriptError
        from services.output import format_timestamp
        from services.transcript_service import TranscriptService
        from services.url import get_video_id

        ok = fail = 0
        service = None
        try:
            service = TranscriptService(settings)
            seen = set()
            for url in urls:
                try:
                    vid = get_video_id(url)
                    if vid in seen:
                        continue
                    seen.add(vid)
                    self.log_line(f"… {vid}: đang lấy transcript")
                    data = service.get_transcript(
                        vid, o["lang"], use_cache=o["use_cache"], source=o["source"],
                        allow_audio_download=o["allow_audio"], audio_file=o["audio"], gpu=o["gpu"],
                        formats=o["formats"], timestamps=o["timestamps"], clean=o["clean"],
                        sentences=o["sentences"],
                    )
                    ok += 1
                    kind = "tự động" if data["is_generated"] else "thủ công"
                    cache = " (từ cache)" if data.get("from_cache") else ""
                    self.log_line(
                        f"✓ {vid}: {data['segment_count']} đoạn, ngôn ngữ={data['language']} ({kind}), "
                        f"nguồn={data['source']}{cache}"
                    )
                    for w in data["validation"]["warnings"]:
                        self.log_line(f"   ! {w}")
                    if data.get("cleaning"):
                        self.log_line(f"   {cleaning_summary(data['cleaning'])}")
                    for fmt, path in (data.get("files") or {}).items():
                        self.log_line(f"   {fmt}: {path}")
                    if data.get("sentences") is not None:
                        sents = data["sentences"]
                        self.log_line(f"   tách câu: {len(sents)} câu")
                        body = "\n".join(sents[:400])
                        if len(sents) > 400:
                            body += f"\n… (còn {len(sents) - 400} câu, xem file kết quả)"
                    else:
                        segs = data["segments"]
                        body = "\n".join(f"[{format_timestamp(s['start'])[:-4]}] {s['text']}" for s in segs[:400])
                        if len(segs) > 400:
                            body += f"\n… (còn {len(segs) - 400} đoạn, xem file kết quả)"
                    title = data.get("title") or vid
                    self.q.put(("preview", f"{title}\n{data['url']}\n\n{body}"))
                except TranscriptError as exc:
                    fail += 1
                    self.log_line(f"✗ {url}: {exc.code.value}: {exc.message}")
                    for a in exc.attempts:
                        self.log_line(f"   - {a['source']}: {a['code']}: {a['message']}")
                    if exc.code.value == "no_transcript" and not (o["allow_audio"] or o["audio"]):
                        self.log_line("   ! Gợi ý: nếu bạn có quyền với audio, bật 'Cho phép tải audio' "
                                      "hoặc chọn file audio để chạy Whisper.")
        except Exception as exc:  # noqa: BLE001
            fail += 1
            logging.getLogger("transcript-bot").exception("Lỗi không mong muốn: %s", exc)
        finally:
            if service is not None:
                service.cache.close()
            self.q.put(("done", f"Xong: {ok} thành công, {fail} lỗi"))

    def start_list(self):
        if self.busy:
            return
        urls = self._urls()
        if not urls:
            messagebox.showwarning(APP_TITLE, "Hãy dán ít nhất một URL YouTube.")
            return
        self._set_busy(True, "Đang liệt kê phụ đề…")
        threading.Thread(target=self._list_worker, args=(urls,), daemon=True).start()

    def _list_worker(self, urls):
        from extractors.transcript_api import list_tracks
        from services.errors import TranscriptError
        from services.url import get_video_id

        try:
            for url in urls:
                try:
                    vid = get_video_id(url)
                    tracks = list_tracks(vid, self.settings.request_timeout)
                    self.log_line(f"✓ {vid}: {len(tracks)} track phụ đề")
                    for t in tracks:
                        kind = "tự động" if t["is_generated"] else "thủ công"
                        self.log_line(f"   {t['language_code']:<8} {kind:<8} {t['language'] or ''}")
                except TranscriptError as exc:
                    self.log_line(f"✗ {url}: {exc.code.value}: {exc.message}")
        finally:
            self.q.put(("done", "Đã liệt kê xong"))

    # ---------------------------------------------------------------- server
    def start_server(self):
        if self.server is not None:
            return
        try:
            port = int(self.port_var.get())
            if not 1 <= port <= 65535:
                raise ValueError
        except ValueError:
            messagebox.showerror(APP_TITLE, "Port không hợp lệ (1–65535).")
            return
        import uvicorn

        from app import create_app

        settings = self._make_settings().with_overrides(api_allow_audio_download=self.api_audio_var.get())
        config = uvicorn.Config(create_app(settings=settings), host="127.0.0.1", port=port,
                                log_config=None, log_level="info")
        self.server = uvicorn.Server(config)
        self.start_srv_btn.configure(state="disabled")
        self.srv_status.set("Đang khởi động…")

        def run():
            server = self.server
            try:
                server.run()
            except BaseException as exc:  # noqa: BLE001 - uvicorn gọi sys.exit khi lỗi bind port
                self.log_line(f"✗ API server lỗi: {exc!r}")
            finally:
                self.q.put(("server", "stopped" if server.started else "failed"))

        def watch():
            for _ in range(100):
                if self.server is None or self.server.started:
                    break
                threading.Event().wait(0.1)
            if self.server is not None and self.server.started:
                self.q.put(("server", "started"))

        self.server_thread = threading.Thread(target=run, daemon=True)
        self.server_thread.start()
        threading.Thread(target=watch, daemon=True).start()

    def _server_state(self, state):
        port = self.port_var.get()
        if state == "started":
            self.srv_status.set(f"● Server đang chạy: http://127.0.0.1:{port}")
            self.stop_srv_btn.configure(state="normal")
            self.docs_btn.configure(state="normal")
            self.log_line(f"✓ API server đang chạy tại http://127.0.0.1:{port}  (tài liệu: /docs)")
        else:
            self.server = None
            self.srv_status.set("Server đang tắt" if state == "stopped"
                                else f"Không bật được server (port {port} có thể đang bị dùng)")
            self.start_srv_btn.configure(state="normal")
            self.stop_srv_btn.configure(state="disabled")
            self.docs_btn.configure(state="disabled")

    def stop_server(self):
        if self.server is not None:
            self.srv_status.set("Đang tắt…")
            self.server.should_exit = True

    def on_close(self):
        if self.busy and not messagebox.askokcancel(APP_TITLE, "Đang xử lý. Vẫn thoát?"):
            return
        if self.server is not None:
            self.server.should_exit = True
            if self.server_thread is not None:
                self.server_thread.join(timeout=3)
        self.root.destroy()


def run():
    root = tk.Tk()
    TranscriptApp(root)
    root.mainloop()


if __name__ == "__main__":
    run()
