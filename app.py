"""HTTP API (FastAPI) với job queue giới hạn concurrency.

Chạy: uvicorn app:app --host 127.0.0.1 --port 8000

- POST /jobs                {"url": "...", "language": "th"} -> job ID
- POST /jobs/batch          {"urls": [...], "language": "th"} -> danh sách job ID
- GET  /jobs/{id}           trạng thái
- GET  /jobs/{id}/result    transcript (?format=json|txt|srt&clean=true để lọc [âm nhạc], ♪, >>
                            &sentences=true để tách từng câu; không dùng chung với timestamps)
- GET  /health
Client không thể truyền đường dẫn file; URL chỉ chấp nhận host YouTube (chống SSRF).
"""
from __future__ import annotations

import logging
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field

from config import Settings
from version import __version__
from services import output
from services.cache import JobStore
from services.cleaner import clean_transcript
from services.sentences import split_sentences
from services.errors import ErrorCode, TranscriptError
from services.url import get_video_id

log = logging.getLogger("transcript-bot.api")

LANG_PATTERN = r"^[A-Za-z]{2,3}([-_][A-Za-z0-9]{2,8})*$"


class JobRequest(BaseModel):
    url: str = Field(..., max_length=2048)
    language: str | None = Field(default=None, pattern=LANG_PATTERN)
    allow_audio_download: bool = False


class BatchRequest(BaseModel):
    urls: list[str] = Field(..., min_length=1, max_length=100)
    language: str | None = Field(default=None, pattern=LANG_PATTERN)
    allow_audio_download: bool = False


class JobManager:
    def __init__(self, service, store: JobStore, max_workers: int, allow_audio: bool):
        self.service = service
        self.store = store
        self.allow_audio = allow_audio
        self.executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="job")

    def submit(self, url: str, language: str | None, allow_audio_download: bool) -> dict:
        video_id = get_video_id(url)  # ném INVALID_URL trước khi tạo job
        if allow_audio_download and not self.allow_audio:
            raise TranscriptError(
                ErrorCode.ACCESS_RESTRICTED,
                "Audio download is disabled on this server (TRANSCRIPT_BOT_API_ALLOW_AUDIO_DOWNLOAD)",
            )
        existing = self.store.find_active(video_id, language, allow_audio_download)
        if existing:
            return existing
        job_id = uuid.uuid4().hex
        self.store.create(job_id, video_id, language, allow_audio_download)
        self.executor.submit(self._run, job_id, video_id, language, allow_audio_download)
        return self.store.get(job_id)

    def _run(self, job_id, video_id, language, allow_audio_download):
        self.store.update(job_id, "running")
        try:
            data = self.service.get_transcript(
                video_id, language, allow_audio_download=allow_audio_download, save=True
            )
            data.pop("files", None)
            self.store.update(job_id, "succeeded", result=data)
        except TranscriptError as exc:
            self.store.update(job_id, "failed", error=exc.to_dict())
        except Exception as exc:  # noqa: BLE001
            log.exception("job %s crashed", job_id)
            self.store.update(job_id, "failed", error={"code": "internal", "message": str(exc)})

    def shutdown(self):
        self.executor.shutdown(wait=False, cancel_futures=True)


def _public(job: dict) -> dict:
    result = job.get("result") or {}
    info = {
        "id": job["id"],
        "video_id": job["video_id"],
        "language": job["language"],
        "status": job["status"],
        "created_at": job["created_at"],
        "updated_at": job["updated_at"],
    }
    if job.get("error"):
        info["error"] = job["error"]
    if result:
        info["summary"] = {
            "source": result.get("source"),
            "language": result.get("language"),
            "is_generated": result.get("is_generated"),
            "segment_count": result.get("segment_count"),
            "validation": (result.get("validation") or {}).get("status"),
            "from_cache": result.get("from_cache"),
        }
    return info


def create_app(service=None, settings: Settings | None = None) -> FastAPI:
    settings = settings or (service.settings if service is not None else Settings.from_env())
    state = {}

    @asynccontextmanager
    async def lifespan(_app):
        svc = service
        if svc is None:
            from services.transcript_service import TranscriptService

            svc = TranscriptService(settings)
        store = JobStore(settings.cache_path)
        n = store.fail_interrupted()
        if n:
            log.warning("Marked %d interrupted job(s) as failed", n)
        state["jobs"] = JobManager(svc, store, settings.max_workers, settings.api_allow_audio_download)
        yield
        state["jobs"].shutdown()
        store.close()

    app = FastAPI(title="YouTube Transcript Bot", version=__version__, lifespan=lifespan)

    def jobs() -> JobManager:
        return state["jobs"]

    def _error(exc: TranscriptError) -> HTTPException:
        status = 400 if exc.code == ErrorCode.INVALID_URL else 403
        return HTTPException(status_code=status, detail=exc.to_dict())

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.post("/jobs", status_code=202)
    def create_job(req: JobRequest):
        try:
            return _public(jobs().submit(req.url, req.language, req.allow_audio_download))
        except TranscriptError as exc:
            raise _error(exc) from exc

    @app.post("/jobs/batch", status_code=202)
    def create_batch(req: BatchRequest):
        items = []
        for url in req.urls:
            try:
                items.append(_public(jobs().submit(url, req.language, req.allow_audio_download)))
            except TranscriptError as exc:
                items.append({"input": url, "status": "rejected", "error": exc.to_dict()})
        return {"jobs": items}

    def _get(job_id: str) -> dict:
        job = jobs().store.get(job_id)
        if not job:
            raise HTTPException(status_code=404, detail={"code": "not_found", "message": "Job not found"})
        return job

    @app.get("/jobs/{job_id}")
    def get_job(job_id: str):
        return _public(_get(job_id))

    @app.get("/jobs/{job_id}/result")
    def get_result(job_id: str, format: str = Query("json", pattern="^(json|txt|srt)$"),
                   timestamps: bool = False, clean: bool = False, sentences: bool = False):
        if sentences and timestamps:
            return JSONResponse(status_code=422, content={
                "code": "invalid_params", "message": "sentences=true cannot be combined with timestamps=true"})
        job = _get(job_id)
        if job["status"] == "failed":
            return JSONResponse(status_code=422, content={"status": "failed", "error": job.get("error")})
        if job["status"] != "succeeded":
            return JSONResponse(status_code=409, content={"status": job["status"], "message": "Job not finished"})
        data = job["result"]
        if clean:
            data = clean_transcript(data)
        if sentences:
            data = {**data, "sentences": split_sentences(data["segments"])}
        if format == "txt":
            return PlainTextResponse(output.to_txt(data, timestamps=timestamps, sentences=sentences))
        if format == "srt":
            return PlainTextResponse(output.to_srt(data), media_type="application/x-subrip")
        return data

    return app


app = create_app()
