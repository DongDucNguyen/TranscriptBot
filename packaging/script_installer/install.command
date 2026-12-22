#!/bin/bash
# Bộ cài TranscriptBot cho macOS (không cần quyền admin).
# Double-click file này (hoặc chạy:  bash install.command  trong Terminal).
# Tạo ~/Applications/TranscriptBot.app; kết quả lưu ở ~/Documents/TranscriptBot.
# Biến môi trường cho kiểm thử: TB_INSTALL_DIR, TB_APP_DIR, TB_WHISPER=0/1
set -euo pipefail

SRC="$(cd "$(dirname "$0")" && pwd)"
DEST="${TB_INSTALL_DIR:-$HOME/Library/Application Support/TranscriptBot}"
APPS="${TB_APP_DIR:-$HOME/Applications}"
VENV="$DEST/venv"
APPDIR="$DEST/app"
BUNDLE="$APPS/TranscriptBot.app"

echo "============================================"
echo "  Cài đặt TranscriptBot"
echo "  Ứng dụng: $BUNDLE"
echo "  Kết quả lưu ở: ~/Documents/TranscriptBot"
echo "============================================"

fail() { echo; echo "[LỖI] $*"; echo "Cài đặt chưa hoàn tất."; [ -t 0 ] && read -r -p "Nhấn Enter để đóng..." _; exit 1; }

# ------------------------------------------------------------------ Python
find_python() {
  local c
  for c in python3.13 python3.12 python3.11 python3.10 \
           /Library/Frameworks/Python.framework/Versions/3.1[0-9]/bin/python3 \
           /opt/homebrew/bin/python3 /usr/local/bin/python3 python3; do
    if command -v "$c" >/dev/null 2>&1 && \
       "$c" -c 'import sys, tkinter; sys.exit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; then
      command -v "$c"; return 0
    fi
  done
  return 1
}

PY="$(find_python || true)"
if [ -z "$PY" ]; then
  echo
  echo "Chưa có Python 3.10+ kèm tkinter."
  echo "Cách 1 (khuyến nghị): tải Python 3.12 'macOS 64-bit universal2 installer' tại"
  echo "    https://www.python.org/downloads/macos/   rồi chạy lại file này."
  if command -v brew >/dev/null 2>&1; then
    echo "Cách 2 (Homebrew):  brew install python@3.12 python-tk@3.12"
  fi
  command -v open >/dev/null 2>&1 && open "https://www.python.org/downloads/macos/" || true
  fail "Không tìm thấy Python phù hợp."
fi
echo "Dùng Python: $PY ($("$PY" --version 2>&1))"

# ---------------------------------------------------------------- Copy app
echo "[1/4] Sao chép ứng dụng..."
mkdir -p "$DEST"
rm -rf "$APPDIR"
cp -R "$SRC/app" "$APPDIR"
echo installed > "$APPDIR/installed.txt"
cp "$SRC/uninstall.command" "$DEST/uninstall.command"
chmod +x "$DEST/uninstall.command"

# ------------------------------------------------------------- venv + pip
echo "[2/4] Tạo môi trường Python..."
[ -x "$VENV/bin/python" ] || "$PY" -m venv "$VENV" || fail "Không tạo được venv."
echo "[3/4] Cài thư viện (cần Internet, có thể mất vài phút)..."
"$VENV/bin/python" -m pip install --disable-pip-version-check -q --upgrade pip
"$VENV/bin/python" -m pip install --disable-pip-version-check -q -r "$APPDIR/requirements.txt" \
  || fail "Cài thư viện thất bại."

WANT="${TB_WHISPER:-}"
if [ -z "$WANT" ]; then
  echo
  read -r -p "Cài thêm Speech-to-Text (Whisper, ~300 MB) cho video không có phụ đề? [y/N]: " ans || ans=""
  case "$ans" in [yY]*) WANT=1 ;; *) WANT=0 ;; esac
fi
if [ "$WANT" = "1" ]; then
  "$VENV/bin/python" -m pip install --disable-pip-version-check -q -r "$APPDIR/requirements-optional.txt" \
    || echo "[CẢNH BÁO] Không cài được Whisper - các chức năng khác vẫn dùng bình thường."
fi
"$VENV/bin/python" -m compileall -q "$APPDIR" >/dev/null 2>&1 || true

# --------------------------------------------------------------- .app
echo "[4/4] Tạo TranscriptBot.app..."
VERSION="$(cat "$SRC/version.txt" 2>/dev/null || echo 0.0.0)"
rm -rf "$BUNDLE"
mkdir -p "$BUNDLE/Contents/MacOS" "$BUNDLE/Contents/Resources"
cat > "$BUNDLE/Contents/MacOS/TranscriptBot" <<EOF
#!/bin/bash
mkdir -p "\$HOME/Library/Logs"
cd "$APPDIR"
exec "$VENV/bin/python" "$APPDIR/launcher.py" "\$@" 2>>"\$HOME/Library/Logs/TranscriptBot.log"
EOF
chmod +x "$BUNDLE/Contents/MacOS/TranscriptBot"
cat > "$BUNDLE/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleName</key><string>TranscriptBot</string>
  <key>CFBundleDisplayName</key><string>TranscriptBot</string>
  <key>CFBundleIdentifier</key><string>app.transcriptbot.desktop</string>
  <key>CFBundleExecutable</key><string>TranscriptBot</string>
  <key>CFBundleIconFile</key><string>icon</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$VERSION</string>
  <key>CFBundleVersion</key><string>$VERSION</string>
  <key>NSHighResolutionCapable</key><true/>
</dict></plist>
EOF
# Icon .icns từ icon.png (sips/iconutil có sẵn trên macOS)
if command -v iconutil >/dev/null 2>&1; then
  TMPI="$(mktemp -d)/icon.iconset"; mkdir -p "$TMPI"
  for s in 16 32 128 256 512; do
    sips -z $s $s "$APPDIR/packaging/icon.png" --out "$TMPI/icon_${s}x${s}.png" >/dev/null 2>&1 || true
    sips -z $((s*2)) $((s*2)) "$APPDIR/packaging/icon.png" --out "$TMPI/icon_${s}x${s}@2x.png" >/dev/null 2>&1 || true
  done
  iconutil -c icns "$TMPI" -o "$BUNDLE/Contents/Resources/icon.icns" 2>/dev/null || true
fi
touch "$BUNDLE"

echo
echo "============================================"
echo "  Cài đặt xong! Mở TranscriptBot từ Launchpad hoặc thư mục ~/Applications."
echo "  Gỡ cài đặt: chạy \"$DEST/uninstall.command\""
echo "============================================"
if [ -z "${TB_INSTALL_DIR:-}" ]; then
  open "$BUNDLE" || true
fi
