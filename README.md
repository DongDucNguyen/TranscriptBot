# YouTube Transcript Bot

Bot Python nhận URL YouTube, lấy phụ đề hiện có (giữ timestamp) và xuất **TXT / JSON / SRT**.
Thiết kế theo [huong-dan-youtube-transcript-bot.md](huong-dan-youtube-transcript-bot.md).

```
URL -> kiểm tra URL/ID -> cache SQLite -> youtube-transcript-api
    -> (lỗi được phép fallback) yt-dlp + parse VTT
    -> (chỉ khi được cho phép) audio + Faster-Whisper
    -> chuẩn hóa + kiểm tra độ đầy đủ -> outputs/<video_id>/<lang>.{json,txt,srt}
```

- Không tải video nếu đã có phụ đề. Không dùng bản dịch máy làm "phụ đề hiện có".
- Không có `--lang`: ưu tiên ngôn ngữ **audio gốc** (nhận diện được cả video lồng tiếng tự động),
  phụ đề thủ công cùng ngôn ngữ đó > phụ đề tự động. Đây là suy đoán, dùng `--lang` để chỉ định chính xác.
- Lỗi được phân loại: `no_transcript`, `video_unavailable`, `access_restricted`, `rate_limited`,
  `timeout`, `network`, `extractor_failed`, `dependency_missing`, `validation_failed`, `internal`.
  Chỉ retry lỗi tạm thời (backoff có giới hạn). **Không fallback** khi bị giới hạn truy cập / 429 / bị chặn.

## Cài đặt (Windows PowerShell)

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
# Tùy chọn: Speech-to-Text
.venv\Scripts\python.exe -m pip install -r requirements-optional.txt
# Phát triển / kiểm thử
.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
```

Không cần FFmpeg: Whisper giải mã audio bằng PyAV.

## Giao diện đồ họa (double-click)

- **`TranscriptBot.lnk`** (trong thư mục dự án và trên Desktop): mở giao diện bằng Python của `.venv`.
  Tạo lại bằng `powershell -ExecutionPolicy Bypass -File make_shortcut.ps1`.
- **`dist\TranscriptBot.exe`**: file chạy độc lập (~113 MB, không cần cài Python), build bằng
  `powershell -ExecutionPolicy Bypass -File build_exe.ps1`. Thư mục `outputs\` được tạo cạnh file exe.
  Trên máy bật **Smart App Control**, Windows chặn mọi exe tự build chưa ký số — dùng shortcut ở trên,
  hoặc ký exe bằng chứng chỉ code-signing hợp lệ.

Giao diện có 2 tab: **Lấy transcript** (dán URL, chọn ngôn ngữ/nguồn/định dạng, Whisper, xem trước,
mở thư mục kết quả) và **API server** (bật/tắt API trên `127.0.0.1`, mở `/docs`).

File exe cũng chạy được từ dòng lệnh:
`TranscriptBot.exe --cli URL --lang th` hoặc `TranscriptBot.exe --api --port 8000`.

## CLI

```powershell
.venv\Scripts\python.exe main.py "https://www.youtube.com/watch?v=VIDEO_ID"
.venv\Scripts\python.exe main.py "https://youtu.be/VIDEO_ID" --lang th
.venv\Scripts\python.exe main.py VIDEO_ID --list-langs            # liệt kê track phụ đề
.venv\Scripts\python.exe main.py --batch urls.txt --lang th       # mỗi dòng 1 URL, '#' là chú thích
.venv\Scripts\python.exe main.py URL --formats json,txt --timestamps
.venv\Scripts\python.exe main.py URL --clean                      # lọc [âm nhạc], ♪, >>...
.venv\Scripts\python.exe main.py URL --clean --sentences          # TXT mỗi dòng một câu
.venv\Scripts\python.exe main.py URL --source ytdlp --no-cache    # ép dùng một extractor
.venv\Scripts\python.exe main.py URL --source whisper --audio-file audio.m4a --lang th
.venv\Scripts\python.exe main.py URL --allow-audio --gpu          # chỉ khi bạn có quyền với audio
```

| Tùy chọn | Ý nghĩa |
|---|---|
| `--lang` | Mã ngôn ngữ (`th` khớp cả `th-TH`) |
| `--formats` | `json,txt,srt` (mặc định cả 3) |
| `--timestamps` | Thêm `[hh:mm:ss.mmm]` vào TXT |
| `--source` | `auto` (mặc định, có fallback), `api`, `ytdlp`, `whisper` |
| `--no-cache` | Bỏ qua cache |
| `--clean` | Lọc chú thích không phải lời nói (xem bên dưới) |
| `--sentences` | TXT mỗi dòng một câu hoàn chỉnh; không dùng chung với `--timestamps` |
| `--allow-audio` | Cho phép tải audio cho Whisper khi không có phụ đề |
| `--audio-file` | Dùng file audio cục bộ cho Whisper |
| `--gpu` | Whisper trên GPU NVIDIA (`large-v3`, float16) |
| `--output-dir` | Thư mục kết quả (mặc định `./outputs`) |
| `--json` | In tóm tắt kết quả dạng JSON |

Mã thoát: `0` thành công, `1` có video lỗi, `2` sai tham số. Chạy batch ghi trạng thái vào
`outputs/batch_state.json`; video đã có cache hợp lệ không bị xử lý lại.

Kết quả: `outputs/<video_id>/<lang>.json|txt|srt` (+ `<lang>.source.vtt` khi lấy qua yt-dlp).
JSON gồm: nguồn, ngôn ngữ, loại phụ đề, lý do chọn track, số segment, `last_caption_end`,
các lần thử (`attempts`) và báo cáo `validation` (khoảng trống lớn, thứ tự, độ phủ so với thời lượng video).

### Lọc chú thích không phải lời nói (`--clean`, tùy chọn)

Phụ đề tự động/Whisper hay chèn `[âm nhạc]`, `[Music]`, `[vỗ tay]`, `[hắng giọng]`, ký hiệu `♪`,
dấu đổi người nói `>>`, hoặc cả dòng mô tả âm thanh như `(laughs)`. Bật `--clean` (GUI: ô
"Lọc [âm nhạc], ♪, >>…"; API: `?clean=true`) để xóa các phần này — kể cả khi nằm giữa câu
(`còn tôi [âm nhạc] là bị` → `còn tôi là bị`). Timestamp được giữ nguyên; đoạn chỉ còn rỗng sau khi
lọc thì bỏ. Ngoặc tròn trong câu và ngoặc vuông dài > 60 ký tự không bị đụng tới.
JSON có thêm khóa `cleaning` (số chú thích đã xóa theo loại, số đoạn sửa/bỏ). Cache luôn lưu bản gốc,
nên bật/tắt lọc không cần tải lại; `<lang>.source.vtt` vẫn là bản gốc.

### Tách thành từng câu hoàn chỉnh (`--sentences`, tùy chọn)

Phụ đề YouTube cắt theo thời gian nên một dòng thường chứa nửa câu. `--sentences` (GUI: ô
"Tách thành câu hoàn chỉnh (TXT)"; API: `?sentences=true`) ghép các segment rồi tách lại tại
`. ! ? …` / `。！？`, mỗi dòng TXT một câu. Không tách sau từ viết tắt (`Mr.`, `e.g.`, `TP.`, `J. K.`),
số thập phân, hoặc khi chữ tiếp theo viết thường (`really... really`). Văn bản không có dấu câu
(vd. phụ đề tự động tiếng Thái) được ngắt ở ranh giới segment khi dài quá ~300 ký tự.

Vì một câu có thể bắt đầu giữa segment nên **không dùng chung với timestamp trong TXT** (CLI báo lỗi,
GUI tự khóa ô timestamp, API trả 422). Chỉ TXT thay đổi; SRT và `segments` trong JSON giữ nguyên
timestamp, JSON có thêm danh sách `sentences`. Khi bật cùng `--clean`, lọc chạy trước rồi mới tách câu.

## API

```powershell
.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8000
```

| Endpoint | Mô tả |
|---|---|
| `POST /jobs` `{"url": "...", "language": "th"}` | Tạo job, trả job ID (202). Job trùng đang chạy được dùng lại |
| `POST /jobs/batch` `{"urls": [...], "language": "th"}` | Tạo nhiều job |
| `GET /jobs/{id}` | Trạng thái `queued/running/succeeded/failed` |
| `GET /jobs/{id}/result?format=json\|txt\|srt&timestamps=true&clean=true&sentences=true` | Transcript (409 nếu chưa xong, 422 nếu lỗi) |
| `GET /health` | Kiểm tra sống |

Chỉ chấp nhận host YouTube (chống SSRF), client không truyền được đường dẫn file. Tải audio qua API
bị tắt mặc định (`TRANSCRIPT_BOT_API_ALLOW_AUDIO_DOWNLOAD=1` để bật). Trạng thái job lưu trong SQLite;
job dở dang khi server khởi động lại được đánh dấu `failed`.

## Cài đặt trên máy Windows / macOS khác

Build bộ cài (kết quả trong `dist/`):

```powershell
.venv\Scripts\python.exe -m pip install pyinstaller      # một lần
winget install JRSoftware.InnoSetup                       # một lần, cho bộ cài .exe
.venv\Scripts\python.exe packaging\build.py               # .exe setup + .zip
.venv\Scripts\python.exe packaging\build.py --only zip    # chỉ .zip (nhanh, build được trên mọi OS)
```

| File | Dùng cho | Ghi chú |
|---|---|---|
| `TranscriptBot-Setup-<ver>-windows-x64.exe` | Windows 10/11 | Bộ cài chuẩn (Inno Setup), cài cho user hiện tại, có gỡ cài đặt trong Settings > Apps. Không cần Python. **Chưa ký số** → bị Smart App Control chặn |
| `TranscriptBot-<ver>-script-installer.zip` | Windows **và** macOS | `install.cmd` / `install.command`: tạo venv từ Python chính thức, cài thư viện từ PyPI, tạo shortcut/`TranscriptBot.app`. Cần Internet khi cài; tự cài Python bằng winget nếu thiếu (Windows). Chạy được khi bật Smart App Control. Xem `HUONG-DAN-CAI-DAT.txt` trong zip |
| `TranscriptBot-<ver>-macOS-<arch>.dmg` | macOS | Chỉ build được trên Mac (`python3 packaging/build.py`) hoặc qua GitHub Actions (`.github/workflows/build-installers.yml`, build cả Windows + Mac arm64/Intel) |

Bản đã cài lưu kết quả ở `Documents/TranscriptBot` (thư mục cài đặt có thể không ghi được).
Gỡ cài đặt không xóa thư mục này. Đặt file `portable.txt` cạnh file chạy để giữ kết quả cạnh nó.

**Ký số:** file .exe/.app chưa ký sẽ bị cảnh báo (SmartScreen: "More info > Run anyway";
macOS: System Settings > Privacy & Security > "Open Anyway") và bị **chặn hẳn** trên máy bật
Smart App Control. Muốn phát hành rộng cần chứng chỉ ký code (Windows: Azure Trusted Signing hoặc
chứng chỉ OV/EV; macOS: Apple Developer ID + notarize). Trước khi có chứng chỉ, dùng bộ cài `.zip`.

## Cấu hình (biến môi trường)

`TRANSCRIPT_BOT_OUTPUT_DIR`, `_CACHE_PATH`, `_CACHE_TTL_DAYS` (0 = không hết hạn), `_REQUEST_TIMEOUT`,
`_YTDLP_TIMEOUT`, `_AUDIO_DOWNLOAD_TIMEOUT`, `_MAX_RETRIES`, `_BACKOFF_BASE`, `_BACKOFF_MAX`,
`_GAP_WARNING_SECONDS`, `_WHISPER_MODEL_CPU` (small), `_WHISPER_MODEL_GPU` (large-v3), `_WHISPER_GPU`,
`_WHISPER_CONCURRENCY` (1), `_MAX_WORKERS` (2), `_API_ALLOW_AUDIO_DOWNLOAD` — tất cả có tiền tố `TRANSCRIPT_BOT_`.

## Kiểm thử

```powershell
.venv\Scripts\python.exe -m pytest -q                       # unit test, không cần mạng
$env:RUN_NETWORK_TESTS="1"; .venv\Scripts\python.exe -m pytest tests/test_e2e_network.py -v
```

## Cấu trúc

```
main.py                 CLI (đơn lẻ + batch)
app.py                  FastAPI + job queue
config.py               Cấu hình
extractors/             transcript_api.py, ytdlp_extractor.py, whisper_extractor.py
services/               transcript_service.py (orchestrator), validator.py, cache.py,
                        output.py, cleaner.py, sentences.py, url.py, errors.py
packaging/              build.py (bộ cài), TranscriptBot.iss, script_installer/, icon
tests/                  pytest
```

## Giới hạn

- youtube-transcript-api và yt-dlp là công cụ không chính thức, có thể thay đổi hoặc bị YouTube giới hạn.
- Không cam kết transcript chính xác/đầy đủ 100%; nên đối chiếu thủ công đầu/giữa/cuối với audio.
- Playwright (đọc transcript trên trình duyệt) chưa triển khai — tùy chọn trong tài liệu gốc.
- Chỉ thu thập và tái sử dụng nội dung khi có quyền phù hợp, tuân thủ điều khoản YouTube và bản quyền.
