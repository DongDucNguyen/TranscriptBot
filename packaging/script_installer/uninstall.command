#!/bin/bash
# Gỡ TranscriptBot. KHÔNG xóa ~/Documents/TranscriptBot (transcript và cache của bạn).
set -euo pipefail
DEST="$(cd "$(dirname "$0")" && pwd)"
APPS="${TB_APP_DIR:-$HOME/Applications}"

echo "Gỡ cài đặt TranscriptBot ($DEST và $APPS/TranscriptBot.app)"
echo "(Transcript trong ~/Documents/TranscriptBot được giữ lại.)"
if [ -z "${TB_INSTALL_DIR:-}" ]; then
  read -r -p "Tiếp tục? [y/N]: " ans || ans=""
  case "$ans" in [yY]*) ;; *) exit 1 ;; esac
fi
rm -rf "$APPS/TranscriptBot.app" "$DEST"
echo "Đã gỡ cài đặt TranscriptBot."
