#!/usr/bin/env python3
#
# toolsetup.py
# 2026-12-03
# Version: v1.0.0
#
# PURPOSE:
# The helper programs ScreenCap Docs uses (FFmpeg, Tesseract OCR, Pandoc,
# a Chromium browser, VLC, and the faster-whisper speech recognition), and
# how to install or update each one on this computer: winget on Windows,
# Homebrew on macOS, the system package manager on Linux (asking for the
# administrator password through pkexec), and pip for faster-whisper. The
# snap has its own copies, updated with the snap. The window for this is
# gui_tools.py (Help > Helper Programs). Also finds programs that a
# package manager just installed, without restarting the app: on Windows
# the PATH is read again from the registry, and on macOS the Homebrew
# folders are added (an app opened from the Finder does not get them).

import os
import re
import shutil
import subprocess
import sys

import apppaths
from i18n import N_

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
NEW_CONSOLE = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)


class Tool:
    """One helper program. attr is the App attribute that holds its path;
    the package names are per package manager (None: not offered there)."""

    def __init__(self, attr, name, purpose, winget=None, brew=None, apt=None, dnf=None,
                 pacman=None, version_args=("--version",), required=False):
        self.attr, self.name, self.purpose = attr, name, purpose
        self.packages = {"winget": winget, "brew": brew, "apt": apt, "dnf": dnf,
                         "pacman": pacman}
        self.version_args = version_args
        self.required = required


TOOLS = (
    Tool("ffmpeg", "FFmpeg", N_("Reads the recordings (required)"), winget="Gyan.FFmpeg",
         brew="ffmpeg", apt="ffmpeg", dnf="ffmpeg", pacman="ffmpeg",
         version_args=("-version",), required=True),
    Tool("tesseract", "Tesseract OCR", N_("Automatic blurring"), winget="UB-Mannheim.TesseractOCR",
         brew="tesseract", apt="tesseract-ocr tesseract-ocr-eng", dnf="tesseract",
         pacman="tesseract tesseract-data-eng"),
    Tool("pandoc", "Pandoc", N_("Word export"), winget="JohnMacFarlane.Pandoc", brew="pandoc",
         apt="pandoc", dnf="pandoc", pacman="pandoc"),
    # Edge comes with Windows and updates itself
    Tool("browser", N_("Edge, Chrome, or Chromium"), N_("PDF export"), brew="--cask google-chrome",
         apt="chromium", dnf="chromium", pacman="chromium", version_args=None),
    # vlc --version opens a window on Windows, so no version there
    Tool("vlc", "VLC", N_("Play in VLC"), winget="VideoLAN.VLC", brew="--cask vlc", apt="vlc",
         dnf="vlc", pacman="vlc", version_args=None if os.name == "nt" else ("--version",)),
    Tool("whisper_python", "faster-whisper", N_("Captions from narration"), version_args=None),
)

VERSION_RE = re.compile(r"\d+(?:\.\d+)+(?:[-+~][0-9A-Za-z_.]+)?")


def disabled_by_policy():
    """SCREENCAP_NO_TOOL_INSTALL=1: the administrator manages the helper
    programs, so the window only shows them (no Install or Update)."""
    return os.environ.get("SCREENCAP_NO_TOOL_INSTALL", "").strip().lower() in ("1", "true", "yes")


# ---------------------------------------------------------------- the PATH

def refresh_path(environ=None):
    """Add folders a package manager may have put programs in since the app
    started. Returns the folders added."""
    environ = os.environ if environ is None else environ
    current = environ.get("PATH", "")
    have = {os.path.normcase(p.rstrip("\\/")) for p in current.split(os.pathsep) if p}
    wanted = []
    if os.name == "nt":
        wanted = _registry_path()
        local = environ.get("LOCALAPPDATA")
        if local:                         # winget's links to "portable" packages
            wanted.append(os.path.join(local, "Microsoft", "WinGet", "Links"))
    elif sys.platform == "darwin":
        wanted = ["/opt/homebrew/bin", "/usr/local/bin"]
    added = [p for p in dict.fromkeys(wanted)
             if p and os.path.normcase(p.rstrip("\\/")) not in have and os.path.isdir(p)]
    if added:
        environ["PATH"] = os.pathsep.join([current] + added) if current else os.pathsep.join(added)
    return added


def _registry_path():
    """The machine and user PATH as Windows has them now."""
    try:
        import winreg
    except ImportError:
        return []
    found = []
    for hive, key in ((winreg.HKEY_LOCAL_MACHINE,
                       r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
                      (winreg.HKEY_CURRENT_USER, "Environment")):
        try:
            with winreg.OpenKey(hive, key) as k:
                value, _kind = winreg.QueryValueEx(k, "Path")
        except OSError:
            continue
        found += [os.path.expandvars(p) for p in str(value).split(";") if p.strip()]
    return found


# --------------------------------------------------------------- versions

def tool_version(tool, path, timeout=8):
    """The version a program reports, or "" (unknown, or no version asked)."""
    if not path:
        return ""
    if tool.attr == "whisper_python":
        args = [path, "-c", "import faster_whisper; print(faster_whisper.__version__)"]
    elif tool.version_args:
        args = [path, *tool.version_args]
    else:
        return ""
    try:
        res = subprocess.run(args, capture_output=True, text=True, timeout=timeout,
                             encoding="utf-8", errors="replace", creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return ""
    for line in (res.stdout + "\n" + res.stderr).splitlines():
        match = VERSION_RE.search(line)
        if match:
            return match.group(0)
    return ""


# -------------------------------------------------------- package managers

def manager(kind=None, which=shutil.which, platform=None):
    """The package manager for the helper programs on this computer:
    'winget', 'brew', 'apt', 'dnf', 'pacman', 'snap' (the snap's own copies),
    or None when there is none to use."""
    platform = platform or sys.platform
    if kind == "snap":
        return "snap"
    if platform.startswith("win"):
        return "winget" if which("winget") else None
    if platform == "darwin":
        return "brew" if brew_path(which) else None
    for name, exe in (("apt", "apt-get"), ("dnf", "dnf"), ("pacman", "pacman")):
        if which(exe):
            return name
    return None


def brew_path(which=shutil.which):
    found = which("brew")
    if found:
        return found
    for path in ("/opt/homebrew/bin/brew", "/usr/local/bin/brew"):
        if os.path.isfile(path):
            return path
    return None


def can_install(tool, mgr):
    if tool.attr == "whisper_python":
        return False          # installed with the app's install command (needs Python)
    return bool(mgr and mgr != "snap" and tool.packages.get(mgr))


def command(tool, mgr, installed, which=shutil.which, whisper_python=None):
    """The command that installs (installed False) or updates the program,
    as a list for subprocess, or None when it cannot be done from here.
    Linux package managers run through pkexec, which asks for the password
    in a window; without pkexec, None (the copyable text says what to do)."""
    if disabled_by_policy():
        return None
    if tool.attr == "whisper_python":
        if installed and whisper_python:
            return [whisper_python, "-m", "pip", "install", "--upgrade",
                    "--disable-pip-version-check", "faster-whisper"]
        return None
    if not can_install(tool, mgr):
        return None
    packages = tool.packages[mgr].split()
    if mgr == "winget":
        verb = "upgrade" if installed else "install"
        return ["winget", verb, "--id", packages[0], "-e",
                "--accept-source-agreements", "--accept-package-agreements"]
    if mgr == "brew":
        verb = "upgrade" if installed else "install"
        return [brew_path(which) or "brew", verb] + packages
    sudo = which("pkexec")
    if not sudo:
        return None
    if mgr == "apt":
        # one password prompt for both: refresh the package lists, then install
        # (install also updates a package that is already there)
        return [sudo, "sh", "-c", "apt-get update && apt-get install -y " + " ".join(packages)]
    if mgr == "dnf":
        return [sudo, "dnf", "install" if not installed else "upgrade", "-y"] + packages
    if mgr == "pacman":
        return [sudo, "pacman", "-S", "--needed", "--noconfirm"] + packages
    return None


def command_text(tool, mgr, installed):
    """The command to type in a terminal, for showing and copying. None when
    there is no package for this computer."""
    if disabled_by_policy() or tool.attr == "whisper_python" or not can_install(tool, mgr):
        return None
    packages = tool.packages[mgr]
    verb = "upgrade" if installed else "install"
    return {
        "winget": f"winget {verb} --id {packages} -e",
        "brew": f"brew {verb} {packages}",
        "apt": f"sudo apt-get update && sudo apt-get install -y {packages}",
        "dnf": f"sudo dnf {'upgrade' if installed else 'install'} -y {packages}",
        "pacman": f"sudo pacman -S --needed {packages}",
    }[mgr]


def run(cmd, timeout=3600):
    """Run an install or update command and wait for it. winget gets its own
    console window, so its progress (and any question it asks) shows.
    Returns (exit code, output)."""
    visible = os.name == "nt" and cmd and cmd[0] == "winget"
    try:
        res = subprocess.run(cmd, capture_output=not visible, text=True, timeout=timeout,
                             encoding="utf-8", errors="replace",
                             creationflags=NEW_CONSOLE if visible else NO_WINDOW)
    except (OSError, subprocess.SubprocessError) as exc:
        return -1, str(exc)
    return res.returncode, ((res.stdout or "") + (res.stderr or "")).strip()


def find_all():
    """attr -> path of each helper program found now (None when missing)."""
    import export
    import player
    import redact
    import screencap
    import transcribe
    return {"ffmpeg": screencap.find_tool("ffmpeg"), "ffprobe": screencap.find_tool("ffprobe"),
            "tesseract": redact.find_tesseract(), "pandoc": export.find_pandoc(),
            "browser": export.find_browser(), "vlc": player.find_vlc(),
            "whisper_python": transcribe.find_python()}


def bundled_ffmpeg():
    """True when this copy uses its own FFmpeg in tools/ffmpeg (the portable
    zip), which a package manager does not update."""
    base = apppaths.APP_DIR / "tools" / "ffmpeg"
    return any((base / name).is_file() for name in
               ("bin/ffmpeg.exe", "bin/ffmpeg", "ffmpeg.exe", "ffmpeg"))
