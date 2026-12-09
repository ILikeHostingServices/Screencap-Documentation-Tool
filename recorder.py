#!/usr/bin/env python3
#
# recorder.py
# 2026-12-09
# Version: v1.3.2
#
# PURPOSE:
# The built-in screen recorder. FFmpeg records the screen (and, if chosen,
# a microphone for narration) while this module notes where and when the
# mouse is clicked and which keys are pressed, so the steps found in the
# recording can be captioned and marked automatically (see actions.py).
#
#   Windows: FFmpeg gdigrab (all monitors), dshow for the microphone
#   macOS:   FFmpeg avfoundation (main display); needs the Screen Recording
#            permission, and Input Monitoring for keys
#   Linux:   FFmpeg x11grab (X11 sessions; Wayland is not supported),
#            PulseAudio or ALSA for the microphone
#
# Input is read with the system's own functions (ctypes, no extra
# packages): on Linux the X RECORD extension reports every click and key;
# on Windows and macOS the buttons and keys are checked about 60 times a
# second, with the system's "pressed since" flags and counters so that very
# short clicks and taps are not missed. The
# text typed is never stored: letters, digits, and punctuation only count as
# "typing". Enter, Tab, Esc, function and arrow keys, and shortcuts such as
# Ctrl+S are stored by name. Keys that type a character with AltGr (Ctrl+Alt
# on Windows, such as @ or a euro sign on many European keyboards) or with
# Option on a Mac also only count as typing, so a password is never stored
# as a list of "shortcuts".
#
# Administrators can stop keys from being noted for everyone by setting the
# environment variable SCREENCAP_NO_KEYS=1 (for example with Group Policy);
# clicks are still recorded.
#
# Next to each recording, <name>.events.json holds the clicks and keys with
# their time in the recording and the screen area that was recorded.
#
# What is recorded (area=): the whole screen (all monitors on Windows, the
# whole X11 screen, the main display on a Mac), or a rectangle of it: one
# window (its rectangle when it was picked, see window_at) or an area drawn
# by the user. Clicks outside the rectangle are left out.
#
# Sound (optional): a microphone for narration, the computer's own sound
# (system_audio=, see list_system_audio), or both mixed into one track.
#   Windows: a loopback recording device such as "Stereo Mix" (switch it on
#            under Sound settings > More sound settings > Recording) or a
#            virtual cable
#   macOS:   a loopback driver such as BlackHole
#   Linux:   the PulseAudio or PipeWire monitor of the default output
#
# Windows shows administrator (UAC) prompts and the lock screen on a secure
# desktop that no program may capture, and FFmpeg stops when it appears. The
# recording then pauses: what was recorded is kept as a part, FFmpeg is
# started again every second, and when the secure desktop has closed the
# recording carries on into a new part. On Stop the parts are joined into
# one video (parts of a different screen size, after the resolution changed,
# are saved as "<name> (part N).mkv" instead). The time on the secure desktop
# is left out, and so are the clicks made there.

import ctypes
import ctypes.util
import functools
import json
import os
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

from i18n import N_, _

EVENTS_SUFFIX = ".events.json"
EVENTS_FORMAT = 1
FPS = 15
POLL_HZ = 60
DOUBLE_CLICK_TIME = 0.5      # seconds between the clicks of a double-click
DOUBLE_CLICK_DIST = 6        # pixels
DRAG_DIST = 12               # pixels the mouse must move while held to be a drag
TYPING_GAP = 3.0             # keystrokes closer than this are one "typing" action
REPEAT_GAP = 1.0             # the same key pressed again within this counts up

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
RETRY_SECONDS = 1.0          # how often a paused recording tries to carry on
# FFmpeg's gdigrab cannot copy the screen: the secure desktop is showing
CAPTURE_LOST_RE = re.compile(r"Failed to capture image")
SIZE_RE = re.compile(r"Video: .*?(\d{2,5})x(\d{2,5})")
# Encoder statistics FFmpeg prints when it finishes: never the reason it stopped
STATS_RE = re.compile(r"^\[(?:libx264|libx265|h264_\w+|hevc_\w+|aac)\b[^\]]*\] |^(?:frame|video|size)[=:]")
MODIFIERS = ("Ctrl", "Alt", "Shift", "Win", "Cmd")
NAMED_KEYS = ("Enter", "Tab", "Esc", "Delete", "Up", "Down", "Left", "Right", "Home", "End",
              "PageUp", "PageDown", "Insert") + tuple(f"F{n}" for n in range(1, 13))
# Keys that only count as "typing" (their character is never stored)
TYPING = "char"


def keys_disabled_by_policy():
    """True when the administrator has switched off noting keys
    (SCREENCAP_NO_KEYS=1)."""
    return os.environ.get("SCREENCAP_NO_KEYS", "").strip().lower() in ("1", "true", "yes")


class RecorderError(Exception):
    """A problem worth showing to the user as-is. The message is English
    (for the log), marked with N_; values fill its {names}. translated()
    gives it in the app's language."""

    def __init__(self, message, **values):
        self.template, self.values = message, values
        super().__init__(message.format(**values) if values else message)

    def translated(self):
        text = _(self.template)
        return text.format(**self.values) if self.values else text


def load_library(name, soname):
    """A shared library by its short name, or by its file name when the
    lookup fails (inside a snap, find_library cannot see the snap's own
    libraries, but loading them by file name works). None when missing."""
    for candidate in (ctypes.util.find_library(name), soname):
        if candidate:
            try:
                return ctypes.cdll.LoadLibrary(candidate)
            except OSError:
                pass
    return None


def platform_name():
    if os.name == "nt":
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    return "linux"


def unsupported_reason():
    """Why recording cannot work here, or None when it can."""
    plat = platform_name()
    if plat == "linux":
        if os.environ.get("XDG_SESSION_TYPE", "").lower() == "wayland" or (
                os.environ.get("WAYLAND_DISPLAY") and not os.environ.get("DISPLAY")):
            return N_("Recording needs an X11 desktop session; this one uses Wayland, "
                      "where other programs may not capture the screen. Log out and "
                      "choose an \"on Xorg\" or \"X11\" session at the login screen, or "
                      "record with your desktop's own recorder (GNOME: Ctrl+Shift+Alt+R) "
                      "and put the file in the Recordings folder.")
        if not os.environ.get("DISPLAY"):
            return N_("No X11 display was found (the DISPLAY variable is not set).")
        if load_library("X11", "libX11.so.6") is None:
            return N_("The X11 library (libX11) was not found.")
    return None


def events_path(video):
    video = Path(video)
    return video.with_name(video.stem + EVENTS_SUFFIX)


def default_name():
    return time.strftime("Recording %Y-%m-%d %H-%M-%S.mkv")


# ---------------------------------------------------------------------------
# FFmpeg command
# ---------------------------------------------------------------------------

# Recording devices that capture what the computer plays, not a microphone
SYSTEM_SOUND_RE = re.compile(r"stereo mix|what u hear|wave out|wave-out|loopback|"
                             r"cable output|virtual-audio-capturer|blackhole|soundflower",
                             re.I)
MIN_AREA = 32                # pixels: a smaller rectangle is not worth recording


def _run(cmd):
    return subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                          errors="replace", stdin=subprocess.DEVNULL, creationflags=NO_WINDOW)


@functools.lru_cache(maxsize=None)
def input_queue_option(ffmpeg):
    """["-thread_queue_size", "1024"] when this FFmpeg takes it as an input
    option (a bigger queue keeps a slow encoder from dropping screen frames),
    else []. Newer FFmpeg only has it as an output option and refuses to
    start when it is given for an input."""
    option = ["-thread_queue_size", "1024"]
    try:
        res = _run([ffmpeg, "-hide_banner", "-loglevel", "error",
                    "-thread_queue_size", "8", "-f", "lavfi", "-i", "nullsrc=s=16x16:d=0.1",
                    "-frames:v", "1", "-f", "null", "-"])
    except OSError:
        return option
    if res.returncode != 0 and "thread_queue_size" in (res.stderr or ""):
        return []
    return option


def pick_encoder(ffmpeg):
    """Video encoder options: H.264 when FFmpeg has it, else MPEG-4."""
    out = _run([ffmpeg, "-hide_banner", "-encoders"]).stdout
    if re.search(r"^\s*V\S*\s+libx264\s", out, re.M):
        return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-g", str(FPS * 10)]
    if re.search(r"^\s*V\S*\s+libopenh264\s", out, re.M):
        return ["-c:v", "libopenh264", "-b:v", "4M", "-g", str(FPS * 10)]
    return ["-c:v", "mpeg4", "-q:v", "3", "-g", str(FPS * 10)]


def list_avfoundation(ffmpeg):
    """({index: name} of video devices, {index: name} of audio devices)."""
    res = _run([ffmpeg, "-hide_banner", "-f", "avfoundation", "-list_devices", "true",
                "-i", ""])
    video, audio, section = {}, {}, None
    for line in res.stderr.splitlines():
        if "video devices" in line:
            section = video
        elif "audio devices" in line:
            section = audio
        else:
            m = re.search(r"\]\s*\[(\d+)\]\s*(.+)$", line)
            if m and section is not None:
                section[int(m.group(1))] = m.group(2).strip()
    return video, audio


def _dshow_audio(ffmpeg):
    """Names of the DirectShow audio devices (Windows)."""
    res = _run([ffmpeg, "-hide_banner", "-list_devices", "true", "-f", "dshow",
                "-i", "dummy"])
    names = re.findall(r'"([^"]+)"\s*\(audio\)', res.stderr)
    if not names:   # older FFmpeg lists devices under a heading instead
        section = False
        for line in res.stderr.splitlines():
            if "DirectShow audio devices" in line:
                section = True
            elif "DirectShow video devices" in line:
                section = False
            elif section:
                m = re.search(r'\]\s+"([^"]+)"\s*$', line)
                if m:
                    names.append(m.group(1))
    return list(dict.fromkeys(names))


def list_system_audio(ffmpeg):
    """Sources of the computer's own sound FFmpeg can record: list of
    (label, spec), spec for command(system_audio=). Empty when there is
    none (Windows without Stereo Mix or a virtual cable, a Mac without a
    loopback driver)."""
    plat = platform_name()
    if plat == "windows":
        return [(n, n) for n in _dshow_audio(ffmpeg) if SYSTEM_SOUND_RE.search(n)]
    if plat == "macos":
        _, audio = list_avfoundation(ffmpeg)
        return [(name, str(i)) for i, name in sorted(audio.items())
                if SYSTEM_SOUND_RE.search(name)]
    devices = _run([ffmpeg, "-hide_banner", "-devices"]).stdout
    if re.search(r"^\s*D\S*\s+pulse\s", devices, re.M):
        return [("System sound", "pulse:@DEFAULT_MONITOR@")]
    return []


def fit_area(area, screen):
    """area ([x, y, width, height]) cut to the screen and to an even size
    (H.264 needs one). Raises RecorderError when too little is left."""
    x, y, w, h = (int(round(v)) for v in area)
    sx, sy, sw, sh = (int(round(v)) for v in screen) if screen else (x, y, w, h)
    x0, y0 = max(x, sx), max(y, sy)
    x1, y1 = min(x + w, sx + sw), min(y + h, sy + sh)
    w, h = (x1 - x0) // 2 * 2, (y1 - y0) // 2 * 2
    if w < MIN_AREA or h < MIN_AREA:
        raise RecorderError(N_("The area to record is too small or off the screen."))
    return [x0, y0, w, h]


def list_microphones(ffmpeg):
    """Microphones FFmpeg can record from: list of (label, spec). spec is
    passed back to command()."""
    plat = platform_name()
    if plat == "windows":
        return [(n, n) for n in _dshow_audio(ffmpeg) if not SYSTEM_SOUND_RE.search(n)]
    if plat == "macos":
        _, audio = list_avfoundation(ffmpeg)
        return [(name, str(i)) for i, name in sorted(audio.items())
                if not SYSTEM_SOUND_RE.search(name)]
    devices = _run([ffmpeg, "-hide_banner", "-devices"]).stdout
    if re.search(r"^\s*D\S*\s+pulse\s", devices, re.M):
        return [("Default microphone", "pulse:default")]
    if re.search(r"^\s*D\S*\s+alsa\s", devices, re.M):
        return [("Default microphone", "alsa:default")]
    return []


def command(ffmpeg, dest, encoder, microphone=None, display=None, screen_index=None,
            area=None, system_audio=None, screen=None):
    """The FFmpeg command that records the screen into dest (.mkv). Every
    input is timestamped with the wall clock, so FFmpeg reports when the
    first frame was taken ("start:") and clicks can be placed in the video.
    area ([x, y, width, height], from fit_area) records only that part of
    the screen; screen is the whole screen's rectangle in the same units
    (needed on a Mac, where the display is recorded whole and cut down).
    system_audio is a spec from list_system_audio; with a microphone too,
    the two are mixed into one sound track."""
    plat = platform_name()
    cmd = [ffmpeg, "-hide_banner", "-loglevel", "info", "-y"]
    clock = input_queue_option(ffmpeg) + ["-use_wallclock_as_timestamps", "1"]
    sounds = []        # FFmpeg stream names of the sound inputs
    crop = ""
    if plat == "windows":
        grab = ["-f", "gdigrab", "-framerate", str(FPS), "-draw_mouse", "1"]
        if area:
            x, y, w, h = area
            grab += ["-offset_x", str(x), "-offset_y", str(y), "-video_size", f"{w}x{h}"]
        cmd += clock + grab + ["-i", "desktop"]
        for device in (microphone, system_audio):
            if device:
                cmd += clock + ["-f", "dshow", "-i", f"audio={device}"]
                sounds.append(f"{len(sounds) + 1}:a:0")
    elif plat == "macos":
        if screen_index is None:
            raise RecorderError(N_("No screen to record was found (FFmpeg lists no "
                                   "\"Capture screen\" device)."))
        source = f"{screen_index}:{microphone}" if microphone else f"{screen_index}:none"
        cmd += clock + ["-f", "avfoundation", "-framerate", "30", "-capture_cursor", "1",
                        "-i", source]
        if microphone:
            sounds.append("0:a:0")
        if system_audio:
            cmd += clock + ["-f", "avfoundation", "-i", f"none:{system_audio}"]
            sounds.append("1:a:0")
        if area:
            # the display is recorded in pixels, the area is in points (a
            # Retina screen has two pixels per point), so cut it in proportion
            x, y, w, h = area
            sx, sy, sw, sh = screen or (0, 0, w, h)
            crop = (f"crop=iw*{w}/{sw}:ih*{h}/{sh}:iw*{x - sx}/{sw}:ih*{y - sy}/{sh},")
    else:
        grab = ["-f", "x11grab", "-framerate", str(FPS), "-draw_mouse", "1"]
        target = display or os.environ.get("DISPLAY", ":0")
        if area:
            x, y, w, h = area
            grab += ["-video_size", f"{w}x{h}"]
            target += f"+{x},{y}"
        cmd += clock + grab + ["-i", target]
        for device in (microphone, system_audio):
            if device:
                kind, _, name = device.partition(":")
                cmd += clock + ["-f", kind, "-i", name or "default"]
                sounds.append(f"{len(sounds) + 1}:a:0")
    cmd += ["-map", "0:v:0"]
    if len(sounds) == 2:
        cmd += ["-filter_complex",
                f"[{sounds[0]}][{sounds[1]}]amix=inputs=2:duration=longest[sound]",
                "-map", "[sound]"]
    elif sounds:
        cmd += ["-map", sounds[0]]
    if sounds:
        cmd += ["-c:a", "aac", "-b:a", "128k"]
    cmd += ["-vf", crop + "crop=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p", "-r", str(FPS)]
    if Path(dest).suffix.lower() != ".mkv":    # a part being recorded (.tmp)
        encoder = encoder + ["-f", "matroska"]
    cmd += encoder + [str(dest)]
    return cmd


START_RE = re.compile(r"start:\s*([0-9]+(?:\.[0-9]+)?)")


# ---------------------------------------------------------------------------
# Reading the mouse and keyboard
# ---------------------------------------------------------------------------

class _WinPoint(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


class _WinRect(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class WindowsInput:
    """GetCursorPos and GetAsyncKeyState. Physical pixels, the same as the
    recording, because the polling thread asks for per-monitor DPI awareness."""

    VK = {0x0D: "Enter", 0x09: "Tab", 0x1B: "Esc", 0x2E: "Delete", 0x26: "Up", 0x28: "Down",
          0x25: "Left", 0x27: "Right", 0x24: "Home", 0x23: "End", 0x21: "PageUp",
          0x22: "PageDown", 0x2D: "Insert", 0x08: TYPING, 0x20: TYPING,
          0x11: "Ctrl", 0x12: "Alt", 0x10: "Shift", 0x5B: "Win", 0x5C: "Win"}
    VK.update({0x70 + n: f"F{n + 1}" for n in range(12)})
    VK.update({c: chr(c) for c in range(0x41, 0x5B)})        # A-Z
    VK.update({c: chr(c) for c in range(0x30, 0x3A)})        # 0-9
    VK.update({c: TYPING for c in list(range(0x60, 0x70)) + list(range(0xBA, 0xC1))
               + list(range(0xDB, 0xE0))})                   # keypad, punctuation
    BUTTONS = {0x01: "left", 0x02: "right", 0x04: "middle"}

    def __init__(self, keys=True):
        self.user32 = ctypes.WinDLL("user32", use_last_error=True)
        try:   # per-monitor aware v2, for this thread only
            self.user32.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
            self.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        except (AttributeError, OSError):
            pass
        self.user32.GetAsyncKeyState.restype = ctypes.c_short
        self.user32.GetAncestor.restype = ctypes.c_void_p     # a window handle
        self.keys = keys
        self.codes = list(self.BUTTONS) + (list(self.VK) if keys else [])
        for vk in self.codes:   # clear the "pressed since last time" bits
            self.user32.GetAsyncKeyState(vk)

    def screen(self):
        m = self.user32.GetSystemMetrics
        return [m(76), m(77), m(78), m(79)]     # virtual screen: all monitors

    def poll(self):
        pt = _WinPoint()
        self.user32.GetCursorPos(ctypes.byref(pt))
        down = set()
        for vk in self.codes:
            # high bit: held now; low bit: pressed since the last call
            if self.user32.GetAsyncKeyState(vk) & 0x8001:
                down.add(vk)
        buttons = {name for vk, name in self.BUTTONS.items() if vk in down}
        keys = {self.VK[vk] + ("" if self.VK[vk] != TYPING else f":{vk}")
                for vk in down if vk in self.VK}
        return pt.x, pt.y, buttons, keys

    def window_rect(self, window_id):
        """Screen rectangle of a Tk window (by winfo_id), in this thread's pixels."""
        try:
            hwnd = self.user32.GetAncestor(ctypes.c_void_p(window_id), 2)   # GA_ROOT
            r = _WinRect()
            if hwnd and self.user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(r)):
                return [r.left, r.top, r.right - r.left, r.bottom - r.top]
        except OSError:
            pass
        return None


class _CGPoint(ctypes.Structure):
    _fields_ = [("x", ctypes.c_double), ("y", ctypes.c_double)]


class _CGSize(ctypes.Structure):
    _fields_ = [("width", ctypes.c_double), ("height", ctypes.c_double)]


class _CGRect(ctypes.Structure):
    _fields_ = [("origin", _CGPoint), ("size", _CGSize)]


class MacInput:
    """Quartz event source state. Points, not pixels; the recording's size
    gives the scale."""

    KEYCODES = {36: "Enter", 76: "Enter", 48: "Tab", 53: "Esc", 117: "Delete", 126: "Up",
                125: "Down", 123: "Left", 124: "Right", 115: "Home", 119: "End",
                116: "PageUp", 121: "PageDown", 51: TYPING, 49: TYPING,
                59: "Ctrl", 62: "Ctrl", 58: "Alt", 61: "Alt", 56: "Shift", 60: "Shift",
                55: "Cmd", 54: "Cmd",
                122: "F1", 120: "F2", 99: "F3", 118: "F4", 96: "F5", 97: "F6", 98: "F7",
                100: "F8", 101: "F9", 109: "F10", 103: "F11", 111: "F12"}
    LETTERS = {0: "A", 11: "B", 8: "C", 2: "D", 14: "E", 3: "F", 5: "G", 4: "H", 34: "I",
               38: "J", 40: "K", 37: "L", 46: "M", 45: "N", 31: "O", 35: "P", 12: "Q",
               15: "R", 1: "S", 17: "T", 32: "U", 9: "V", 13: "W", 7: "X", 16: "Y", 6: "Z",
               29: "0", 18: "1", 19: "2", 20: "3", 21: "4", 23: "5", 22: "6", 26: "7",
               28: "8", 25: "9"}
    PUNCTUATION = (24, 27, 30, 33, 39, 41, 42, 43, 44, 47, 50)

    def __init__(self, keys=True):
        path = ctypes.util.find_library("ApplicationServices") or \
            "/System/Library/Frameworks/ApplicationServices.framework/ApplicationServices"
        cg = ctypes.cdll.LoadLibrary(path)
        cf = ctypes.cdll.LoadLibrary(ctypes.util.find_library("CoreFoundation") or
                                     "/System/Library/Frameworks/CoreFoundation.framework/"
                                     "CoreFoundation")
        cg.CGEventCreate.restype = ctypes.c_void_p
        cg.CGEventCreate.argtypes = [ctypes.c_void_p]
        cg.CGEventGetLocation.restype = _CGPoint
        cg.CGEventGetLocation.argtypes = [ctypes.c_void_p]
        cg.CGEventSourceButtonState.restype = ctypes.c_bool
        cg.CGEventSourceButtonState.argtypes = [ctypes.c_int32, ctypes.c_uint32]
        cg.CGEventSourceKeyState.restype = ctypes.c_bool
        cg.CGEventSourceKeyState.argtypes = [ctypes.c_int32, ctypes.c_uint16]
        cg.CGEventSourceCounterForEventType.restype = ctypes.c_uint32
        cg.CGEventSourceCounterForEventType.argtypes = [ctypes.c_int32, ctypes.c_uint32]
        cg.CGMainDisplayID.restype = ctypes.c_uint32
        cg.CGDisplayBounds.restype = _CGRect
        cg.CGDisplayBounds.argtypes = [ctypes.c_uint32]
        cf.CFRelease.argtypes = [ctypes.c_void_p]
        self.cg, self.cf = cg, cf
        names = dict(self.KEYCODES)
        names.update(self.LETTERS)
        names.update({k: TYPING for k in self.PUNCTUATION})
        self.names = names if keys else {}
        self.keys = keys
        self.counts = {}
        self.counter_changed()

    # mouse-down and key-down events counted by the system since it started
    COUNTERS = {"left": 1, "right": 3, "middle": 25, "key": 10}

    def counter_changed(self):
        """Names of the counters that went up since the last call."""
        up = set()
        for name, kind in self.COUNTERS.items():
            n = self.cg.CGEventSourceCounterForEventType(1, kind)
            if name in self.counts and n != self.counts[name]:
                up.add(name)
            self.counts[name] = n
        return up

    def screen(self):
        r = self.cg.CGDisplayBounds(self.cg.CGMainDisplayID())
        return [r.origin.x, r.origin.y, r.size.width, r.size.height]

    def poll(self):
        ev = self.cg.CGEventCreate(None)
        if not ev:      # CFRelease(NULL) would crash the app
            raise RecorderError("The mouse position could not be read.")
        p = self.cg.CGEventGetLocation(ev)
        self.cf.CFRelease(ev)
        state = 1   # kCGEventSourceStateHIDSystemState
        buttons = {name for n, name in ((0, "left"), (1, "right"), (2, "middle"))
                   if self.cg.CGEventSourceButtonState(state, n)}
        keys = set()
        for code, name in self.names.items():
            if self.cg.CGEventSourceKeyState(state, code):
                keys.add(name + ("" if name != TYPING else f":{code}"))
        # a click or key press that started and ended between two checks
        up = self.counter_changed()
        buttons |= {b for b in ("left", "right", "middle") if b in up}
        if self.keys and "key" in up and not keys:
            keys.add(TYPING + ":tap")
        return p.x, p.y, buttons, keys

    def window_rect(self, window_id):
        return None


class X11Input:
    """XQueryPointer and XQueryKeymap on the X display."""

    KEYSYMS = {"Return": "Enter", "KP_Enter": "Enter", "Tab": "Tab", "ISO_Left_Tab": "Tab",
               "Escape": "Esc", "Delete": "Delete", "Up": "Up", "Down": "Down", "Left": "Left",
               "Right": "Right", "Home": "Home", "End": "End", "Prior": "PageUp",
               "Next": "PageDown", "Insert": "Insert", "BackSpace": TYPING, "space": TYPING,
               "Control_L": "Ctrl", "Control_R": "Ctrl", "Alt_L": "Alt", "Alt_R": "Alt",
               "Shift_L": "Shift", "Shift_R": "Shift", "Super_L": "Win", "Super_R": "Win"}

    def __init__(self, keys=True, display=None):
        x = load_library("X11", "libX11.so.6")
        if x is None:
            raise RecorderError("The X11 library (libX11) was not found.")
        x.XOpenDisplay.restype = ctypes.c_void_p
        x.XOpenDisplay.argtypes = [ctypes.c_char_p]
        x.XDefaultRootWindow.restype = ctypes.c_ulong
        x.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
        x.XDefaultScreen.argtypes = [ctypes.c_void_p]
        x.XDisplayWidth.argtypes = [ctypes.c_void_p, ctypes.c_int]
        x.XDisplayHeight.argtypes = [ctypes.c_void_p, ctypes.c_int]
        x.XQueryPointer.argtypes = [ctypes.c_void_p, ctypes.c_ulong] + \
            [ctypes.POINTER(ctypes.c_ulong)] * 2 + [ctypes.POINTER(ctypes.c_int)] * 4 + \
            [ctypes.POINTER(ctypes.c_uint)]
        x.XQueryKeymap.argtypes = [ctypes.c_void_p, ctypes.c_char_p]
        x.XkbKeycodeToKeysym.restype = ctypes.c_ulong
        x.XkbKeycodeToKeysym.argtypes = [ctypes.c_void_p, ctypes.c_ubyte, ctypes.c_int,
                                         ctypes.c_int]
        x.XKeysymToString.restype = ctypes.c_char_p
        x.XKeysymToString.argtypes = [ctypes.c_ulong]
        x.XCloseDisplay.argtypes = [ctypes.c_void_p]
        name = (display or os.environ.get("DISPLAY") or "").encode() or None
        self.x = x
        self.dpy = x.XOpenDisplay(name)
        if not self.dpy:
            raise RecorderError("Could not open the X display "
                                f"{(display or os.environ.get('DISPLAY') or '')!r}.")
        self.root = x.XDefaultRootWindow(self.dpy)
        self.names = {}
        if keys:
            for code in range(8, 256):
                sym = x.XkbKeycodeToKeysym(self.dpy, code, 0, 0)
                text = x.XKeysymToString(sym) if sym else None
                if not text:
                    continue
                text = text.decode("ascii", "replace")
                if text in self.KEYSYMS:
                    self.names[code] = self.KEYSYMS[text]
                elif re.fullmatch(r"F([1-9]|1[0-2])", text):
                    self.names[code] = text
                elif re.fullmatch(r"[a-zA-Z0-9]", text):
                    self.names[code] = text.upper()
                elif len(text) > 1 and text.isalpha() and text.islower() or \
                        text.startswith("KP_"):
                    self.names[code] = TYPING      # punctuation names: comma, period...

    def screen(self):
        s = self.x.XDefaultScreen(self.dpy)
        return [0, 0, self.x.XDisplayWidth(self.dpy, s), self.x.XDisplayHeight(self.dpy, s)]

    def poll(self):
        root, child = ctypes.c_ulong(), ctypes.c_ulong()
        rx, ry, wx, wy = (ctypes.c_int() for _ in range(4))
        mask = ctypes.c_uint()
        self.x.XQueryPointer(self.dpy, self.root, ctypes.byref(root), ctypes.byref(child),
                             ctypes.byref(rx), ctypes.byref(ry), ctypes.byref(wx),
                             ctypes.byref(wy), ctypes.byref(mask))
        m = mask.value
        buttons = {name for bit, name in ((8, "left"), (9, "middle"), (10, "right"))
                   if m & (1 << bit)}
        keys = set()
        if self.names:
            buf = ctypes.create_string_buffer(32)
            self.x.XQueryKeymap(self.dpy, buf)
            raw = buf.raw
            for code, name in self.names.items():
                if raw[code >> 3] & (1 << (code & 7)):
                    keys.add(name + ("" if name != TYPING else f":{code}"))
        return rx.value, ry.value, buttons, keys

    def window_rect(self, window_id):
        return None

    def close(self):
        if self.dpy:
            self.x.XCloseDisplay(self.dpy)
            self.dpy = None


class _Range8(ctypes.Structure):
    _fields_ = [("first", ctypes.c_ubyte), ("last", ctypes.c_ubyte)]


class _Range16(ctypes.Structure):
    _fields_ = [("first", ctypes.c_ushort), ("last", ctypes.c_ushort)]


class _ExtRange(ctypes.Structure):
    _fields_ = [("ext_major", _Range8), ("ext_minor", _Range16)]


class _RecordRange(ctypes.Structure):
    _fields_ = [("core_requests", _Range8), ("core_replies", _Range8),
                ("ext_requests", _ExtRange), ("ext_replies", _ExtRange),
                ("delivered_events", _Range8), ("device_events", _Range8),
                ("errors", _Range8), ("client_started", ctypes.c_int),
                ("client_died", ctypes.c_int)]


class _InterceptData(ctypes.Structure):
    _fields_ = [("id_base", ctypes.c_ulong), ("server_time", ctypes.c_ulong),
                ("client_seq", ctypes.c_ulong), ("category", ctypes.c_int),
                ("client_swapped", ctypes.c_int), ("data", ctypes.POINTER(ctypes.c_ubyte)),
                ("data_len", ctypes.c_ulong)]


_INTERCEPT = ctypes.CFUNCTYPE(None, ctypes.c_void_p, ctypes.POINTER(_InterceptData))


class X11RecordInput(X11Input):
    """Every click and key from the X RECORD extension (as screen recorders
    and accessibility tools do), so short clicks are never missed."""

    BUTTONS = {1: "left", 2: "middle", 3: "right"}

    def __init__(self, keys=True, display=None):
        super().__init__(keys, display)
        xt = load_library("Xtst", "libXtst.so.6")
        if xt is None:
            raise RecorderError("libXtst was not found.")
        xt.XRecordQueryVersion.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_int),
                                           ctypes.POINTER(ctypes.c_int)]
        xt.XRecordAllocRange.restype = ctypes.POINTER(_RecordRange)
        xt.XRecordCreateContext.restype = ctypes.c_ulong
        xt.XRecordCreateContext.argtypes = [
            ctypes.c_void_p, ctypes.c_int, ctypes.POINTER(ctypes.c_ulong), ctypes.c_int,
            ctypes.POINTER(ctypes.POINTER(_RecordRange)), ctypes.c_int]
        xt.XRecordEnableContext.argtypes = [ctypes.c_void_p, ctypes.c_ulong, _INTERCEPT,
                                            ctypes.c_void_p]
        xt.XRecordDisableContext.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        xt.XRecordFreeContext.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        xt.XRecordFreeData.argtypes = [ctypes.POINTER(_InterceptData)]
        self.x.XFlush.argtypes = [ctypes.c_void_p]
        self.x.XSync.argtypes = [ctypes.c_void_p, ctypes.c_int]
        self.xt = xt
        major, minor = ctypes.c_int(), ctypes.c_int()
        if not xt.XRecordQueryVersion(self.dpy, ctypes.byref(major), ctypes.byref(minor)):
            raise RecorderError("The X server has no RECORD extension.")
        name = (display or os.environ.get("DISPLAY") or "").encode() or None
        self.data_dpy = self.x.XOpenDisplay(name)
        if not self.data_dpy:
            raise RecorderError("Could not open a second connection to the X display.")
        rng = xt.XRecordAllocRange()
        rng.contents.device_events.first = 2      # KeyPress
        rng.contents.device_events.last = 6       # MotionNotify
        clients = ctypes.c_ulong(3)               # XRecordAllClients
        self.ctx = xt.XRecordCreateContext(self.dpy, 0, ctypes.byref(clients), 1,
                                           ctypes.byref(rng), 1)
        self.x.XSync(self.dpy, 0)
        if not self.ctx:
            raise RecorderError("Could not start listening for clicks.")
        self.buttons, self.held, self.pos = set(), set(), (0, 0)

    def run(self, feed, stop):
        """Report every click and key to feed(t, x, y, buttons, keys) until
        stop() is called from another thread."""
        def on_data(_closure, data):
            try:
                d = data.contents
                if d.category == 0 and d.data_len >= 8:      # XRecordFromServer, 32 bytes
                    raw = ctypes.string_at(d.data, 32)
                    kind, detail = raw[0] & 0x7F, raw[1]
                    x = int.from_bytes(raw[20:22], sys.byteorder, signed=True)
                    y = int.from_bytes(raw[22:24], sys.byteorder, signed=True)
                    self.pos = (x, y)
                    changed = True
                    if kind in (4, 5) and detail in self.BUTTONS:
                        (self.buttons.add if kind == 4 else self.buttons.discard)(
                            self.BUTTONS[detail])
                    elif kind in (2, 3) and detail in self.names:
                        name = self.names[detail]
                        name += "" if name != TYPING else f":{detail}"
                        (self.held.add if kind == 2 else self.held.discard)(name)
                    else:
                        changed = False
                    if changed:
                        feed(time.time(), x, y, set(self.buttons), set(self.held))
            finally:
                self.xt.XRecordFreeData(data)
        self._callback = _INTERCEPT(on_data)     # keep a reference while enabled
        self.xt.XRecordEnableContext(self.data_dpy, self.ctx, self._callback, None)

    def stop(self):
        self.xt.XRecordDisableContext(self.dpy, self.ctx)
        self.x.XFlush(self.dpy)

    def close(self):
        try:
            self.xt.XRecordFreeContext(self.dpy, self.ctx)
        except OSError:
            pass
        if self.data_dpy:
            self.x.XCloseDisplay(self.data_dpy)
            self.data_dpy = None
        super().close()


def open_input(keys=True, display=None):
    plat = platform_name()
    if plat == "windows":
        return WindowsInput(keys)
    if plat == "macos":
        return MacInput(keys)
    try:
        return X11RecordInput(keys, display)
    except (RecorderError, OSError, AttributeError):
        return X11Input(keys, display)


# ---------------------------------------------------------------------------
# Turning samples into actions
# ---------------------------------------------------------------------------

def _inside(rect, x, y):
    return rect is not None and rect[0] <= x < rect[0] + rect[2] and \
        rect[1] <= y < rect[1] + rect[3]


class EventLog:
    """Turns mouse and keyboard samples into actions: clicks (and
    double-clicks), drags, named keys, shortcuts, and typing. Times are
    whatever clock the caller uses (seconds)."""

    def __init__(self, option_types=None):
        self.events = []
        # On a Mac, Option with a key types a character (Option+2 is a
        # trademark sign), so it is typing, not a shortcut
        self.option_types = sys.platform == "darwin" if option_types is None else option_types
        self.buttons = set()
        self.keys = set()
        self.press = {}          # button -> (t, x, y)
        self.ignore = None       # screen rectangle whose clicks are dropped

    def feed(self, t, x, y, buttons, keys):
        for b in sorted(buttons - self.buttons):
            self.press[b] = (t, x, y)
        for b in sorted(self.buttons - buttons):
            if b in self.press:
                self._release(b, self.press.pop(b), x, y)
        held = {k for k in keys if k in MODIFIERS}
        for k in sorted(keys - self.keys):
            if k not in MODIFIERS:
                self._key(t, k, held)
        self.buttons, self.keys = set(buttons), set(keys)

    def _release(self, button, press, x, y):
        t, px, py = press
        if _inside(self.ignore, px, py):
            return
        if max(abs(x - px), abs(y - py)) >= DRAG_DIST:
            self.events.append({"t": t, "type": "drag", "button": button,
                                "x": px, "y": py, "x2": x, "y2": y})
            return
        last = self.events[-1] if self.events else None
        if last and last["type"] == "click" and last["button"] == button and \
                t - last.get("t_last", last["t"]) <= DOUBLE_CLICK_TIME and \
                max(abs(px - last["x"]), abs(py - last["y"])) <= DOUBLE_CLICK_DIST:
            last["count"] = last.get("count", 1) + 1
            last["t_last"] = t
            return
        self.events.append({"t": t, "type": "click", "button": button, "x": px, "y": py,
                            "count": 1})

    def _key(self, t, key, held):
        last = self.events[-1] if self.events else None
        mods = [m for m in MODIFIERS if m in held]
        types_char = key.startswith(TYPING) or (len(key) == 1 and key.isalnum())
        # AltGr (seen as Ctrl+Alt) or a Mac's Option, with or without Shift,
        # types a character: count it as typing so the character is never kept
        altgr = {"Ctrl", "Alt"} <= set(mods) or (self.option_types and "Alt" in mods)
        if types_char and altgr and set(mods) <= {"Ctrl", "Alt", "Shift"}:
            mods = []
        if any(m != "Shift" for m in mods):
            name = key if not key.startswith(TYPING) else None
            if name:
                self.events.append({"t": t, "type": "shortcut", "keys": "+".join(mods + [name])})
            return
        if types_char:
            if last and last["type"] == "typing" and t - last["t_last"] <= TYPING_GAP:
                last["count"] += 1
                last["t_last"] = t
            else:
                self.events.append({"t": t, "type": "typing", "count": 1, "t_last": t})
            return
        if key in NAMED_KEYS:
            name = ("Shift+" + key) if "Shift" in mods else key
            if last and last["type"] == "key" and last["key"] == name and \
                    t - last["t_last"] <= REPEAT_GAP:
                last["count"] += 1
                last["t_last"] = t
            else:
                self.events.append({"t": t, "type": "key", "key": name, "count": 1,
                                    "t_last": t})

    def result(self, offset=0.0, until=None, parts=None):
        """Events with times moved into the recording (t - offset), without
        the ones after `until` (the click on Stop). With parts, a list of
        (start, end) clock times of the pieces joined into one video, an
        event's time is its place in the joined video, and events between
        the parts (on a secure desktop) are left out."""
        out = []
        for e in self.events:
            if until is not None and e["t"] > until:
                continue
            t = e["t"] - offset
            if parts:
                t, before = None, 0.0
                for start, end in parts:
                    if start <= e["t"] <= end:
                        t = before + e["t"] - start
                        break
                    before += end - start
                if t is None:
                    continue
            e = {k: v for k, v in e.items() if k != "t_last"}
            e["t"] = round(t, 3)
            if e["t"] >= 0:
                out.append(e)
        return out


# ---------------------------------------------------------------------------
# Recording
# ---------------------------------------------------------------------------

class Recorder:
    """Records the screen into dest until stop() or cancel(). Runs FFmpeg
    and an input-polling thread; safe to drive from a GUI thread."""

    def __init__(self, ffmpeg, dest, microphone=None, keys=True, display=None,
                 log=None, area=None, system_audio=None, mode=None):
        self.ffmpeg = ffmpeg
        self.dest = Path(dest)
        self.microphone = microphone
        self.system_audio = system_audio
        self.area = list(area) if area else None    # [x, y, w, h], or the whole screen
        self.mode = mode or ("area" if area else "screen")
        self.keys = keys and not keys_disabled_by_policy()
        self.display = display
        self.log = log
        self.proc = None
        self.started_wall = None      # wall clock time of the recording's first frame
        self.stderr_tail = []
        self.events = EventLog()
        self.screen = None
        self.ignore_window = None     # (Tk window id, fallback rect) of our own window
        self._stop = threading.Event()
        self._poll_error = None
        self._threads = []
        self.parts = []               # finished parts: path, start, end, size
        self.part_path = self.dest    # the part being recorded now
        self.paused_since = None      # clock time the secure desktop stopped FFmpeg
        self._cmd = None
        self._reader = None
        self._capture_lost = None     # clock time FFmpeg said it lost the screen
        self._size = None             # the screen size FFmpeg is recording
        self._last_try = 0.0

    # -- control

    def start(self):
        reason = unsupported_reason()
        if reason:
            raise RecorderError(reason)
        if not self.ffmpeg:
            raise RecorderError(N_("FFmpeg was not found."))
        self.dest.parent.mkdir(parents=True, exist_ok=True)
        screen_index = None
        if platform_name() == "macos":
            video, _ = list_avfoundation(self.ffmpeg)
            screen_index = next((i for i, n in sorted(video.items())
                                 if n.lower().startswith("capture screen")), None)
        full = None
        if self.area:
            full = self._full_screen()
            self.area = fit_area(self.area, full)
        self._cmd = (pick_encoder(self.ffmpeg), screen_index, full)
        poll = threading.Thread(target=self._poll, daemon=True)
        self._threads.append(poll)
        poll.start()
        try:
            self._launch()
        except OSError as exc:
            self._finish(2)   # stop reading clicks and keys again
            raise RecorderError(N_("FFmpeg could not be started: {error}"), error=exc) from exc

    def _full_screen(self):
        """The whole screen's rectangle, in the units of clicks."""
        try:
            source = open_input(False, self.display)
        except Exception:
            return None
        try:
            return list(source.screen())
        finally:
            close = getattr(source, "close", None)
            if close:
                close()

    def _launch(self):
        """Start FFmpeg recording into self.part_path."""
        encoder, screen_index, full = self._cmd
        cmd = command(self.ffmpeg, self.part_path, encoder, self.microphone,
                      self.display, screen_index, area=self.area,
                      system_audio=self.system_audio, screen=full)
        self.started_wall = None
        self._capture_lost = None
        self._size = None
        self._last_try = time.time()
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.PIPE, creationflags=NO_WINDOW)
        self._reader = threading.Thread(target=self._read_stderr, args=(self.proc,),
                                        daemon=True)
        self._threads.append(self._reader)
        self._reader.start()

    def running(self):
        return self.proc is not None and self.proc.poll() is None

    def recording(self):
        """True once the first frame is in (paused on a secure desktop or not)."""
        return bool(self.parts) or (self.started_wall is not None and self.running())

    def elapsed(self):
        done = sum(p["end"] - p["start"] for p in self.parts)
        if self.started_wall is not None and self.running():
            done += max(0.0, time.time() - self.started_wall)
        return done

    def _part_ok(self):
        return self.started_wall is not None and self.part_path.is_file() and \
            self.part_path.stat().st_size > 0

    def _next_part_path(self):
        return self.dest.with_name(f"{self.dest.stem}.part{len(self.parts) + 1}.tmp")

    def keep_going(self):
        """Call about every quarter second while recording. Returns
        "starting", "recording", or "paused" (the secure desktop is showing:
        an administrator prompt or the lock screen). Raises RecorderError
        when FFmpeg stopped for any other reason."""
        if self.running():
            if self.started_wall is None:
                return "paused" if self.paused_since else "starting"
            self.paused_since = None
            return "recording"
        if self._reader is not None:
            self._reader.join(1)    # the last lines say why FFmpeg stopped
        try:
            self.proc.stdin.close()
        except (AttributeError, OSError):
            pass
        now = time.time()
        lost = self._capture_lost is not None
        if self._part_ok():
            self.parts.append({"path": self.part_path, "start": self.started_wall,
                               "end": self._capture_lost or now, "size": self._size})
            self.started_wall = None
            if not lost:
                raise RecorderError(N_("The recording stopped by itself. FFmpeg said:\n{output}"),
                                    output=self.error_text())
            self.part_path = self._next_part_path()
        elif not lost:
            raise RecorderError(N_("The recording stopped by itself. FFmpeg said:\n{output}"),
                                output=self.error_text())
        else:
            _unlink(self.part_path if self.part_path != self.dest else None)
        if self.paused_since is None:
            self.paused_since = now
            if self.log:
                self.log.info("Recording paused: Windows is showing a secure desktop "
                              "(an administrator prompt or the lock screen)")
        if now - self._last_try >= RETRY_SECONDS and not self._stop.is_set():
            try:
                self._launch()
            except OSError as exc:
                raise RecorderError(N_("FFmpeg could not be started again: {error}"),
                                    error=exc) from exc
        return "paused"

    def set_ignore_window(self, window_id, rect=None):
        """Clicks on this window (the recorder's own controls) are dropped.
        rect is its screen rectangle as Tk sees it; on Windows the window's
        own rectangle is looked up, since Tk and the recording can count
        pixels differently on high-DPI screens."""
        self.ignore_window = (window_id, rect)
        if rect is not None:
            self.events.ignore = rect

    def stop(self, timeout=20):
        """Finish the recording and write the events file. Returns the video
        path. Raises RecorderError when FFmpeg failed."""
        stopped_at = time.time()
        self._finish(timeout)
        if self._part_ok():
            self.parts.append({"path": self.part_path, "start": self.started_wall,
                               "end": stopped_at, "size": self._size})
        elif self.part_path != self.dest:
            _unlink(self.part_path)     # a try that never got past the secure desktop
        if not self.parts:
            if not self.dest.is_file() or self.dest.stat().st_size == 0:
                raise RecorderError(N_("The recording could not be made. FFmpeg said:\n{output}"),
                                    output=self.error_text())
            raise RecorderError(N_("FFmpeg did not report when the recording started, so "
                                   "clicks cannot be placed in it. FFmpeg said:\n{output}"),
                                output=self.error_text())
        # Parts of the same screen size become one video; a part after the
        # screen size changed starts a video of its own
        groups = []
        for part in self.parts:
            if groups and groups[-1][-1]["size"] == part["size"]:
                groups[-1].append(part)
            else:
                groups.append([part])
        for n, group in enumerate(groups):
            out = self.dest if n == 0 else \
                self.dest.with_name(f"{self.dest.stem} (part {n + 1}){self.dest.suffix}")
            self._join(group, out)
            spans = [(p["start"], p["end"]) for p in group]
            self._write_events(out, self.events.result(until=stopped_at - 0.4, parts=spans),
                               pauses=len(group) - 1)
        self.pauses = len(self.parts) - 1
        return self.dest

    def _join(self, group, out):
        """Make one video at out from the parts in group."""
        if len(group) == 1:
            if group[0]["path"] != out:
                os.replace(group[0]["path"], out)
            return
        if group[0]["path"] == out:     # the first part is already named like the result
            first = out.with_name(f"{out.stem}.part0.tmp")
            os.replace(out, first)
            group[0]["path"] = first
        listing = out.with_name(f"{out.stem}.parts.txt")
        listing.write_text("".join("file '{}'\n".format(str(p["path"]).replace("'", "'\\''"))
                                   for p in group), encoding="utf-8")
        res = _run([self.ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-f", "concat",
                    "-safe", "0", "-i", str(listing), "-c", "copy", "-f", "matroska", str(out)])
        _unlink(listing)
        if res.returncode != 0 or not out.is_file():
            raise RecorderError(N_("The parts of the recording could not be joined. "
                                   "FFmpeg said:\n{output}"),
                                output=(res.stderr or "").strip()[-500:])
        for p in group:
            _unlink(p["path"])

    def _write_events(self, video, events, pauses=0):
        if self.area:   # a click outside the recorded area is not in the video
            events = [e for e in events if "x" not in e or _inside(self.area, e["x"], e["y"])]
        data = {"format": EVENTS_FORMAT, "platform": platform_name(),
                "screen": self.area or self.screen, "events": events,
                "mode": self.mode,
                "keys": bool(self.keys), "recorded": time.strftime("%Y-%m-%d %H:%M:%S")}
        if pauses:
            data["paused"] = pauses
        if self._poll_error:
            data["input_error"] = self._poll_error
        tmp = events_path(video).with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        os.replace(tmp, events_path(video))

    def cancel(self):
        self._finish(10)
        for p in [self.dest, events_path(self.dest), self.part_path] + \
                [part["path"] for part in self.parts]:
            _unlink(p)

    def _finish(self, timeout):
        self._stop.set()
        source = getattr(self, "_source", None)
        if source is not None:
            try:
                source.stop()
            except Exception:
                pass
        if self.proc is not None and self.proc.poll() is None:
            try:
                self.proc.stdin.write(b"q")
                self.proc.stdin.flush()
                self.proc.stdin.close()
            except OSError:
                pass
            try:
                self.proc.wait(timeout)
            except subprocess.TimeoutExpired:
                self.proc.terminate()
                try:
                    self.proc.wait(5)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
        for t in self._threads:
            t.join(2)

    def error_text(self):
        """FFmpeg's last lines, without the encoder statistics it prints when
        it finishes (they say nothing about why it stopped)."""
        lines = [ln for ln in self.stderr_tail if ln.strip() and not STATS_RE.search(ln)]
        return "\n".join(lines[-12:]) or "(no output)"

    # -- threads

    def _read_stderr(self, proc):
        input_seen = False
        for raw in iter(proc.stderr.readline, b""):
            line = raw.decode("utf-8", "replace").rstrip()
            self.stderr_tail = (self.stderr_tail + [line])[-60:]
            if CAPTURE_LOST_RE.search(line) and self._capture_lost is None:
                self._capture_lost = time.time()
            if line.startswith("Input #0"):
                input_seen = True
            elif input_seen and self._size is None and SIZE_RE.search(line):
                m = SIZE_RE.search(line)
                self._size = (int(m.group(1)), int(m.group(2)))
            if input_seen and self.started_wall is None:
                m = START_RE.search(line)
                if m:
                    start = float(m.group(1))
                    # the wall clock, as asked for; anything else means a
                    # device ignored the option, so use the time it opened
                    self.started_wall = start if abs(start - time.time()) < 30 \
                        else time.time()
            if self.started_wall is None and line.startswith("Press [q]"):
                self.started_wall = time.time()
        proc.stderr.close()

    def _poll(self):
        try:
            source = open_input(self.keys, self.display)
        except Exception as exc:     # recording still works without input
            self._poll_error = f"Clicks and keys could not be read: {exc}"
            if self.log:
                self.log.warning(self._poll_error)
            return
        try:
            self.screen = list(self.area or source.screen())
            if hasattr(source, "run"):      # reports events as they happen
                self._source = source
                if self._stop.is_set():
                    return
                source.run(self.events.feed, self._stop)
                return
            period = 1.0 / POLL_HZ
            n = 0
            while not self._stop.is_set():
                if n % 30 == 0 and self.ignore_window:
                    wid, rect = self.ignore_window
                    self.events.ignore = (source.window_rect(wid) if wid else None) or rect
                n += 1
                x, y, buttons, keys = source.poll()
                self.events.feed(time.time(), x, y, buttons, keys)
                time.sleep(period)
        except Exception as exc:
            self._poll_error = f"Reading clicks and keys stopped: {exc}"
            if self.log:
                self.log.warning(self._poll_error)
        finally:
            close = getattr(source, "close", None)
            if close:
                close()


def _unlink(path):
    if path is None:
        return
    try:
        Path(path).unlink()
    except OSError:
        pass


def hide_from_capture(window_id):
    """Leave a window (by Tk winfo_id) out of screen captures, so the
    recorder's own controls are not in the recording. Windows 10 2004 and
    later only; returns True when it worked."""
    if platform_name() != "windows":
        return False
    try:
        user32 = ctypes.WinDLL("user32")
        user32.GetAncestor.restype = ctypes.c_void_p
        hwnd = user32.GetAncestor(ctypes.c_void_p(window_id), 2)     # GA_ROOT
        return bool(hwnd and user32.SetWindowDisplayAffinity(ctypes.c_void_p(hwnd), 0x11))
    except (AttributeError, OSError):
        return False


def screen_rect():
    """The whole screen's rectangle in the units of clicks, without the
    per-monitor DPI change the polling thread makes (safe to call from the
    GUI thread). None when it cannot be found."""
    if platform_name() == "windows":
        try:
            m = ctypes.WinDLL("user32").GetSystemMetrics
            return [m(76), m(77), m(78), m(79)]
        except (AttributeError, OSError):
            return None
    return None     # macOS and X11: Tk's screen size matches


def window_at(x, y, display=None):
    """The rectangle [x, y, width, height] of the top-level window at a
    screen point, in the units of clicks; None when unknown (and always on
    macOS). Used to record one window."""
    plat = platform_name()
    if plat == "windows":
        return _windows_window_at(x, y)
    if plat == "linux":
        return _x11_window_at(x, y, display)
    return None


def _windows_window_at(x, y):
    try:
        user32 = ctypes.WinDLL("user32")
        user32.WindowFromPoint.restype = ctypes.c_void_p
        user32.WindowFromPoint.argtypes = [_WinPoint]
        user32.GetAncestor.restype = ctypes.c_void_p
        hwnd = user32.WindowFromPoint(_WinPoint(int(x), int(y)))
        hwnd = hwnd and user32.GetAncestor(ctypes.c_void_p(hwnd), 2)   # GA_ROOT
        if not hwnd:
            return None
        r = _WinRect()
        try:    # the visible frame, without the invisible resize borders
            ok = ctypes.WinDLL("dwmapi").DwmGetWindowAttribute(
                ctypes.c_void_p(hwnd), 9, ctypes.byref(r), ctypes.sizeof(r)) == 0
        except (AttributeError, OSError):
            ok = False
        if not ok and not user32.GetWindowRect(ctypes.c_void_p(hwnd), ctypes.byref(r)):
            return None
        return [r.left, r.top, r.right - r.left, r.bottom - r.top]
    except (AttributeError, OSError):
        return None


def _x11_window_at(x, y, display=None):
    xl = load_library("X11", "libX11.so.6")
    if xl is None:
        return None
    xl.XOpenDisplay.restype = ctypes.c_void_p
    xl.XOpenDisplay.argtypes = [ctypes.c_char_p]
    xl.XDefaultRootWindow.restype = ctypes.c_ulong
    xl.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
    xl.XTranslateCoordinates.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong,
                                         ctypes.c_int, ctypes.c_int,
                                         ctypes.POINTER(ctypes.c_int),
                                         ctypes.POINTER(ctypes.c_int),
                                         ctypes.POINTER(ctypes.c_ulong)]
    xl.XGetGeometry.argtypes = [ctypes.c_void_p, ctypes.c_ulong,
                                ctypes.POINTER(ctypes.c_ulong)] + \
        [ctypes.POINTER(ctypes.c_int)] * 2 + [ctypes.POINTER(ctypes.c_uint)] * 4
    xl.XCloseDisplay.argtypes = [ctypes.c_void_p]
    name = (display or os.environ.get("DISPLAY") or "").encode() or None
    dpy = xl.XOpenDisplay(name)
    if not dpy:
        return None
    try:
        root = xl.XDefaultRootWindow(dpy)
        dx, dy, child = ctypes.c_int(), ctypes.c_int(), ctypes.c_ulong()
        xl.XTranslateCoordinates(dpy, root, root, int(x), int(y), ctypes.byref(dx),
                                 ctypes.byref(dy), ctypes.byref(child))
        if not child.value:
            return None     # the desktop itself
        groot = ctypes.c_ulong()
        wx, wy = ctypes.c_int(), ctypes.c_int()
        w, h, border, depth = (ctypes.c_uint() for _ in range(4))
        if not xl.XGetGeometry(dpy, child, ctypes.byref(groot), ctypes.byref(wx),
                               ctypes.byref(wy), ctypes.byref(w), ctypes.byref(h),
                               ctypes.byref(border), ctypes.byref(depth)):
            return None
        return [wx.value, wy.value, w.value + 2 * border.value, h.value + 2 * border.value]
    finally:
        xl.XCloseDisplay(dpy)


def load_events(video):
    """The events file of a recording, or None."""
    try:
        data = json.loads(events_path(video).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or not isinstance(data.get("events"), list):
        return None
    return data
