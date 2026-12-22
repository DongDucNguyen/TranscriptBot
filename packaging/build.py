"""Đóng gói TranscriptBot thành bộ cài đặt cho hệ điều hành đang chạy.

    Windows: dist/TranscriptBot-Setup-<ver>-windows-x64.exe   (cần Inno Setup 6)
    macOS:   dist/TranscriptBot-<ver>-macOS-<arch>.dmg          (dùng hdiutil có sẵn)
    Mọi OS:  dist/TranscriptBot-<ver>-script-installer.zip      (install.cmd + install.command;
             không chứa .exe chưa ký -> dùng cho máy bật Smart App Control và cho macOS)

PyInstaller không build chéo hệ điều hành: bộ cài Windows phải build trên Windows,
bộ cài macOS phải build trên Mac (hoặc dùng GitHub Actions: .github/workflows/build-installers.yml).

Chạy:  python packaging/build.py            (từ môi trường đã cài requirements + pyinstaller)
       python packaging/build.py --only zip           (chỉ bộ cài script, build được trên mọi OS)
       python packaging/build.py --skip-pyinstaller   (chỉ đóng gói lại từ dist/ có sẵn)
"""
from __future__ import annotations

import argparse
import os
import platform
import plistlib
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "packaging"
DIST = ROOT / "dist"
NAME = "TranscriptBot"


def read_version() -> str:
    ns: dict = {}
    exec((ROOT / "version.py").read_text(encoding="utf-8"), ns)  # noqa: S102 - file của dự án
    return ns["__version__"]


def run(cmd: list, **kw):
    print("+", " ".join(str(c) for c in cmd), flush=True)
    subprocess.run([str(c) for c in cmd], check=True, **kw)


def ensure_icons():
    if not (PKG / "icon.png").exists() or not (PKG / "icon.ico").exists():
        run([sys.executable, PKG / "make_icon.py"])


def make_icns(work: Path) -> Path:
    """macOS: icon.png -> icon.icns bằng sips + iconutil."""
    iconset = work / "icon.iconset"
    iconset.mkdir(parents=True, exist_ok=True)
    for size in (16, 32, 128, 256, 512):
        for scale in (1, 2):
            px = size * scale
            suffix = "" if scale == 1 else "@2x"
            run(["sips", "-z", px, px, PKG / "icon.png", "--out", iconset / f"icon_{size}x{size}{suffix}.png"],
                stdout=subprocess.DEVNULL)
    icns = work / "icon.icns"
    run(["iconutil", "-c", "icns", iconset, "-o", icns])
    return icns


def pyinstaller(icon: Path):
    args = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--onedir", "--windowed",
        "--name", NAME, "--icon", icon,
        "--distpath", DIST, "--workpath", ROOT / "build", "--specpath", ROOT / "build",
        "--collect-submodules", "uvicorn",
        "--collect-submodules", "extractors",
        "--collect-submodules", "services",
        "--hidden-import", "webvtt",
        "--hidden-import", "version",
        "--exclude-module", "pytest",
        "--exclude-module", "matplotlib",
    ]
    try:
        import faster_whisper  # noqa: F401

        args += ["--collect-data", "faster_whisper", "--collect-binaries", "ctranslate2"]
    except ImportError:
        print("! faster-whisper chưa cài: bộ cài sẽ không có Speech-to-Text (Whisper)")
    if sys.platform == "darwin":
        args += ["--osx-bundle-identifier", "app.transcriptbot.desktop"]
    run(args + [ROOT / "launcher.py"], cwd=ROOT)


# ----------------------------------------------------------------- Windows
def find_iscc() -> Path:
    candidates = [os.environ.get("ISCC"), shutil.which("iscc"), shutil.which("ISCC")]
    for base in (os.environ.get("LOCALAPPDATA"), os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
        if base:
            candidates.append(str(Path(base) / ("Programs" if base == os.environ.get("LOCALAPPDATA") else "")
                                  / "Inno Setup 6" / "ISCC.exe"))
    for c in candidates:
        if c and Path(c).is_file():
            return Path(c)
    sys.exit("Không tìm thấy Inno Setup 6 (ISCC.exe). Cài bằng:  winget install JRSoftware.InnoSetup")


def build_windows(version: str, skip: bool) -> Path:
    if not skip:
        pyinstaller(PKG / "icon.ico")
    source = DIST / NAME
    if not (source / f"{NAME}.exe").exists():
        sys.exit(f"Không thấy {source / (NAME + '.exe')}; chạy lại không kèm --skip-pyinstaller")
    run([find_iscc(), f"/DAppVersion={version}", f"/DSourceDir={source}", f"/DOutputDir={DIST}",
         PKG / "TranscriptBot.iss"])
    return DIST / f"{NAME}-Setup-{version}-windows-x64.exe"


# ------------------------------------------------------------------- macOS
def build_macos(version: str, skip: bool) -> Path:
    app = DIST / f"{NAME}.app"
    if not skip:
        with tempfile.TemporaryDirectory() as tmp:
            pyinstaller(make_icns(Path(tmp)))
    if not app.exists():
        sys.exit(f"Không thấy {app}; chạy lại không kèm --skip-pyinstaller")

    plist_path = app / "Contents" / "Info.plist"
    with plist_path.open("rb") as fh:
        info = plistlib.load(fh)
    info.update({
        "CFBundleDisplayName": NAME,
        "CFBundleShortVersionString": version,
        "CFBundleVersion": version,
        "NSHighResolutionCapable": True,
        "LSMinimumSystemVersion": "11.0",
        "NSHumanReadableCopyright": "TranscriptBot",
    })
    with plist_path.open("wb") as fh:
        plistlib.dump(info, fh)
    # Sửa Info.plist làm hỏng chữ ký ad-hoc của PyInstaller -> ký lại (bắt buộc trên Apple Silicon)
    run(["codesign", "--force", "--deep", "--sign", "-", app])

    arch = "arm64" if platform.machine() == "arm64" else "x64"
    dmg = DIST / f"{NAME}-{version}-macOS-{arch}.dmg"
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp) / NAME
        stage.mkdir()
        run(["ditto", app, stage / app.name])
        (stage / "Applications").symlink_to("/Applications")
        if dmg.exists():
            dmg.unlink()
        run(["hdiutil", "create", "-volname", NAME, "-srcfolder", stage, "-ov", "-format", "UDZO", dmg])
    return dmg


# ------------------------------------------------- Script installer (.zip)
APP_FILES = ["launcher.py", "gui.py", "main.py", "app.py", "config.py", "version.py",
             "requirements.txt", "requirements-optional.txt"]
APP_DIRS = ["extractors", "services"]


def build_script_zip(version: str) -> Path:
    """Bộ cài dạng script cho Windows + macOS: không có .exe chưa ký nên chạy được khi bật
    Smart App Control; build được trên bất kỳ hệ điều hành nào."""
    import stat
    import zipfile

    src = PKG / "script_installer"
    top = f"{NAME}-{version}"
    out = DIST / f"{NAME}-{version}-script-installer.zip"
    DIST.mkdir(exist_ok=True)

    def add(zf: zipfile.ZipFile, arcname: str, data: bytes, executable: bool = False):
        info = zipfile.ZipInfo(f"{top}/{arcname}", date_time=(2026, 1, 1, 0, 0, 0))
        info.compress_type = zipfile.ZIP_DEFLATED
        mode = 0o755 if executable else 0o644
        info.external_attr = (stat.S_IFREG | mode) << 16
        zf.writestr(info, data)

    def text(path: Path, crlf: bool) -> bytes:
        body = path.read_text(encoding="utf-8").replace("\r\n", "\n")
        return (body.replace("\n", "\r\n") if crlf else body).encode("utf-8")

    with zipfile.ZipFile(out, "w") as zf:
        for name in ("install.cmd", "uninstall.cmd"):  # cmd.exe cần CRLF
            add(zf, name, text(src / name, crlf=True))
        for name in ("install.command", "uninstall.command"):
            add(zf, name, text(src / name, crlf=False), executable=True)
        add(zf, "HUONG-DAN-CAI-DAT.txt", text(src / "HUONG-DAN-CAI-DAT.txt", crlf=True))
        add(zf, "version.txt", version.encode())
        for name in APP_FILES:
            add(zf, f"app/{name}", (ROOT / name).read_bytes())
        for folder in APP_DIRS:
            for f in sorted((ROOT / folder).glob("*.py")):
                add(zf, f"app/{folder}/{f.name}", f.read_bytes())
        for name in ("icon.png", "icon.ico"):
            add(zf, f"app/packaging/{name}", (PKG / name).read_bytes())
    return out


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--only", choices=["native", "zip"],
                   help="native: chỉ bộ cài .exe/.dmg; zip: chỉ bộ cài script (mặc định: cả hai)")
    p.add_argument("--skip-pyinstaller", action="store_true", help="Dùng lại kết quả PyInstaller trong dist/")
    args = p.parse_args()
    version = read_version()
    ensure_icons()
    outputs = []
    if args.only != "zip":
        if sys.platform == "win32":
            outputs.append(build_windows(version, args.skip_pyinstaller))
        elif sys.platform == "darwin":
            outputs.append(build_macos(version, args.skip_pyinstaller))
        elif args.only == "native":
            sys.exit("Bộ cài native chỉ build được trên Windows hoặc macOS")
    if args.only != "native":
        outputs.append(build_script_zip(version))
    print("\nXong:")
    for out in outputs:
        print(f"  {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
