#!/usr/bin/env python3
#
# bugreport.py
# 2026-12-03
# Version: v1.0.0
#
# PURPOSE:
# The parts of Help > Report a Problem that do not need a window (the window
# is gui_bugreport.py): the report text with the version and system details,
# the app log with the user's home folder and user name taken out, a link
# that opens the GitHub issue form with those fields already filled in, an
# optional screenshot of the app window, and a .zip with everything, kept on
# this computer for the user to attach. Nothing is sent by the app itself:
# the user reviews the issue in their browser and submits it there.

import datetime
import os
import re
import subprocess
import urllib.parse
import zipfile
from pathlib import Path

import recorder
import updates

# GitHub answers "414 URI Too Long" a little past 8 KB; stay well under it
URL_LIMIT = 7000
LOG_LINES = 200          # the end of the log goes into the report
REPORTS_DIR_NAME = "problem-reports"


def scrub(text, home=None, user=None):
    """The text with the home folder shown as ~ and the user name as
    <user>, in both slash directions, so a log can be shared."""
    home = str(home if home is not None else Path.home())
    user = user if user is not None else (os.environ.get("USERNAME") or
                                          os.environ.get("USER") or "")
    if home and home not in ("/", "\\"):
        for variant in {home, home.replace("\\", "/"), home.replace("/", "\\")}:
            text = re.sub(re.escape(variant), "~", text, flags=re.IGNORECASE)
    if len(user) >= 3:
        # only where it is a whole word, so "sam" does not change "sample"
        text = re.sub(rf"(?<![\w.-]){re.escape(user)}(?![\w-])", "<user>", text,
                      flags=re.IGNORECASE)
    return text


def log_tail(text, lines=LOG_LINES):
    """The last lines of the log, scrubbed."""
    kept = text.rstrip("\n").splitlines()[-lines:]
    return scrub("\n".join(kept))


def install_choice(kind=None):
    """The issue form's "How it is installed" choice for this copy."""
    kind = kind or updates.install_kind()
    return {"installer": "Windows installer (setup.exe)",
            "portable": "Windows portable zip",
            "python": "Quick Start install command (Python)",
            "deb": "Linux or macOS install command", "rpm": "Linux or macOS install command",
            "arch": "Linux or macOS install command", "snap": "Linux or macOS install command",
            "brew": "Linux or macOS install command"}.get(kind, "Other")


def report_text(summary, what, steps, details, log=""):
    """The whole report as Markdown, saved in the .zip and copied to the
    clipboard (the issue form gets the same parts, field by field)."""
    parts = [f"# {summary.strip() or 'Problem report'}", "",
             "## What happened, and what did you expect?", "", what.strip() or "-", ""]
    if steps.strip():
        parts += ["## Steps to reproduce", "", steps.strip(), ""]
    parts += ["## Version and system", "", "```", details.strip(), "```", ""]
    if log.strip():
        parts += ["## Log", "", "```text", log.strip(), "```", ""]
    return "\n".join(parts)


def issue_url(summary, what, steps, details, version, os_name, log=""):
    """A link to the bug report form with the fields filled in. The log is
    cut from the top (the newest lines are kept) until the link is short
    enough; a note says the full log is in the .zip."""
    base = updates.BUG_REPORT_URL

    def build(log_part, what_part):
        fields = {"title": summary.strip(), "version": version, "os": os_name,
                  "install": install_choice(),
                  "what": what_part + "\n\n" + details.strip(), "steps": steps.strip()}
        if log_part:
            fields["log"] = log_part
        return base + "&" + urllib.parse.urlencode(fields, quote_via=urllib.parse.quote)

    note = "[...] The full log is in the attached report .zip.\n"
    lines = log.strip().splitlines()
    url = build("\n".join(lines), what.strip())
    while len(url) > URL_LIMIT and lines:
        lines = lines[max(1, len(lines) // 4):]          # drop the oldest quarter
        url = build(note + "\n".join(lines) if lines else note, what.strip())
    if len(url) > URL_LIMIT:                             # a very long description
        cut = what.strip()
        while len(url) > URL_LIMIT and len(cut) > 200:
            cut = cut[:len(cut) * 3 // 4]
            url = build(note, cut + " [...]")
    return url


def reports_dir(settings_dir):
    return Path(settings_dir) / REPORTS_DIR_NAME


def new_report_folder(settings_dir, now=None):
    """A new, empty folder for one report, named by the date and time."""
    stamp = (now or datetime.datetime.now()).strftime("%Y-%m-%d_%H%M%S")
    folder = reports_dir(settings_dir) / stamp
    n = 1
    while folder.exists():
        n += 1
        folder = reports_dir(settings_dir) / f"{stamp}_{n}"
    folder.mkdir(parents=True)
    return folder


def write_bundle(folder, report, log="", screenshot=None):
    """report.md, log.txt, and the screenshot in folder, and all of them in
    one .zip next to them. Returns the .zip's path."""
    folder = Path(folder)
    (folder / "report.md").write_text(report, encoding="utf-8")
    if log.strip():
        (folder / "log.txt").write_text(log, encoding="utf-8")
    files = [folder / "report.md"] + ([folder / "log.txt"] if log.strip() else [])
    if screenshot and Path(screenshot).is_file():
        files.append(Path(screenshot))
    bundle = folder / f"screencap-docs-report-{folder.name}.zip"
    with zipfile.ZipFile(bundle, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in files:
            zf.write(path, path.name)
    return bundle


def clean_old_reports(settings_dir, keep_days=30, now=None):
    """Remove report folders older than keep_days (they are copies)."""
    limit = (now or datetime.datetime.now()).timestamp() - keep_days * 86400
    root = reports_dir(settings_dir)
    if not root.is_dir():
        return
    for folder in root.iterdir():
        try:
            if folder.is_dir() and folder.stat().st_mtime < limit:
                for path in folder.iterdir():
                    path.unlink()
                folder.rmdir()
        except OSError:
            pass


def screenshot_supported():
    """None when a screenshot of the app window can be taken here, else
    the reason it cannot (Wayland sessions, for example)."""
    return recorder.unsupported_reason()


def screenshot_command(ffmpeg, dest, rect, title=None, display=None):
    """The command that saves one picture of the app window: the window by
    its title on Windows (so nothing around it is included), the window's
    rectangle elsewhere. rect is (x, y, width, height) on the screen."""
    plat = recorder.platform_name()
    x, y, w, h = (int(v) for v in rect)
    if plat == "windows" and title:
        return [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "gdigrab",
                "-i", f"title={title}", "-frames:v", "1", str(dest)]
    if plat == "macos":
        return ["screencapture", "-x", "-R", f"{x},{y},{w},{h}", str(dest)]
    target = display or os.environ.get("DISPLAY", ":0")
    return [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "x11grab",
            "-video_size", f"{w - w % 2}x{h - h % 2}", "-i", f"{target}+{max(x, 0)},{max(y, 0)}",
            "-frames:v", "1", str(dest)]


def take_screenshot(ffmpeg, dest, rect, title=None, timeout=20):
    """Save one picture of the app window. Returns dest, or None when it
    could not be taken (the reason is in the log)."""
    cmd = screenshot_command(ffmpeg, dest, rect, title)
    if cmd[0] != "screencapture" and not ffmpeg:
        return None
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return None
    return Path(dest) if res.returncode == 0 and Path(dest).is_file() else None
