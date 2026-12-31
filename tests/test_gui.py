#!/usr/bin/env python3
#
# test_gui.py
# 2026-12-03
# Version: v1.14.0
#
# PURPOSE:
# Drives the real GUI window: processes a synthetic recording through the
# Videos list, then checks the Steps tab (arrow-key navigation, reordering,
# captions, annotations, saving, captions from narration), recording the
# screen with the Record button and stopping it from the Recording window,
# the version in
# the title, the Help menu (help, About, links, update check), the light,
# dark, and system themes, the Advanced Settings window, and archiving and
# restoring recordings, the dates and times in Advanced Settings, and the
# app in Spanish. Skipped when Tkinter or a
# display is not available (on Linux CI it runs under xvfb-run).

import gc
import json
import os
import re
import shutil
import tempfile
import threading
import time
import unittest
from unittest import mock
from importlib.machinery import SourceFileLoader
from pathlib import Path

from helpers import FFMPEG, FFPROBE, ROOT, fake_click, fake_whisper, make_video

import stepdoc  # noqa: E402

try:
    import tkinter as tk
    from tkinter import messagebox, simpledialog
except ImportError:   # Python without Tcl/Tk
    tk = None

def recorder_ready():
    import ctypes.util
    import recorder
    return recorder.unsupported_reason() is None and bool(ctypes.util.find_library("Xtst"))


HAS_DISPLAY = os.name == "nt" or bool(os.environ.get("DISPLAY")) or os.uname().sysname == "Darwin"


@unittest.skipUnless(tk and HAS_DISPLAY and FFMPEG and FFPROBE,
                     "needs Tkinter, a display, and FFmpeg")
class GuiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="screencap_gui_"))
        cls.source = cls.tmp / "source"
        cls.source.mkdir()
        make_video(cls.source / "Demo.mp4", audio="tone")
        # The folder is typed through a link, as on Windows where temp paths
        # are short (8.3) names: the GUI must still match up its videos
        cls.typed_source = cls.source
        if os.name != "nt":
            (cls.tmp / "link").symlink_to(cls.tmp, target_is_directory=True)
            cls.typed_source = cls.tmp / "link" / "source"
        # Keep GUI settings and presets out of the real user profile
        cls.saved_env = {k: os.environ.get(k) for k in ("APPDATA", "XDG_CONFIG_HOME",
                                                       "SCREENCAP_NO_UPDATE_CHECK")}
        os.environ["APPDATA"] = os.environ["XDG_CONFIG_HOME"] = str(cls.tmp / "profile")
        # No automatic update check (and no question about it) during tests
        os.environ["SCREENCAP_NO_UPDATE_CHECK"] = "1"
        # Dialogs would block an unattended run: answer them automatically
        cls.saved_dialogs = {}
        cls.dialogs = []      # (dialog, message) shown, to explain failures
        for mod, name, answer in ((messagebox, "askyesno", True),
                                  (messagebox, "askyesnocancel", True),
                                  (messagebox, "showinfo", None),
                                  (messagebox, "showwarning", None),
                                  (messagebox, "showerror", None),
                                  (simpledialog, "askstring", None)):
            cls.saved_dialogs[(mod, name)] = getattr(mod, name)
            setattr(mod, name, lambda *a, _answer=answer, _name=name, **k:
                    (cls.dialogs.append((_name, a[1] if len(a) > 1 else "")), _answer)[1])
        cls.gui = SourceFileLoader("screencap_gui", str(ROOT / "screencap_gui.pyw")).load_module()
        # English windows whatever the computer's language (the tests look
        # for English text); test_the_app_in_spanish switches language itself
        import i18n
        cls.language = mock.patch.object(i18n, "system_language", return_value="en")
        cls.language.start()

    @classmethod
    def tearDownClass(cls):
        cls.language.stop()
        for (mod, name), fn in cls.saved_dialogs.items():
            setattr(mod, name, fn)
        for k, v in cls.saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self.dialogs.clear()
        self.root = tk.Tk()
        # Bring the window to the front so it gets keyboard events (a CI
        # runner's window can otherwise stay in the background on Windows)
        self.root.attributes("-topmost", True)
        self.root.focus_force()
        self.app = self.gui.App(self.root)
        self.errors = []
        self.root.report_callback_exception = lambda *a: self.errors.append(a)
        self.app.open_path = lambda path: None        # do not launch other programs

    def tearDown(self):
        self.app.editor.dirty = False
        try:
            self.app.on_close()
        except tk.TclError:
            # A test that failed part way can leave Tk half torn down; that
            # must not hide the real failure behind a second error
            try:
                self.root.destroy()
            except tk.TclError:
                pass
        # Free this test's Tk interpreter here, on the main thread. Left to the
        # garbage collector, it can be freed later from a worker thread of
        # another test, and Tcl then aborts the whole run ("async handler
        # deleted by the wrong thread").
        self.app = self.root = None
        gc.collect()

    def bring_to_front(self):
        """Windows only lets the foreground app take the keyboard (the
        foreground lock), so on a desktop that someone is using the test
        window may not get focus straight away. Ask a few times."""
        for _ in range(10):
            self.root.lift()
            self.root.focus_force()
            self.pump(0.1)
            if self.root.focus_get() is not None:
                return

    def click(self, widget):
        widget.event_generate("<ButtonPress-1>", x=5, y=5)
        widget.event_generate("<ButtonRelease-1>", x=5, y=5)
        self.pump()

    def pump(self, seconds=0.3):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.root.update()
            time.sleep(0.02)

    def wait_for_worker(self, timeout=180):
        end = time.monotonic() + timeout
        while self.app.worker and self.app.worker.is_alive():
            self.assertLess(time.monotonic(), end, "processing did not finish in time")
            self.pump(0.2)
        self.pump(0.5)

    def process(self, name):
        self.app.v_source.set(str(self.typed_source))
        self.app.v_output.set(str(self.tmp / name))
        self.app.refresh_videos()
        self.app.process_all()
        self.wait_for_worker()
        rows = [self.app.tree.set(i, "status") for i in self.app.tree.get_children()]
        self.assertEqual(rows, ["Done"], f"dialogs shown: {self.dialogs}")
        self.app.tree.selection_set(self.app.tree.get_children()[0])
        self.pump()
        self.app.show_steps()
        self.pump()
        return self.app.editor

    def shown_step(self, editor):
        return editor.current_index()

    def test_footer_and_title_show_release_version(self):
        import version
        self.assertIn(f"v{version.RELEASE}", self.root.title())

    def test_process_and_navigate_steps(self):
        ed = self.process("nav")
        steps = len(ed.doc["steps"])
        self.assertGreaterEqual(steps, 3)
        self.assertEqual(self.shown_step(ed), 0)

        # Clicking the picture takes the keyboard from the Videos list, then
        # Down pages through the steps
        self.app.tree.focus_force()
        self.pump()
        self.bring_to_front()
        self.click(ed.canvas)
        if self.root.focus_get() is not ed.canvas:
            self.bring_to_front()                 # lost the foreground: retry once
            self.click(ed.canvas)
        self.assertIs(self.root.focus_get(), ed.canvas)
        ed.canvas.event_generate("<Down>")
        self.pump()
        self.assertEqual(self.shown_step(ed), 1)

        ed.step_list.focus_set()
        ed.step_list.event_generate("<Down>")         # list keeps in step
        self.pump()
        self.assertEqual(self.shown_step(ed), 2)
        ed.step_list.event_generate("<Up>")
        self.pump()
        self.assertEqual(self.shown_step(ed), 1)

        moved = ed.doc["steps"][1]["time"]
        ed.move(-1)                                   # Move Step Up keeps it selected
        self.pump()
        self.assertEqual(self.shown_step(ed), 0)
        self.assertEqual(ed.doc["steps"][0]["time"], moved)
        self.assertEqual(self.errors, [])

    def test_caption_save_round_trip(self):
        ed = self.process("caption")
        ed.caption.insert("1.0", "Open the installer.")
        ed.caption.event_generate("<<Modified>>")
        self.pump()
        self.assertTrue(ed.dirty)
        self.assertTrue(ed.save(wait=True))
        self.pump()
        md = (self.tmp / "caption" / "Demo" / "steps.md").read_text(encoding="utf-8")
        self.assertIn("Open the installer.", md)
        self.assertEqual(self.errors, [])

    def test_edit_during_save_stays_unsaved(self):
        """A change made while Save Changes is still running is not marked
        as saved."""
        ed = self.process("racing")
        ed.caption.insert("1.0", "First caption.")
        ed.caption.event_generate("<<Modified>>")
        self.pump()
        real_render, release = stepdoc.render, threading.Event()

        def slow_render(*a, **k):
            release.wait(10)
            real_render(*a, **k)
        with mock.patch.object(stepdoc, "render", slow_render):
            self.assertTrue(ed.save())       # runs in the background
            ed.caption.insert("end", " Then wait.")   # typed while it saves
            ed.caption.event_generate("<<Modified>>")
            self.pump()
            release.set()
            ed.render_thread.join(10)
            self.pump()
            deadline = time.monotonic() + 10
            while str(ed.btn_save.cget("state")) == "disabled" and time.monotonic() < deadline:
                self.pump()
        self.assertTrue(ed.dirty)
        self.assertTrue(ed.save(wait=True))   # saving again clears it
        self.assertFalse(ed.dirty)
        self.assertEqual(self.errors, [])

    def update_result(self):
        return {"version": "9.8.7", "url": "https://example.test/release",
                "published": "2030-01-02", "notes": "**New**\n- Something.", "assets": {}}

    def test_update_now_downloads_installs_and_closes(self):
        import gui_help
        import updates
        started, closed = [], []
        setup = self.tmp / "Screencap-Documentation-Tool-v9.8.7-windows-x64-setup.exe"

        def fake_download(latest, progress=None, cancel=None, **kw):
            progress(512, 1024)
            progress(1024, 1024)
            return setup
        with mock.patch.object(updates, "can_install", return_value=True), \
                mock.patch.object(updates, "install_scope", return_value="ALLUSERS"), \
                mock.patch.object(updates, "download_installer", fake_download), \
                mock.patch.object(updates, "start_installer", started.append), \
                mock.patch.object(self.app, "close_for_update", lambda: closed.append(True)):
            dlg = gui_help.UpdateDialog(self.app, self.update_result())
            self.pump()
            self.assertEqual(str(dlg.btn_main.cget("text")), "Update Now")
            self.assertIn("administrator permission", str(dlg.how.cget("text")))
            dlg.btn_main.invoke()
            deadline = time.monotonic() + 10
            while not closed and time.monotonic() < deadline:
                self.pump(0.1)
        self.assertEqual(started, [setup])
        self.assertEqual(closed, [True])
        self.assertEqual(dlg.progress["value"], 1000)
        dlg.destroy()
        self.assertEqual(self.errors, [])

    def test_update_now_failure_and_other_install_kinds(self):
        import gui_help
        import updates

        def failing(latest, **kw):
            raise updates.UpdateError("The downloaded installer does not match")
        with mock.patch.object(updates, "can_install", return_value=True), \
                mock.patch.object(updates, "install_scope", return_value="CURRENTUSER"), \
                mock.patch.object(updates, "download_installer", failing), \
                mock.patch.object(messagebox, "askyesno", return_value=False) as ask:
            dlg = gui_help.UpdateDialog(self.app, self.update_result())
            dlg.btn_main.invoke()
            deadline = time.monotonic() + 10
            while dlg.busy and time.monotonic() < deadline:
                self.pump(0.1)
            self.assertIn("does not match", ask.call_args[0][1])
            self.assertEqual(str(dlg.btn_main.cget("state")), "normal")   # can try again
            dlg.btn_skip.invoke()
        self.assertEqual(self.app.settings_extra.get("skip_version"), "9.8.7")

        # A .deb install: the command to copy, and Open Download
        with mock.patch.object(updates, "install_kind", return_value="deb"):
            dlg = gui_help.UpdateDialog(self.app, self.update_result())
            self.pump()
            self.assertEqual(str(dlg.btn_main.cget("text")), "Open Download")
            self.assertEqual(dlg.v_command.get(),
                             "sudo apt install ./screencap-documentation-tool_9.8.7-1_all.deb")
            dlg.copy()
            self.assertEqual(self.root.clipboard_get(), dlg.v_command.get())
            dlg.close()
        self.assertEqual(self.errors, [])

    def test_annotations_are_added_edited_and_saved(self):
        ed = self.process("annotate")
        self.assertIn("Add Arrow (drag from the start to the tip)",
                      self.menu_labels(ed.tool_menus[2]))
        ed.begin_draw("arrow", "step")
        self.pump()
        scale, ox, oy = ed.view_map

        def at(x, y):
            return round(ox + x * scale), round(oy + y * scale)

        ed.canvas.event_generate("<ButtonPress-1>", x=at(100, 600)[0], y=at(100, 600)[1])
        ed.canvas.event_generate("<B1-Motion>", x=at(400, 600)[0], y=at(400, 600)[1])
        ed.canvas.event_generate("<ButtonRelease-1>", x=at(500, 600)[0], y=at(500, 600)[1])
        self.pump()
        ed.begin_place("number")
        self.pump()
        ed.canvas.event_generate("<ButtonPress-1>", x=at(900, 100)[0], y=at(900, 100)[1])
        self.pump()
        with mock.patch.object(simpledialog, "askstring", return_value="  Click   Next "):
            ed.begin_place("text")
            self.pump()
            ed.canvas.event_generate("<ButtonPress-1>", x=at(200, 200)[0], y=at(200, 200)[1])
            self.pump()
        anns = ed.current_step()["annotations"]
        self.assertEqual([a["kind"] for a in anns], ["arrow", "number", "text"])
        self.assertEqual(anns[1]["n"], 1)
        self.assertEqual(anns[2]["text"], "Click Next")
        self.assertLess(abs(anns[0]["to"][0] - 500), 6)

        # Edit: setting the marker to 0 removes it
        with mock.patch.object(simpledialog, "askinteger", return_value=0):
            ed.begin_place("edit")
            self.pump()
            ed.canvas.event_generate("<ButtonPress-1>", x=at(900, 100)[0], y=at(900, 100)[1])
            self.pump()
        self.assertEqual([a["kind"] for a in ed.current_step()["annotations"]],
                         ["arrow", "text"])
        self.assertTrue(ed.save(wait=True))
        self.pump()
        import stepdoc
        saved = stepdoc.load(self.tmp / "annotate" / "Demo")
        self.assertEqual(len(saved["steps"][0]["annotations"]), 2)
        self.assertEqual(self.errors, [])

    def test_logo_and_template_are_chosen_once_for_every_export(self):
        import export
        import subprocess
        from tkinter import filedialog
        ed = self.process("branding")
        logo = self.tmp / "logo.png"
        subprocess.run([FFMPEG, "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                        "color=blue:s=120x40", "-frames:v", "1", str(logo)], check=True)
        win = ed.open_branding()
        self.pump()
        with mock.patch.object(filedialog, "askopenfilename", return_value=str(logo)):
            browse = [w for w in self.all_widgets(win)
                      if isinstance(w, tk.ttk.Button) and w.cget("text") == "Browse..."][0]
            browse.invoke()
        self.pump()
        self.assertEqual(self.app.settings_extra.get("export_logo"), str(logo))
        self.assertEqual(self.gui.App.read_settings_file().get("export_logo"), str(logo))
        win.destroy()
        exported = {}
        with mock.patch.object(export, "export",
                               side_effect=lambda *a, **k: exported.update(k) or logo):
            ed.export("html")
            end = time.monotonic() + 30
            while not exported and time.monotonic() < end:
                self.pump(0.2)
        self.assertEqual(exported.get("logo"), str(logo))
        self.assertIsNone(exported.get("template"))
        self.app.settings_extra.pop("export_logo", None)
        self.assertEqual(self.errors, [])

    def test_powerpoint_button_exports_a_presentation(self):
        import zipfile
        ed = self.process("pptx")
        opened = []
        self.app.open_path = opened.append
        button = [b for b in ed.export_buttons if b.cget("text") == "PowerPoint"][0]
        button.invoke()
        end = time.monotonic() + 60
        while not opened and time.monotonic() < end:
            self.pump(0.2)
        self.assertEqual(len(opened), 1, self.dialogs)
        self.assertEqual(opened[0].suffix, ".pptx")
        with zipfile.ZipFile(opened[0]) as z:
            slides = [n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)]
        self.assertEqual(len(slides), len(ed.doc["steps"]) + 1)
        self.assertIn("Exported", self.app.v_status.get())
        self.assertEqual(self.errors, [])

    def test_animated_clip_is_made_on_save(self):
        import clips
        ed = self.process("clip")
        ed.step_by(1)
        self.pump()
        self.assertIn("Animated Clip of This Step (GIF)", self.menu_labels(ed.tool_menus[3]))
        ed.v_clip_step.set(True)
        ed.toggle_step_clip()
        self.assertIn("animated clip", ed.v_info.get())
        self.assertTrue(ed.save(wait=True))
        self.pump()
        self.assertIsNotNone(clips.clip_path(ed.out_dir, ed.current_step()))
        self.assertEqual(self.errors, [])

    @unittest.skipUnless(os.name == "nt" or recorder_ready(), "this desktop cannot be recorded")
    def test_record_button_records_and_processes(self):
        source, output = self.tmp / "rec-source", self.tmp / "rec-out"
        self.app.v_source.set(str(source))
        self.app.v_output.set(str(output))
        target = tk.Toplevel(self.root)            # something to click while recording
        target.geometry("300x200+40+40")
        target.attributes("-topmost", True)
        self.pump(0.5)

        self.app.start_recording()
        self.pump()
        dialog = next(w for w in self.root.winfo_children()
                      if isinstance(w, self.gui.gui_recorder.RecordDialog))
        dialog.v_mic.set(self.gui.gui_recorder.NO_MIC)
        dialog.v_mode.set(dict(self.gui.gui_recorder.MODES)["screen"])
        dialog.v_process.set(True)
        dialog.start()
        session = self.app.recording
        end = time.monotonic() + 20
        while not session.rec.recording():
            self.assertLess(time.monotonic(), end, session.rec.error_text())
            self.pump(0.1)
        self.pump(2.5)
        fake_click(target.winfo_rootx() + 150, target.winfo_rooty() + 100)
        self.pump(2.5)
        stop = session.bar.btn_stop                # the real Stop button, clicked
        fake_click(stop.winfo_rootx() + stop.winfo_width() // 2,
                   stop.winfo_rooty() + stop.winfo_height() // 2)
        end = time.monotonic() + 30
        while self.app.recording is not None:
            self.assertLess(time.monotonic(), end, "the recording did not stop")
            self.pump(0.2)
        self.wait_for_worker()
        target.destroy()

        videos = list(source.glob("Recording *.mkv"))
        self.assertEqual(len(videos), 1, self.dialogs)
        events = self.gui.gui_recorder.recorder.load_events(videos[0])
        clicks = [e for e in events["events"] if e["type"] == "click"]
        self.assertEqual(len(clicks), 1, "the click on Stop is left out")
        rows = [self.app.tree.set(i, "status") for i in self.app.tree.get_children()]
        self.assertEqual(rows, ["Done"], self.dialogs)
        doc = self.app.editor.doc
        self.assertIsNotNone(doc, "the new recording is open in the Steps tab")
        rings = [a for st in doc["steps"] for a in st.get("annotations") or []
                 if a["kind"] == "click"]
        self.assertEqual(len(rings), 1)
        self.assertEqual(self.errors, [])

    @unittest.skipUnless(os.name == "nt" or recorder_ready(), "this desktop cannot be recorded")
    def test_a_recorder_that_cannot_start_gives_the_window_back(self):
        import gui_recorder
        session = gui_recorder.RecordingSession(self.app)
        with mock.patch.object(gui_recorder.recorder, "Recorder",
                               side_effect=gui_recorder.recorder.RecorderError("no screen")):
            session.begin(None, False, False)
        self.pump()
        self.assertIsNone(self.app.recording)                # Record works again
        self.assertNotEqual(self.root.state(), "iconic")
        self.assertIn("no screen", self.dialogs[-1][1])
        self.assertEqual(self.errors, [])

    def test_record_an_area_drawn_with_the_mouse(self):
        gr = self.gui.gui_recorder
        source = self.tmp / "area-source"
        self.app.v_source.set(str(source))
        self.app.start_recording()
        self.pump()
        dialog = next(w for w in self.root.winfo_children() if isinstance(w, gr.RecordDialog))
        dialog.v_mic.set(gr.NO_MIC)
        dialog.v_mode.set(dict(gr.MODES)["area"])
        dialog.v_process.set(False)
        dialog.start()
        self.assertEqual(self.app.settings_extra[gr.MODE_KEY], "area")
        end = time.monotonic() + 10
        picker = None
        while picker is None:
            self.assertLess(time.monotonic(), end, "the area picker did not open")
            self.pump(0.1)
            picker = next((w for w in self.root.winfo_children()
                           if isinstance(w, gr.AreaPicker)), None)
        self.pump(0.3)
        c = picker.canvas
        c.event_generate("<ButtonPress-1>", x=100, y=120)
        c.event_generate("<B1-Motion>", x=300, y=260)
        c.event_generate("<ButtonRelease-1>", x=501, y=421)
        session = self.app.recording
        end = time.monotonic() + 20
        while session.rec is None or not session.rec.recording():
            self.assertLess(time.monotonic(), end,
                            session.rec.error_text() if session.rec else "not started")
            self.pump(0.1)
        self.assertEqual(session.rec.area, [100, 120, 400, 300])
        self.pump(1.5)
        session.stop()
        end = time.monotonic() + 30
        while self.app.recording is not None:
            self.assertLess(time.monotonic(), end, "the recording did not stop")
            self.pump(0.2)
        video = next(source.glob("Recording *.mkv"))
        events = gr.recorder.load_events(video)
        self.assertEqual(events["screen"], [100, 120, 400, 300])
        self.assertEqual(events["mode"], "area")
        self.assertEqual(self.errors, [])

    def test_cancelling_the_area_picker_brings_the_window_back(self):
        gr = self.gui.gui_recorder
        self.app.v_source.set(str(self.tmp / "cancel-source"))
        session = gr.RecordingSession(self.app)
        session.begin(None, False, False, mode="area")
        end = time.monotonic() + 10
        picker = None
        while picker is None:
            self.assertLess(time.monotonic(), end)
            self.pump(0.1)
            picker = next((w for w in self.root.winfo_children()
                           if isinstance(w, gr.AreaPicker)), None)
        picker.event_generate("<Escape>")
        self.pump(0.3)
        self.assertIsNone(self.app.recording)
        self.assertIsNone(session.rec)

    def test_toolbars_wrap_instead_of_cutting_buttons_off(self):
        import gui_editor
        ed = self.app.editor
        bars = [w for w in self.all_widgets(ed) if isinstance(w, gui_editor.FlowBar)]
        self.assertEqual(len(bars), 3)
        for size in ("1400x860", "1180x720"):
            self.root.geometry(size)
            self.pump(0.5)
            for bar in bars:
                for widget, _gap, _right in bar.items:
                    right = widget.winfo_x() + widget.winfo_reqwidth()
                    self.assertLessEqual(right, bar.winfo_width() + 1,
                                         f"{widget} is cut off at {size}")

    def all_widgets(self, widget):
        for child in widget.winfo_children():
            yield child
            yield from self.all_widgets(child)

    def test_captions_from_narration(self):
        ed = self.process("narration")
        ed.caption.insert("1.0", "Typed by hand.")
        ed.caption.event_generate("<<Modified>>")
        self.pump()
        second = ed.doc["steps"][1]
        start = second["still_from"] if second["still_from"] is not None else second["time"]
        segments = [{"start": 0.2, "end": 0.6, "text": "Spoken on the first screen."},
                    {"start": start + 0.2, "end": start + 0.6, "text": "Spoken on the second."}]
        with fake_whisper(self.tmp, segments):
            ed.captions_from_narration()
            end = time.monotonic() + 120
            while str(ed.btn_narration["state"]) == "disabled" and time.monotonic() < end:
                self.pump(0.2)
        self.pump()
        self.assertEqual(self.dialogs, [], "no error dialog expected")
        self.assertEqual(ed.doc["steps"][0]["caption"], "Typed by hand.")   # kept
        self.assertEqual(ed.doc["steps"][1]["caption"], "Spoken on the second.")
        self.assertTrue(ed.dirty)
        self.assertTrue((self.tmp / "narration" / "Demo" / "transcript.txt").is_file())
        self.assertEqual(self.errors, [])

    def menu_labels(self, menu):
        return [menu.entrycget(i, "label") for i in range(menu.index("end") + 1)
                if menu.type(i) not in ("separator", "tearoff")]

    def test_help_about_and_links(self):
        import updates
        import version
        opened = []
        self.app.open_url = opened.append
        self.assertEqual(list(self.app.menus), ["File", "View", "Help"])
        if not self.app.native_menu:      # Windows and Linux: the menu bar is in the window
            self.assertEqual([b.cget("text") for b in self.app.menu_buttons.values()],
                             ["File", "View", "Help"])
        labels = self.menu_labels(self.app.help_menu)
        for label in ("Help", "Report a Problem...", "Project on GitHub", "Check for Updates...",
                      "Check for Updates Automatically"):
            self.assertIn(label, labels)
        self.report_a_problem(updates)

        win = self.app.show_help("Presets")
        self.pump()
        self.assertIn("General Desktop Use", win.text.get("1.0", "end"))
        win.destroy()
        import gui_help
        for name, _ in gui_help.TOPICS:   # topic titles are in title case
            self.assertTrue(all(w[0].isupper() for w in name.split() if w not in ("a", "and")), name)
        about = self.app.show_about()
        self.pump()
        self.assertEqual(about.tool_rows["FFmpeg"], bool(self.app.ffmpeg))
        self.assertEqual(len(about.tool_rows), len(gui_help.TOOLS))
        about.copy()
        copied = self.root.clipboard_get()
        self.assertIn(f"v{version.RELEASE}", copied)
        self.assertEqual(len([line for line in copied.splitlines() if line.startswith("  ")]),
                         len(gui_help.TOOLS))      # one program per line
        about.destroy()
        self.assertEqual(self.errors, [])

    def report_a_problem(self, updates):
        """Help > Report a Problem: asks for a summary first, then saves a
        .zip, copies the report, and opens the filled-in issue form."""
        import gui_bugreport
        settings = self.tmp / "report-settings"
        with mock.patch.object(gui_bugreport.presets, "settings_dir", return_value=settings), \
                mock.patch.object(gui_bugreport.gui_help, "open_url") as opened:
            self.app.help_menu.invoke(self.entry_index("Report a Problem..."))
            self.pump()
            win = next(w for w in self.root.winfo_children()
                       if isinstance(w, gui_bugreport.ReportWindow))
            win.send(True)
            self.assertFalse(opened.called)              # nothing written yet
            win.v_summary.set("Export fails")
            win.text_what.insert("1.0", "The PDF button does nothing.")
            win.preview().destroy()
            win.send(True)
            self.pump()
        url = opened.call_args[0][0]
        self.assertTrue(url.startswith(updates.BUG_REPORT_URL + "&"), url)
        self.assertIn("Export%20fails", url)
        bundles = list((settings / "problem-reports").glob("*/*.zip"))
        self.assertEqual(len(bundles), 1)
        self.assertIn("The PDF button does nothing.", self.root.clipboard_get())
        self.assertFalse(win.winfo_exists())

    def test_helper_programs_window(self):
        """Help > Helper Programs: versions are read, and Update All runs the
        update of every installed program and logs what it printed."""
        import gui_tools
        fake = lambda tool, mgr, installed, **k: ["fake-update", tool.attr]  # noqa: E731
        with mock.patch.object(gui_tools.toolsetup, "command", side_effect=fake), \
                mock.patch.object(gui_tools.toolsetup, "run", return_value=(0, "all good")) as run:
            self.app.help_menu.invoke(self.entry_index("Helper Programs..."))
            win = self.app.tools_window
            end = time.monotonic() + 30
            while win.status.get() and time.monotonic() < end:
                self.pump(0.1)
            mark, state, button = win.rows["ffmpeg"]
            self.assertRegex(state.cget("text"), r"\d")          # FFmpeg's version
            self.assertEqual(str(button.cget("text")), "Update")
            self.assertIs(self.app.show_tools(), win)            # one window at a time
            win.update_all()
            end = time.monotonic() + 30
            while win.busy and time.monotonic() < end:
                self.pump(0.1)
            self.pump()
        installed = [t.attr for t in gui_tools.toolsetup.TOOLS if getattr(self.app, t.attr)]
        self.assertEqual([c.args[0][1] for c in run.call_args_list], installed)
        self.assertIn("all good", self.app.log_text.get("1.0", "end"))
        win.close()
        self.assertEqual(self.errors, [])

    def entry_index(self, label):
        menu = self.app.help_menu
        return next(i for i in range(menu.index("end") + 1)
                    if menu.type(i) not in ("separator", "tearoff")
                    and menu.entrycget(i, "label") == label)

    def run_update_check(self, latest):
        import updates
        opened = []
        self.app.open_url = opened.append
        with mock.patch.dict(os.environ, {"SCREENCAP_NO_UPDATE_CHECK": ""}), \
                mock.patch.object(updates, "check_latest", return_value=latest):
            self.app.check_for_updates(manual=True)
            end = time.monotonic() + 20
            while self.app.updater.running and time.monotonic() < end:
                self.pump(0.1)
        self.pump()
        return opened

    def test_update_check_offers_a_newer_version(self):
        latest = {"version": "99.0.0", "tag": "v99.0.0", "name": "v99.0.0",
                  "url": "https://example.test/release", "published": "2030-01-01",
                  "notes": "Big update", "assets": {}}
        opened = self.run_update_check(latest)
        import gui_help
        dlg = next(w for w in self.root.winfo_children() if isinstance(w, gui_help.UpdateDialog))
        self.assertEqual(dlg.result["version"], "99.0.0")
        # A Python install: no Update Now, the download (here the release page) instead
        self.assertEqual(str(dlg.btn_main.cget("text")), "Open Download")
        dlg.btn_main.invoke()
        self.assertEqual(opened, ["https://example.test/release"])
        self.assertEqual(self.app.update_state, "available")
        self.assertIn("99.0.0", self.app.lbl_update.cget("text"))
        self.assertTrue(self.app.settings_extra.get("last_update_check"))
        self.assertEqual(self.errors, [])

    def test_update_check_when_up_to_date(self):
        import version
        latest = {"version": version.RELEASE, "tag": "v" + version.RELEASE, "name": "",
                  "url": "", "published": "", "notes": "", "assets": {}}
        opened = self.run_update_check(latest)
        self.assertEqual([d for d, _ in self.dialogs], ["showinfo"])
        self.assertIn("latest version", self.dialogs[0][1])
        self.assertEqual(opened, [])
        self.assertEqual(self.app.update_state, "latest")
        self.assertIn("Up to date", self.app.lbl_update.cget("text"))

    def test_themes_switch_and_are_remembered(self):
        import theme
        self.assertIn(theme.system_theme(), ("light", "dark"))
        for mode in ("dark", "light", "system"):
            self.app.set_theme(mode)
            self.pump(0.2)
            expected = theme.system_theme() if mode == "system" else mode
            self.assertEqual(self.app.theme.name, expected)
            colors = theme.PALETTES[expected]
            self.assertEqual(str(self.app.editor.step_list.cget("background")), colors["surface"])
            self.assertEqual(str(self.root.cget("background")), colors["bg"])
            saved = json.loads(self.gui.SETTINGS_FILE.read_text(encoding="utf-8"))
            self.assertEqual(saved["theme"], mode)
        self.app.set_theme("dark")
        self.app.show_about().destroy()        # dialogs follow the theme too
        if not self.app.native_menu:           # the in-window menu bar follows it as well
            style = self.gui.ttk.Style(self.root)
            self.assertEqual(str(style.lookup("Menubar.TFrame", "background")),
                             theme.PALETTES["dark"]["surface"])
            menu = self.app.menus["View"]
            self.assertEqual(str(menu.cget("background")), theme.PALETTES["dark"]["surface"])
        self.assertEqual(self.errors, [])

    def test_archive_and_restore_recordings(self):
        import gui_archive
        source = self.tmp / "archive-src"
        source.mkdir()
        make_video(source / "Keep.mp4", duration=6)
        make_video(source / "Old.mp4", duration=6)
        self.app.v_source.set(str(source))
        self.app.v_output.set(str(self.tmp / "archive-out"))
        self.app.refresh_videos()
        self.app.process_all()
        self.wait_for_worker()
        rows = {self.app.tree.item(i, "text"): i for i in self.app.tree.get_children()}
        self.app.tree.selection_set(rows["Old.mp4"])
        self.pump()
        gui_archive.archive_selected(self.app)
        self.wait_for_worker()
        names = [self.app.tree.item(i, "text") for i in self.app.tree.get_children()]
        self.assertEqual(names, ["Keep.mp4"], f"dialogs shown: {self.dialogs}")
        self.assertFalse((source / "Old.mp4").exists())

        win = gui_archive.ArchiveWindow(self.app)
        self.pump()
        self.assertEqual([win.tree.item(i, "text") for i in win.tree.get_children()],
                         ["Old.mp4"])
        win.tree.selection_set(win.tree.get_children()[0])
        win.restore()
        self.wait_for_worker()
        self.assertEqual(win.tree.get_children(), ())
        rows = {self.app.tree.item(i, "text"): self.app.tree.set(i, "status")
                for i in self.app.tree.get_children()}
        self.assertEqual(rows, {"Keep.mp4": "Done", "Old.mp4": "Done"})

        # archive it again, then delete the archive for good
        rows = {self.app.tree.item(i, "text"): i for i in self.app.tree.get_children()}
        self.app.tree.selection_set(rows["Old.mp4"])
        self.pump()
        gui_archive.archive_selected(self.app)
        self.wait_for_worker()
        win.load()
        win.tree.selection_set(win.tree.get_children()[0])
        win.delete()
        self.assertEqual(win.tree.get_children(), ())
        self.assertEqual(list(win.folder().glob("*.zip")), [])
        win.destroy()
        self.assertEqual(self.errors, [])

    def test_advanced_settings_window_edits_the_same_settings(self):
        win = self.app.open_advanced()
        self.pump()
        self.assertIs(self.app.open_advanced(), win)          # one window, brought back
        entries = [w for w in self.descendants(win) if isinstance(w, self.gui.ttk.Entry)]
        # 8 numbers, blur patterns, and the image format, dates, and times
        # (Comboboxes)
        self.assertEqual(len(entries), 12)
        self.app.v_debounce.set("2.5")
        self.assertEqual(self.app.build_args().debounce, 2.5)
        boxes = [w for w in self.descendants(win) if isinstance(w, self.gui.ttk.Combobox)]
        dates = next(b for b in boxes if "2026-11-22 (year-month-day)" in b.cget("values"))
        dates.set("22.11.2026 (day.month.year)")
        dates.event_generate("<<ComboboxSelected>>")
        self.assertEqual(self.app.v_date_format.get(), "dmy-dot")
        win.destroy()
        self.app.v_date_format.set("system")
        self.assertEqual(self.errors, [])

    def test_the_app_in_spanish(self):
        import i18n
        self.tearDown()       # this test starts its own window, in Spanish
        settings = json.loads(self.gui.SETTINGS_FILE.read_text(encoding="utf-8"))
        settings.update(language="es", capture="Right after each change")  # an old English label
        self.gui.SETTINGS_FILE.write_text(json.dumps(settings), encoding="utf-8")
        try:
            self.root = tk.Tk()
            self.app = self.gui.App(self.root)
            self.root.report_callback_exception = lambda *a: self.errors.append(a)
            self.assertEqual(i18n.current(), "es")
            self.assertEqual(self.app.menus["File"].entrycget(0, "label"), "Grabar pantalla...")
            if self.app.menu_buttons:     # Alt+letter stays unique: Archivo, Ver, aYuda
                self.assertEqual([b.cget("text") for b in self.app.menu_buttons.values()],
                                 ["Archivo", "Ver", "Ayuda"])
                self.assertEqual([str(b.cget("underline")) for b in
                                  self.app.menu_buttons.values()], ["0", "0", "1"])
            self.assertEqual(self.app.v_capture.get(), "Justo después de cada cambio")
            self.assertEqual(self.app.build_args().capture_point, "start")
            self.assertEqual(self.app.v_preset.get(), "Normal (recomendada)")
            labels = [self.app.language_menu.entrycget(i, "label")
                      for i in range(self.app.language_menu.index("end") + 1)
                      if self.app.language_menu.type(i) == "radiobutton"]
            self.assertEqual(labels, ["Idioma del sistema", "English", "Español", "Français",
                                      "Deutsch", "Português (Brasil)"])
            self.app.open_advanced().destroy()
            self.app.save_settings()
            saved = json.loads(self.gui.SETTINGS_FILE.read_text(encoding="utf-8"))
            self.assertEqual((saved["language"], saved["capture"]), ("es", "start"))
            # Choosing a language saves it and offers to restart in it now
            self.app.v_language.set("fr")
            with mock.patch.object(self.app, "restart") as restart:
                self.app.set_language()
            self.assertIn("Français", self.dialogs[-1][1])
            restart.assert_called_once_with()
            saved = json.loads(self.gui.SETTINGS_FILE.read_text(encoding="utf-8"))
            self.assertEqual(saved["language"], "fr")
            self.assertEqual(self.errors, [])
        finally:
            self.app.v_language.set("en")
            self.app.v_capture.set(list(self.app.capture_points)[0])
            self.app.save_settings()
            i18n.set_language("en")

    def test_installer_folders_are_applied_once(self):
        import apppaths
        chosen = apppaths.InstallerFolders(self.tmp / "rec", self.tmp / "out", "20261011120000")
        with mock.patch.object(apppaths, "INSTALLER_FOLDERS", chosen):
            self.app.v_source.set(str(self.tmp / "old-source"))
            self.app.save_settings()
            self.app.load_settings()                 # first start after the install
            self.assertEqual(self.app.v_source.get(), str(chosen.source))
            self.assertEqual(self.app.v_output.get(), str(chosen.output))
            self.assertTrue(chosen.source.is_dir())
            self.app.v_source.set(str(self.tmp / "picked-in-app"))
            self.app.save_settings()
            self.app.load_settings()                 # later starts keep the app's choice
            self.assertEqual(self.app.v_source.get(), str(self.tmp / "picked-in-app"))
        silent = apppaths.InstallerFolders(self.tmp / "rec2", self.tmp / "out2", "")
        with mock.patch.object(apppaths, "INSTALLER_FOLDERS", silent):
            self.app.load_settings()                 # a silent update never overrides
            self.assertEqual(self.app.v_source.get(), str(self.tmp / "picked-in-app"))
        self.assertEqual(self.errors, [])

    def descendants(self, widget):
        out, stack = [], [widget]
        while stack:
            w = stack.pop()
            out.append(w)
            stack.extend(w.winfo_children())
        return out


if __name__ == "__main__":
    unittest.main()
