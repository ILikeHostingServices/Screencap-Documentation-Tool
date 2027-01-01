#!/usr/bin/env python3
#
# test_gui_everything.py
# 2027-01-01
# Version: v1.0.0
#
# PURPOSE:
# Presses every menu entry, button, check box, choice, and link in every
# window of the real GUI, with recordings and archives there and with none,
# and fails on any error (test 1 of docs/TESTING.md). It checks that nothing
# breaks, not what each control does: test_gui.py does that. Anything that
# would leave the test (a browser, another program, a download, an install,
# a screen recording, a restart) is replaced by a stand-in, and every
# question is answered Yes. Skipped when Tkinter or a display is not
# available (on Linux CI it runs under xvfb-run).

import gc
import os
import shutil
import tempfile
import threading
import time
import traceback
import unittest
from importlib.machinery import SourceFileLoader
from pathlib import Path
from unittest import mock

from helpers import FFMPEG, FFPROBE, ROOT, make_video

try:
    import tkinter as tk
    from tkinter import colorchooser, filedialog, messagebox, simpledialog, ttk
except ImportError:   # Python without Tcl/Tk
    tk = None

HAS_DISPLAY = os.name == "nt" or bool(os.environ.get("DISPLAY")) or os.uname().sysname == "Darwin"

BUTTONS = ("TButton", "Button", "TCheckbutton", "Checkbutton", "TRadiobutton", "Radiobutton",
           "TMenubutton", "Menubutton")
LAST = ("Close", "Cancel", "Exit", "Remind Me Later", "Skip This Version", "Start Recording")


@unittest.skipUnless(tk and HAS_DISPLAY and FFMPEG and FFPROBE,
                     "needs Tkinter, a display, and FFmpeg")
class EverythingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="screencap_all_"))
        (cls.tmp / "recordings").mkdir()
        make_video(cls.tmp / "recordings" / "Demo.mp4")
        cls.saved_env = {k: os.environ.get(k) for k in ("APPDATA", "XDG_CONFIG_HOME",
                                                       "SCREENCAP_NO_UPDATE_CHECK")}
        os.environ["APPDATA"] = os.environ["XDG_CONFIG_HOME"] = str(cls.tmp / "profile")
        os.environ["SCREENCAP_NO_UPDATE_CHECK"] = "1"
        cls.gui = SourceFileLoader("screencap_gui", str(ROOT / "screencap_gui.pyw")).load_module()

    @classmethod
    def tearDownClass(cls):
        for k, v in cls.saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def stand_in(self, owner, name, result=None):
        patcher = mock.patch.object(owner, name, lambda *a, **k: result)
        patcher.start()
        self.addCleanup(patcher.stop)

    def setUp(self):
        import gui_help
        import gui_recorder
        import i18n
        import toolsetup
        import updates
        work = Path(tempfile.mkdtemp(dir=self.tmp))
        self.source, self.output = work / "source", work / "output"
        self.source.mkdir()
        os.environ["APPDATA"] = os.environ["XDG_CONFIG_HOME"] = str(work / "profile")
        # The app works out its settings folder when it is loaded: point it at
        # this test's own, so nothing reaches the real user profile
        folder = work / "profile" / "settings"
        folder.mkdir(parents=True)
        for name, value in (("SETTINGS_DIR", folder), ("SETTINGS_FILE", folder / "gui.json")):
            patcher = mock.patch.object(self.gui, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        # Choosing a language is pressed too: it must not carry over
        self.addCleanup(i18n.set_language, "en")
        for name in ("askyesno", "askyesnocancel", "askokcancel", "askretrycancel"):
            self.stand_in(messagebox, name, True)
        for name in ("showinfo", "showwarning", "showerror"):
            self.stand_in(messagebox, name)
        for name in ("askdirectory", "askopenfilename", "asksaveasfilename"):
            self.stand_in(filedialog, name, "")          # the file window is cancelled
        self.stand_in(simpledialog, "askstring", "Test")
        self.stand_in(colorchooser, "askcolor", (None, None))
        self.stand_in(i18n, "system_language", "en")
        self.stand_in(gui_help.webbrowser, "open", True)
        self.stand_in(gui_recorder.RecordingSession, "begin")
        self.stand_in(toolsetup, "run", (0, ""))
        stop = mock.patch.object(updates, "download_installer",
                                 side_effect=updates.UpdateError("stopped by the test"))
        stop.start()
        self.addCleanup(stop.stop)
        self.stand_in(updates, "start_installer")
        self.stand_in(updates, "check_latest",
                      {"version": "99.0.0", "published": "2027-01-01", "notes": "Fixed things.",
                       "url": "https://example.invalid/release", "assets": {}})
        self.stand_in(self.gui.App, "restart")
        real_close = self.gui.App.on_close
        self.stand_in(self.gui.App, "on_close")          # File > Exit is pressed too
        self.stand_in(self.gui.App, "close_for_update")

        self.errors = []
        self.pressed = []
        self.current = "starting"
        old_hook = threading.excepthook
        threading.excepthook = lambda a: self.note(a.exc_type, a.exc_value, a.exc_traceback)
        self.addCleanup(setattr, threading, "excepthook", old_hook)
        self.root = tk.Tk()
        self.app = self.gui.App(self.root)
        # After the app, which installs its own handler: errors must fail the test
        self.root.report_callback_exception = self.note
        self.app.open_path = lambda path: None
        self.close_app = lambda: real_close(self.app, ask=False)

    def tearDown(self):
        self.app.editor.dirty = False
        try:
            self.close_app()
        except tk.TclError:
            pass
        self.app = self.root = self.close_app = None
        gc.collect()

    def note(self, kind, value, tb):
        text = "".join(traceback.format_exception(kind, value, tb)[-3:])
        self.errors.append(f"{self.current}:\n{text}")

    # ------------------------------------------------------------- helpers

    def pump(self, seconds=0.05):
        end = time.monotonic() + seconds
        while True:
            self.root.update()
            if time.monotonic() >= end:
                return
            time.sleep(0.01)

    def settle(self, timeout=180):
        """Wait for processing or exporting started by the last press."""
        end = time.monotonic() + timeout
        self.pump()
        while self.app.worker and self.app.worker.is_alive():
            self.assertLess(time.monotonic(), end, f"{self.current} did not finish")
            self.pump(0.2)
        self.pump()

    def walk(self, widget):
        yield widget
        for child in widget.winfo_children():
            if not isinstance(child, tk.Toplevel):
                yield from self.walk(child)

    def windows(self):
        def find(widget):
            for child in widget.winfo_children():
                if isinstance(child, tk.Toplevel):
                    yield child
                yield from find(child)
        return list(find(self.root))

    def select_rows(self, window):
        """Lists act on the selected row: select the first one, as a user would."""
        for widget in self.walk(window):
            if isinstance(widget, ttk.Treeview) and widget.get_children() and not widget.selection():
                widget.selection_set(widget.get_children()[0])
        self.pump()

    def label(self, widget):
        try:
            text = str(widget.cget("text"))
        except tk.TclError:
            text = ""
        return text or widget.winfo_class()

    def controls(self, window):
        """(key, label) for everything that can be pressed in a window."""
        found = []
        for widget in self.walk(window):
            kind = widget.winfo_class()
            if kind in BUTTONS or kind == "TCombobox":
                found.append((str(widget), self.label(widget)))
            elif kind in ("TLabel", "Label") and str(widget.cget("cursor")) == "hand2":
                found.append((str(widget), "link " + self.label(widget)))
            elif kind == "Menu" and not str(widget).startswith(str(window) + ".#"):
                found.append((str(widget), "menu"))
        found.sort(key=lambda c: c[1] in LAST)
        return found

    def press(self, widget, name):
        kind = widget.winfo_class()
        if kind == "Menu":
            self.press_menu(widget, name)
            return
        if kind == "TCombobox":
            for value in widget.cget("values"):
                if not widget.winfo_exists():
                    break
                self.current = f"{name} = {value}"
                widget.set(value)
                widget.event_generate("<<ComboboxSelected>>")
                self.settle()
            return
        self.current = name
        if name.endswith("Menubutton") or kind.endswith("Menubutton"):
            return                                   # its menu is pressed on its own
        if kind in BUTTONS:
            if "disabled" in str(widget.cget("state")) or (
                    hasattr(widget, "instate") and widget.instate(["disabled"])):
                return
            widget.invoke()
        else:
            widget.event_generate("<Button-1>", x=2, y=2)
            widget.event_generate("<ButtonRelease-1>", x=2, y=2)
        self.pressed.append(name)
        self.settle()

    def press_menu(self, menu, name, depth=0):
        last = menu.index("end")
        for i in range(0 if last is None else last + 1):
            if not menu.winfo_exists():
                return
            kind = menu.type(i)
            if kind in ("separator", "tearoff"):
                continue
            entry = f"{name} > {menu.entrycget(i, 'label')}"
            if kind == "cascade":
                if depth < 3:
                    self.press_menu(menu.nametowidget(menu.entrycget(i, "menu")), entry, depth + 1)
                continue
            self.select_rows(self.root)
            if str(menu.entrycget(i, "state")) == "disabled":
                continue
            self.current = entry
            menu.invoke(i)
            self.pressed.append(entry)
            self.settle()
            self.press_open_windows()

    def press_open_windows(self):
        """Press everything in every window that is open, then close it."""
        for window in self.windows():
            if window.winfo_exists():
                self.press_window(window)

    def press_window(self, window, seen=None):
        seen = set() if seen is None else seen
        title = window.title() or window.winfo_class()
        for key, label in self.controls(window):
            if key in seen:
                continue
            seen.add(key)
            if not window.winfo_exists():
                return
            try:
                widget = window.nametowidget(key)
            except KeyError:
                continue
            self.select_rows(window)
            if widget.winfo_exists():
                self.press(widget, f"{title}: {label}")
            for child in self.windows():
                if child is not window and str(child).startswith(str(window)):
                    self.press_window(child)
        if window.winfo_exists():
            self.current = f"closing {title}"
            window.destroy()
            self.pump()
            gc.collect()             # free its Tk variables here, not on a worker thread

    def press_everything(self):
        """The main window's buttons, then every menu."""
        seen = set()
        for _ in range(2):                 # again: pressing can show new controls
            for key, label in self.controls(self.root):
                if key in seen:
                    continue
                seen.add(key)
                try:
                    widget = self.root.nametowidget(key)
                except KeyError:
                    continue
                self.select_rows(self.root)
                if widget.winfo_exists():
                    self.press(widget, f"main: {label}")
                    self.press_open_windows()

    def load(self, with_recording):
        if with_recording:
            shutil.copy2(self.tmp / "recordings" / "Demo.mp4", self.source / "Demo.mp4")
        self.app.v_source.set(str(self.source))
        self.app.v_output.set(str(self.output))
        self.current = "loading the list"
        self.app.refresh_videos()
        self.pump()
        if with_recording:
            self.current = "processing"
            self.app.process_all()
            self.settle()
            self.select_rows(self.root)
            self.app.show_steps()
            self.pump()
            self.assertTrue(self.app.editor.doc and self.app.editor.doc["steps"],
                            "no steps to press the editor's buttons on")

    def check(self, at_least):
        self.assertGreater(len(self.pressed), at_least, self.pressed)
        self.assertEqual(self.errors, [], "\n\n".join(self.errors))

    # --------------------------------------------------------------- tests

    def test_everything_with_a_recording(self):
        self.load(with_recording=True)
        self.press_everything()
        self.check(60)

    def test_everything_with_nothing(self):
        self.load(with_recording=False)
        self.press_everything()
        self.check(40)

    def test_archive_window_with_an_archive(self):
        import gui_archive
        self.load(with_recording=True)
        self.current = "archiving"
        self.select_rows(self.root)
        gui_archive.archive_selected(self.app)
        self.settle()
        window = gui_archive.ArchiveWindow(self.app)
        self.pump()
        self.assertTrue(any(isinstance(w, ttk.Treeview) and w.get_children()
                            for w in self.walk(window)), "nothing was archived")
        # Restore first, then archive again so that Delete has something too
        self.press_window(window)
        self.app.refresh_videos()
        self.select_rows(self.root)
        gui_archive.archive_selected(self.app)
        self.settle()
        window = gui_archive.ArchiveWindow(self.app)
        self.pump()
        delete = next(w for w in self.walk(window)
                      if w.winfo_class() == "TButton" and str(w.cget("text")).startswith("Delete"))
        self.select_rows(window)
        self.press(delete, "Archived Recordings: Delete")
        self.assertEqual(self.errors, [], "\n\n".join(self.errors))

    def test_update_window(self):
        import gui_help
        import updates
        self.load(with_recording=False)
        dialog = gui_help.UpdateDialog(self.app, updates.check_latest())
        self.press_window(dialog)
        self.assertEqual(self.errors, [], "\n\n".join(self.errors))


if __name__ == "__main__":
    unittest.main()
