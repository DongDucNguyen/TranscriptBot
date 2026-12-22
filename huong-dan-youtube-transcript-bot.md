# Hướng dẫn triển khai YouTube Transcript Bot

## 1. Mục tiêu

Xây dựng bot Python nhận URL YouTube, lấy toàn bộ phụ đề hiện có, giữ timestamp và xuất TXT/JSON. Nếu không lấy được phụ đề, thử phương án dự phòng; nếu video không có phụ đề, sử dụng Speech-to-Text trên audio được phép sử dụng.

- Không cần LLM hay API key ở giai đoạn MVP.
- Hỗ trợ nhiều ngôn ngữ, ưu tiên ngôn ngữ gốc; có thể chỉ định tiếng Thái (`th`).
- Không tải video nếu đã có phụ đề.
- Không cam kết transcript chính xác hoặc đầy đủ 100% lời nói.

## 2. Kiến trúc

```mermaid
flowchart TD
 A[YouTube URL] --> B[Validate URL and extract ID]
 B --> C[Check cache]
 C --> D[youtube-transcript-api]
 D --> E{Success?}
 E -->|Yes| H[Validate and normalize]
 E -->|No| F[yt-dlp subtitles]
 F --> G{Success?}
 G -->|Yes| H
 G -->|No| I[Authorized audio + Faster-Whisper]
 I --> H
 H --> J[TXT / JSON / SRT]
```

Playwright là phương án tùy chọn để đọc transcript hiển thị trên trình duyệt khi được phép, không phải cách vượt cơ chế hạn chế truy cập. Khi không có quyền truy cập, trả lỗi rõ ràng.

## 3. Công nghệ

| Thành phần | Công nghệ |
|---|---|
| Runtime | Python 3.11 |
| Extractor chính | youtube-transcript-api |
| Extractor dự phòng | yt-dlp |
| Speech-to-Text | Faster-Whisper |
| Browser automation (tùy chọn) | Playwright |
| API (giai đoạn sau) | FastAPI, Uvicorn |
| Cache | JSON local, sau đó SQLite |
| Audio/video | FFmpeg |

## 4. Khởi tạo project trên Windows

Mở PowerShell trong VS Code:

```powershell
mkdir youtube-transcript-bot
cd youtube-transcript-bot
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -U pip
python -m pip install "youtube-transcript-api>=1.2,<2" yt-dlp
```

Nếu PowerShell không cho kích hoạt môi trường, dùng trực tiếp `.venv\Scripts\python.exe` thay cho `python`.

Tạo `requirements.txt`:

```text
youtube-transcript-api>=1.2,<2
yt-dlp
```

Cấu trúc MVP:

```text
youtube-transcript-bot/
├── main.py
├── requirements.txt
├── outputs/
└── tests/
```

## 5. Triển khai MVP

Tạo file `main.py` với nội dung sau. Chương trình hỗ trợ URL watch, Shorts, live, embed và youtu.be; mặc định chọn phụ đề thủ công không phải bản dịch nếu có, nhưng không tự khẳng định đó là ngôn ngữ gốc. Dùng `--lang` để chỉ định ngôn ngữ chính xác.

```python
import argparse
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlparse, parse_qs
from youtube_transcript_api import YouTubeTranscriptApi


def get_video_id(value):
    if re.fullmatch(r"[A-Za-z0-9_-]{11}", value):
        return value
    url = urlparse(value)
    host = url.hostname or ""
    parts = url.path.strip("/").split("/")
    video_id = ""
    if url.scheme not in ("http", "https"):
        raise ValueError("Invalid URL scheme")
    if host == "youtu.be":
        video_id = parts[0]
    elif host in ("youtube.com", "www.youtube.com", "m.youtube.com"):
        if url.path == "/watch":
            video_id = parse_qs(url.query).get("v", [""])[0]
        elif len(parts) >= 2 and parts[0] in ("shorts", "live", "embed"):
            video_id = parts[1]
    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
        raise ValueError("Invalid YouTube video ID")
    return video_id


def extract(video_id, lang=None):
    api = YouTubeTranscriptApi()
    tracks = list(api.list(video_id))
    if lang:
        tracks = [t for t in tracks if t.language_code == lang]
    if not tracks:
        raise ValueError("No matching transcript track")
    track = next((t for t in tracks if not t.is_generated), tracks[0])
    result = track.fetch()
    segments = result.to_raw_data()
    if not segments or not any(s["text"].strip() for s in segments):
        raise ValueError("Empty transcript")
    return {
        "video_id": video_id,
        "source": "youtube-transcript-api",
        "language": result.language_code,
        "is_generated": result.is_generated,
        "segment_count": len(segments),
        "last_caption_end": max(s["start"] + s["duration"] for s in segments),
        "text": "\n".join(s["text"] for s in segments),
        "segments": segments,
    }


def save(data):
    folder = Path("outputs") / data["video_id"]
    folder.mkdir(parents=True, exist_ok=True)
    stem = folder / data["language"]
    stem.with_suffix(".json").write_text(
        json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    stem.with_suffix(".txt").write_text(data["text"], encoding="utf-8")
    return folder


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("url")
    parser.add_argument("--lang", default=None)
    args = parser.parse_args()
    try:
        data = extract(get_video_id(args.url), args.lang)
        folder = save(data)
        print(f"Saved {data['segment_count']} segments to {folder}")
    except Exception as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

Chạy thử (thay URL bằng video thực tế):

```powershell
python main.py "https://www.youtube.com/watch?v=VIDEO_ID"
python main.py "https://www.youtube.com/watch?v=VIDEO_ID" --lang th
```

Kết quả: `outputs/<video_id>/th.json` và `th.txt` nếu track tiếng Thái được chọn. TXT giữ nguyên nội dung từng đoạn; JSON giữ timestamp tính bằng giây. Không xóa đoạn trùng tự động vì có thể là lời nói lặp thật.

## 6. Fallback bằng yt-dlp

Kiểm tra track:

```powershell
yt-dlp --list-subs "YOUTUBE_URL"
```

Tải riêng phụ đề tiếng Thái:

```powershell
yt-dlp --skip-download --write-subs --write-auto-subs --sub-langs "th" --sub-format vtt -o "outputs/%(id)s/%(id)s.%(ext)s" "YOUTUBE_URL"
```

Để tích hợp tự động, gọi bằng `subprocess.run` với danh sách đối số, `check=True`, timeout phù hợp và không dùng `shell=True`. Dùng thư viện `webvtt-py` để parse VTT, chuyển timestamp sang giây và chuẩn hóa về schema JSON của MVP. Giữ bản VTT gốc để kiểm tra. Phụ đề tự động VTT có thể chứa các cue chồng lấn; cần xử lý cẩn thận trước khi ghép văn bản.

Không retry vô hạn khi gặp 403/429 hoặc yêu cầu đăng nhập. Tôn trọng giới hạn và quyền truy cập.

## 7. Fallback bằng Faster-Whisper

Chỉ sử dụng audio mà bạn có quyền tải và xử lý. Cài đặt:

```powershell
python -m pip install faster-whisper
```

Tạo `whisper_extractor.py`:

```python
from faster_whisper import WhisperModel


def transcribe_audio(path, language=None, gpu=False):
    model = WhisperModel(
        "large-v3" if gpu else "small",
        device="cuda" if gpu else "cpu",
        compute_type="float16" if gpu else "int8",
    )
    segments, info = model.transcribe(path, language=language, beam_size=5)
    rows = [
        {"text": s.text, "start": s.start, "duration": s.end - s.start}
        for s in segments
    ]
    return {
        "source": "faster-whisper",
        "language": info.language,
        "is_generated": True,
        "segments": rows,
        "text": "\n".join(s["text"] for s in rows),
    }
```

Ví dụ: `transcribe_audio("audio.mp3", language="th", gpu=True)`. GPU cần NVIDIA và các thư viện CUDA/cuDNN tương thích với phiên bản CTranslate2. Model được tải ở lần chạy đầu tiên. Nên benchmark `large-v3` và `large-v3-turbo` trên video tiếng Thái thực tế. Khi tích hợp, bổ sung video ID và metadata trước khi gọi hàm `save`.

## 8. Mở rộng thành bot hoàn chỉnh

```text
youtube-transcript-bot/
├── main.py
├── app.py
├── config.py
├── requirements.txt
├── extractors/
│   ├── transcript_api.py
│   ├── ytdlp_extractor.py
│   └── whisper_extractor.py
├── services/
│   ├── transcript_service.py
│   ├── validator.py
│   └── cache.py
├── outputs/
└── tests/
```

Orchestrator thực hiện: kiểm tra URL → cache theo video ID và ngôn ngữ → extractor chính → fallback hợp lệ → kiểm tra dữ liệu → lưu kết quả. Phân biệt lỗi không có phụ đề, video không khả dụng, bị giới hạn truy cập, timeout và lỗi nội bộ. Chỉ retry lỗi tạm thời với backoff giới hạn. Không dùng fallback để vượt quyền truy cập.

API đề xuất: `POST /jobs` nhận URL và language, trả job ID; `GET /jobs/{id}` trả trạng thái; `GET /jobs/{id}/result` trả transcript. Dùng worker queue cho Whisper và giới hạn concurrency. Không cho client truyền đường dẫn file tùy ý; kiểm tra host URL để tránh SSRF. Khi chạy batch, lưu trạng thái từng video và tránh xử lý lại cache hợp lệ.

## 9. Kiểm tra độ đầy đủ

- Không có segment rỗng toàn bộ; timestamp hữu hạn, không âm, duration không âm.
- Kiểm tra thứ tự timestamp và ghi nhận khoảng trống lớn.
- So sánh timestamp cuối với thời lượng video nếu có metadata hợp lệ; khoảng im lặng hoặc nhạc cuối video không nhất thiết là thiếu phụ đề.
- Đối chiếu thủ công các đoạn đầu, giữa và cuối với audio.
- Không tự điền lời bị thiếu bằng LLM; đánh dấu phần không chắc chắn.
- Lưu nguồn, ngôn ngữ, loại phụ đề, số segment và trạng thái kiểm tra.

## 10. Checklist triển khai

- [ ] Chạy MVP với video có phụ đề thủ công.
- [ ] Thử video có phụ đề tự động tiếng Thái.
- [ ] Thử video dài, Shorts và URL không hợp lệ.
- [ ] Thử video không có phụ đề hoặc không truy cập được.
- [ ] Kiểm tra TXT/JSON tiếng Thái không lỗi Unicode.
- [ ] Tích hợp yt-dlp và parser VTT.
- [ ] Tích hợp Whisper với audio được cấp quyền.
- [ ] Thêm cache, logging, timeout, retry có giới hạn.
- [ ] Thêm batch processing và API nếu cần.
- [ ] Đánh giá tỷ lệ thành công, thời gian xử lý và độ chính xác.

## 11. Tài liệu tham khảo

- https://github.com/jdepoix/youtube-transcript-api
- https://github.com/yt-dlp/yt-dlp
- https://github.com/SYSTRAN/faster-whisper
- https://developers.google.com/youtube/v3/docs/captions/download
- https://www.youtube.com/t/terms

## 12. Giới hạn và quyết định triển khai

Hướng dẫn chọn Python CLI trên Windows làm MVP; FastAPI, Playwright, batch và fallback tự động là các bước mở rộng, chưa phải tính năng hoàn chỉnh của đoạn code MVP. Các đoạn code chưa được kiểm thử end-to-end với YouTube trong môi trường của bạn. Hai extractor phụ đề không chính thức có thể thay đổi hoặc bị giới hạn truy cập. YouTube Data API chính thức không cung cấp quyền tải phụ đề tùy ý của mọi video công khai. Chỉ thu thập và tái sử dụng nội dung khi có quyền phù hợp, tuân thủ điều khoản nền tảng và bản quyền.
