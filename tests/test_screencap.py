#!/usr/bin/env python3
#
# test_screencap.py
# 2026-12-03
# Version: v1.17.0
#
# PURPOSE:
# End-to-end tests for the detection engine and step document. Each run
# builds a short synthetic "installer" recording with FFmpeg, processes it,
# and checks the real output files. Skipped automatically when FFmpeg is
# not installed.
#
# Run from the repository root:
#   python -m unittest discover -s tests -v

import argparse
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest import mock
from pathlib import Path

from helpers import FFMPEG, FFPROBE, ROOT, make_video  # noqa: E402

import export  # noqa: E402
import imaging  # noqa: E402
import player  # noqa: E402
import presets  # noqa: E402
import redact  # noqa: E402
import screencap as sc  # noqa: E402
import stepdoc  # noqa: E402
import version  # noqa: E402


class VersionTests(unittest.TestCase):
    def test_release_version_matches_changelog(self):
        """The footer and --version show version.RELEASE; it must be the
        newest release in CHANGELOG.md."""
        text = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
        newest = re.search(r"^## (v\d+\.\d+\.\d+) ", text, re.MULTILINE).group(1)
        self.assertEqual(newest, "v" + version.RELEASE)
        self.assertRegex(version.RELEASE_DATE, r"^\d{4}-\d{2}-\d{2}$")
        # version.py's own header version is the release version
        header = (ROOT / "version.py").read_text(encoding="utf-8")
        self.assertIn(f"# Version: v{version.RELEASE}\n", header)


class PlayerTests(unittest.TestCase):
    def test_start_time_shows_the_lead_up(self):
        self.assertEqual(player.start_time({"time": 7.75, "still_from": 4.0}), 1.0)
        self.assertEqual(player.start_time({"time": 1.0, "still_from": 0.0}), 0.0)
        self.assertEqual(player.start_time({"time": 9.0, "still_from": None}), 6.0)

    @unittest.skipUnless(os.environ.get("SCREENCAP_TEST_VLC") and player.find_vlc(),
                         "set SCREENCAP_TEST_VLC=1 with VLC installed (opens a VLC window)")
    def test_vlc_launches(self):
        tmp = Path(tempfile.mkdtemp(prefix="screencap_vlc_"))
        try:
            make_video(tmp / "Demo.mp4", duration=6)
            proc = player.open_at(player.find_vlc(), tmp / "Demo.mp4", 2.0)
            time.sleep(3)
            self.assertIsNone(proc.poll(), "VLC exited right away")
            proc.terminate()
            proc.wait(timeout=10)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_vlc_command(self):
        cmd = player.vlc_command("vlc", Path("Demo.mp4"), 12.5)
        self.assertEqual(cmd, ["vlc", "--no-one-instance", "--start-time=12.50", "Demo.mp4"])


class PresetTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="screencap_presets_")
        self.saved = {k: os.environ.get(k) for k in ("APPDATA", "XDG_CONFIG_HOME")}
        os.environ["APPDATA"] = os.environ["XDG_CONFIG_HOME"] = self.tmp

    def tearDown(self):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_builtin_preset_sets_defaults_and_cli_overrides(self):
        args = sc.parse_args(["--preset", "web console"])
        self.assertEqual((args.threshold, args.debounce), (0.008, 2.0))
        args = sc.parse_args(["--preset", "Web console", "--debounce", "3"])
        self.assertEqual((args.threshold, args.debounce), (0.008, 3.0))

    def test_user_preset_round_trip(self):
        presets.save_user("Portal", {"threshold": 0.01, "no_highlight": True,
                                     "redact_pattern": ["corp"], "bogus": 1})
        self.assertIn("Portal", presets.names())
        args = sc.parse_args(["--preset", "portal"])
        self.assertTrue(args.no_highlight)
        self.assertEqual(args.redact_pattern, ["corp"])
        self.assertNotIn("bogus", presets.get("Portal"))
        with self.assertRaises(ValueError):
            presets.save_user("Web console", {})
        self.assertTrue(presets.delete_user("Portal"))
        self.assertNotIn("Portal", presets.names())

    def test_preset_names_are_title_case_and_old_names_still_work(self):
        small = {"and", "a", "/"}
        for name in presets.BUILTIN:
            self.assertTrue(all(w[0].isupper() for w in name.split() if w not in small), name)
        # Names saved before v1.23.0 were in sentence case
        self.assertEqual(presets.canonical("General desktop use"), "General Desktop Use")
        self.assertEqual(presets.canonical("  terminal / command line "), "Terminal / Command Line")
        self.assertIsNone(presets.canonical("No such preset"))
        self.assertTrue(presets.describe("web console").startswith("Admin portals"))
        self.assertTrue(presets.is_builtin("FAST CLICKING"))

    def test_every_builtin_preset_is_valid(self):
        for name in presets.BUILTIN:
            with self.subTest(preset=name):
                args = sc.parse_args(["--preset", name])
                self.assertTrue(presets.describe(name).strip())
                self.assertLessEqual(set(presets.get(name)), set(presets.KEYS))
                self.assertTrue(0 < args.threshold < 1)

    def test_general_desktop_preset_has_no_blur_or_boxes(self):
        args = sc.parse_args(["--preset", "General desktop use"])
        self.assertTrue(args.no_highlight)
        self.assertTrue(args.no_redact)

    def test_unknown_preset_is_an_error(self):
        with self.assertRaises(SystemExit):
            sc.parse_args(["--preset", "does not exist"])


@unittest.skipUnless(FFMPEG and FFPROBE, "FFmpeg is not installed")
class GroupingTests(unittest.TestCase):
    """group_changes on made-up scene scores (no FFmpeg needed)."""

    def steps(self, events, *argv, duration=30.0):
        args = sc.parse_args(["--preset", "Web Console", "-t", "0.001", *argv])
        return [round(s["time"], 2) for s in sc.group_changes(events, duration, args)]

    @staticmethod
    def blinking(big):
        """A small blink every 0.6 s (a recording indicator or live wallpaper)
        with big screen changes at the given times."""
        events = [(round(i * 0.6, 1), 0.0075) for i in range(1, 50)]
        events += [(t, 0.5) for t in big]
        return sorted(events)

    def test_big_changes_in_endless_small_changes_are_steps(self):
        # v1.36.2 merged all of these into one step cut at the 15 s limit
        times = self.steps(self.blinking([5.0, 11.0, 20.0]), "--capture-point", "start")
        self.assertEqual(times, [0.5, 5.5, 11.5, 20.5, 29.9])

    def test_finished_state_shows_every_screen(self):
        times = self.steps(self.blinking([5.0, 11.0, 20.0]))
        for before in (5.0, 11.0, 20.0):       # a shot just before each change
            self.assertTrue(any(before - 1.5 < t < before for t in times), (before, times))

    def test_typing_burst_is_still_one_step(self):
        typing = [(5.0 + i * 0.3, 0.004 + 0.001 * (i % 3)) for i in range(20)]
        self.assertEqual(self.steps(typing, "--capture-point", "start"), [0.5, 11.2, 29.9])

    def test_page_loading_is_still_one_step(self):
        loading = [(5.0, 0.4), (5.4, 0.12), (5.9, 0.2), (6.6, 0.08), (7.5, 0.15)]
        self.assertEqual(self.steps(loading, "--capture-point", "start"), [0.5, 8.0, 29.9])


class EngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="screencap_test_"))
        cls.source = cls.tmp / "source"
        cls.source.mkdir()
        make_video(cls.source / "Demo.mp4")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def process(self, name, *extra):
        out = self.tmp / name
        rc = sc.main(["-s", str(self.source), "-o", str(out), *extra])
        self.assertEqual(rc, 0)
        return out / "Demo"

    def test_general_desktop_preset_end_to_end(self):
        out = self.process("desktop", "--preset", "General desktop use")
        doc = stepdoc.load(out)
        self.assertFalse(doc["highlight"])
        self.assertFalse(doc["redact"])
        self.assertGreaterEqual(len(doc["steps"]), 3)
        self.assertFalse((out / stepdoc.UNREDACTED_DIR).exists())
        for step in doc["steps"]:      # saved exactly as captured: no boxes, no blur
            self.assertEqual((out / step["file"]).read_bytes(),
                             (out / step["original"]).read_bytes())

    def test_process_keeps_originals_and_renders_steps(self):
        out = self.process("basic")
        doc = stepdoc.load(out)
        self.assertEqual(Path(doc["source_path"]), (self.source / "Demo.mp4").resolve())
        self.assertEqual(doc["schema"], stepdoc.SCHEMA)
        self.assertGreaterEqual(len(doc["steps"]), 3)
        for step in doc["steps"]:
            self.assertTrue((out / step["original"]).is_file(), step["original"])
            self.assertTrue((out / step["file"]).is_file(), step["file"])
        md = (out / "steps.md").read_text(encoding="utf-8")
        self.assertIn("## Step 1", md)

    def test_edit_round_trip(self):
        out = self.process("edit")
        doc = stepdoc.load(out)
        first_time = doc["steps"][0]["time"]
        doc["steps"][0]["caption"] = "Open the installer."
        stepdoc.move_step(doc, 0, 1)
        removed = stepdoc.delete_step(doc, len(doc["steps"]) - 1)
        stepdoc.render(out, doc, FFMPEG)

        doc = stepdoc.load(out)
        self.assertEqual(doc["steps"][1]["time"], first_time)
        self.assertEqual(doc["steps"][1]["caption"], "Open the installer.")
        self.assertEqual(len(doc["deleted_steps"]), 1)
        self.assertTrue((out / removed["original"]).is_file(), "deleted step keeps its original")
        rendered = sorted(p.name for p in out.glob("step_*"))
        self.assertEqual(rendered, sorted(s["file"] for s in doc["steps"]))
        self.assertIn("Open the installer.", (out / "steps.md").read_text(encoding="utf-8"))

        stepdoc.restore_deleted(doc)
        self.assertEqual(doc["steps"][-1]["time"], removed["time"])
        self.assertEqual(doc["deleted_steps"], [])

    def test_hand_edited_markdown_is_backed_up(self):
        out = self.process("handedit")
        md = out / "steps.md"
        md.write_text(md.read_text(encoding="utf-8") + "\nMy own notes\n", encoding="utf-8")
        doc = stepdoc.load(out)
        stepdoc.save(out, doc)
        backups = list(out.glob("steps.hand-edited-*.md"))
        self.assertEqual(len(backups), 1)
        self.assertIn("My own notes", backups[0].read_text(encoding="utf-8"))

    def test_force_moves_previous_output_to_backup(self):
        out = self.process("force")
        doc = stepdoc.load(out)
        doc["steps"][0]["caption"] = "keep me"
        stepdoc.save(out, doc)
        self.process("force", "--force")
        backups = list(out.glob("previous-*"))
        self.assertEqual(len(backups), 1)
        old = json.loads((backups[0] / "steps.json").read_text(encoding="utf-8"))
        self.assertEqual(old["steps"][0]["caption"], "keep me")
        # Twice within the same second: a second backup folder, not a crash
        (out / "steps.md").write_text("again", encoding="utf-8")
        with mock.patch.object(sc.time, "strftime", return_value="20261205-120000"):
            first = sc.clear_previous_output(out)
            (out / "steps.md").write_text("again", encoding="utf-8")
            second = sc.clear_previous_output(out)
        self.assertNotEqual(first, second)

    def test_saving_never_leaves_a_half_written_steps_json(self):
        out = self.process("atomic")
        before = (out / "steps.json").read_text(encoding="utf-8")
        doc = stepdoc.load(out)
        with mock.patch.object(stepdoc.apppaths.os, "replace", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                stepdoc.save(out, doc)
        self.assertEqual((out / "steps.json").read_text(encoding="utf-8"), before)
        stepdoc.save(out, doc)                    # and a normal save still works
        self.assertEqual(list(out.glob(".*.tmp")), [])      # nothing left behind

    def test_crop_applies_to_screenshots_not_originals(self):
        out = self.process("crop", "--crop", "250:150:701:401")
        doc = stepdoc.load(out)
        self.assertEqual(doc["crop"], [250, 150, 700, 400])   # even-sized
        step = doc["steps"][1]
        self.assertEqual(imaging.image_size(FFMPEG, out / step["file"]), (700, 400))
        self.assertEqual(imaging.image_size(FFMPEG, out / step["original"]), (1280, 720))

        step["crop"] = stepdoc.NO_CROP                 # this step uncropped
        doc["steps"][0]["crop"] = [0, 0, 320, 180]     # this step its own crop
        stepdoc.render(out, doc, FFMPEG)
        self.assertEqual(imaging.image_size(FFMPEG, out / step["file"]), (1280, 720))
        self.assertEqual(imaging.image_size(FFMPEG, out / doc["steps"][0]["file"]), (320, 180))

    def test_clamp_rect(self):
        self.assertEqual(stepdoc.clamp_rect([1200, 700, 500, 500], 1280, 720),
                         [1200, 700, 80, 20])
        self.assertEqual(stepdoc.clamp_rect([100, 100, -50, -40], 1280, 720),
                         [50, 60, 50, 40])

    def test_migrates_v1_output(self):
        out = self.tmp / "v1" / "Demo"
        out.mkdir(parents=True)
        shutil.copy(self.process("v1src").parent / "Demo" / "originals" /
                    stepdoc.load(self.tmp / "v1src" / "Demo")["steps"][0]["original"].split("/")[1],
                    out / "step_001_00-00-03.750.png")
        (out / "steps.md").write_text("# old\n\nnotes I wrote\n", encoding="utf-8")
        (out / "steps.json").write_text(json.dumps({
            "tool_version": "1.1.0", "source_video": "Demo.mp4", "duration": 18,
            "settings": {"format": "png"},
            "steps": [{"time": 3.75, "file": "step_001_00-00-03.750.png", "still_from": 0,
                       "still_to": 4, "score": None, "reason": "start"}]}), encoding="utf-8")
        doc = stepdoc.load(out)
        self.assertEqual(doc["schema"], stepdoc.SCHEMA)
        self.assertTrue((out / doc["steps"][0]["original"]).is_file())
        self.assertEqual(len(list(out.glob("steps.pre-upgrade-*.md"))), 1)


# The dialog opens (3 s), closes (6 s), and opens again (9 s); a small
# checkbox is ticked at 12 s. (An earlier "moving cursor" drawbox at
# x=100+t*40 was never on screen: in drawbox, t is the line thickness, not
# the time. Newer FFmpeg refuses such a box, so it is gone; the tests behave as
# they always did.)
REVISIT_FILTER = ("drawbox=x=300:y=200:w=600:h=300:color=gray:t=fill:"
                  "enable='between(t,3,6)+gte(t,9)',"
                  "drawbox=x=320:y=230:w=14:h=14:color=black:t=fill:enable='gte(t,12)'")


@unittest.skipUnless(FFMPEG and FFPROBE, "FFmpeg is not installed")
class VideoEndTests(unittest.TestCase):
    """A recording whose audio runs longer than its picture (phones often
    record this way) once failed on the last screenshot."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="screencap_end_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def make(self, name):
        path = self.tmp / name
        subprocess.run([FFMPEG, "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                        "testsrc=size=320x240:rate=30:duration=4", "-f", "lavfi", "-i",
                        "sine=duration=4.8", "-map", "0:v", "-map", "1:a", "-c:v", "libx264",
                        "-pix_fmt", "yuv420p", "-c:a", "aac", str(path)], check=True)
        return path

    def test_length_is_the_pictures_not_the_sounds(self):
        duration, _, _ = sc.probe_duration(FFPROBE, self.make("phone.mp4"))
        self.assertAlmostEqual(duration, 4.0, delta=0.1)

    def test_a_time_after_the_last_picture_gives_the_last_picture(self):
        video = self.make("phone.mkv")       # an .mkv video stream has no length of its own
        dest = self.tmp / "last.png"
        sc.extract_frame(FFMPEG, video, 4.6, dest, argparse.Namespace(format="png"))
        self.assertTrue(dest.is_file())
        with self.assertRaises(RuntimeError):
            sc.extract_frame(FFMPEG, self.tmp / "missing.mkv", 1.0, self.tmp / "x.png",
                             argparse.Namespace(format="png"))


@unittest.skipUnless(FFMPEG and FFPROBE, "FFmpeg is not installed")
class DuplicateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="screencap_dedup_"))
        cls.source = cls.tmp / "source"
        cls.source.mkdir()
        make_video(cls.source / "Revisit.mp4", REVISIT_FILTER, duration=15)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_revisited_screen_is_removed_and_restorable(self):
        out = self.tmp / "dedup"
        self.assertEqual(sc.main(["-s", str(self.source), "-o", str(out)]), 0)
        doc = stepdoc.load(out / "Revisit")
        self.assertEqual(len(doc["deleted_steps"]), 1)
        dup = doc["deleted_steps"][0]
        self.assertEqual(dup["deleted_reason"], "duplicate")
        self.assertTrue((out / "Revisit" / dup["original"]).is_file())
        kept = len(doc["steps"])
        stepdoc.restore_deleted(doc)
        self.assertEqual(len(doc["steps"]), kept + 1)

    def test_small_change_is_not_a_duplicate(self):
        a = imaging.thumbnail(FFMPEG, self.frame(10.5))
        b = imaging.thumbnail(FFMPEG, self.frame(13.5))   # only the checkbox differs
        c = imaging.thumbnail(FFMPEG, self.frame(11.0))   # nothing changed
        self.assertIsNone(imaging.find_duplicate(b, [a], 0.01))
        self.assertEqual(imaging.find_duplicate(c, [a], 0.01), 0)

    def test_no_dedup_keeps_everything(self):
        out = self.tmp / "nodedup"
        self.assertEqual(sc.main(["-s", str(self.source), "-o", str(out), "--no-dedup"]), 0)
        self.assertEqual(stepdoc.load(out / "Revisit")["deleted_steps"], [])

    def test_highlight_box_surrounds_the_checkbox(self):
        prev = imaging.thumbnail(FFMPEG, self.frame(10.5), imaging.CHANGE_SIZE)
        cur = imaging.thumbnail(FFMPEG, self.frame(13.5), imaging.CHANGE_SIZE)
        x, y, w, h = imaging.change_box(prev, cur, 1280, 720)
        # checkbox drawn at 320,230 size 14x14; box must contain it and stay small
        self.assertLessEqual(x, 320)
        self.assertLessEqual(y, 230)
        self.assertGreaterEqual(x + w, 334)
        self.assertGreaterEqual(y + h, 244)
        self.assertLess(w * h, 60 * 60)

    def test_zoomed_inset(self):
        out = self.tmp / "zoom"
        self.assertEqual(sc.main(["-s", str(self.source), "-o", str(out), "--zoom",
                                  "--no-redact"]), 0)
        folder = out / "Revisit"
        doc = stepdoc.load(folder)
        self.assertTrue(doc["zoom"])
        small = next(s for s in doc["steps"] if s.get("change_box")
                     and s["change_box"][2] * s["change_box"][3] < 60 * 60)
        big = next(s for s in doc["steps"] if s.get("change_box")
                   and s["change_box"][2] > 400)
        self.assertIsNone(stepdoc.zoom_inset(big, doc), "a big change needs no inset")
        inset = stepdoc.zoom_inset(small, doc)
        x, y = inset["at"]
        w, h = (v + 2 * inset["border"] for v in inset["size"])
        bx, by, bw, bh = small["change_box"]
        self.assertTrue(x >= bx + bw or x + w <= bx or y >= by + bh or y + h <= by,
                        "the inset must not cover the change")
        self.assertTrue(0 <= x and x + w <= 1280 and 0 <= y and y + h <= 720)
        self.assertGreaterEqual(inset["size"][0], inset["src"][2] * stepdoc.ZOOM_MIN)
        zoomed = (folder / small["file"]).read_bytes()

        small["zoom"] = False                       # per step: off
        stepdoc.render(folder, doc, FFMPEG)
        self.assertNotEqual((folder / small["file"]).read_bytes(), zoomed)

        small["zoom"] = None                        # back to the recording's setting
        small["crop"] = [200, 150, 700, 400]        # the inset stays inside the crop
        inset = stepdoc.zoom_inset(small, doc)
        x, y = inset["at"]
        w, h = (v + 2 * inset["border"] for v in inset["size"])
        self.assertTrue(200 <= x and x + w <= 900 and 150 <= y and y + h <= 550)
        stepdoc.render(folder, doc, FFMPEG)
        self.assertEqual(imaging.image_size(FFMPEG, folder / small["file"]), (700, 400))

    def test_cursor_only_change_gets_no_box(self):
        prev = imaging.thumbnail(FFMPEG, self.frame(1.0), imaging.CHANGE_SIZE)
        cur = imaging.thumbnail(FFMPEG, self.frame(2.0), imaging.CHANGE_SIZE)
        box = imaging.change_box(prev, cur, 1280, 720)
        if box is not None:   # a cursor-sized box is acceptable, never a big one
            self.assertLess(box[2] * box[3], 60 * 60)

    def test_highlight_rendered_and_switchable(self):
        out = self.tmp / "hl"
        self.assertEqual(sc.main(["-s", str(self.source), "-o", str(out), "--no-dedup"]), 0)
        folder = out / "Revisit"
        doc = stepdoc.load(folder)
        boxed = [s for s in doc["steps"] if s.get("change_box")]
        self.assertTrue(boxed)
        step = boxed[0]
        self.assertNotEqual((folder / step["file"]).read_bytes(),
                            (folder / step["original"]).read_bytes())
        step["highlight"] = False
        stepdoc.render(folder, doc, FFMPEG)
        self.assertEqual((folder / step["file"]).read_bytes(),
                         (folder / step["original"]).read_bytes())

    def test_no_highlight_option(self):
        out = self.tmp / "nohl"
        self.assertEqual(sc.main(["-s", str(self.source), "-o", str(out), "--no-highlight"]), 0)
        doc = stepdoc.load(out / "Revisit")
        self.assertFalse(doc["highlight"])
        for step in doc["steps"]:
            self.assertEqual((out / "Revisit" / step["file"]).read_bytes(),
                             (out / "Revisit" / step["original"]).read_bytes())

    def frame(self, t):
        dest = self.tmp / f"frame_{t}.png"
        sc.run([FFMPEG, "-loglevel", "error", "-y", "-ss", str(t), "-i",
                str(self.source / "Revisit.mp4"), "-frames:v", "1", str(dest)])
        return dest


TESSERACT = redact.find_tesseract()


def font_file():
    for path in ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
                 "C:/Windows/Fonts/arial.ttf", "/Library/Fonts/Arial.ttf",
                 "/System/Library/Fonts/Supplemental/Arial.ttf"):
        if Path(path).is_file():
            return path
    return None


FONT = font_file()


def text_filter(lines, start=0):
    font = FONT.replace(":", "\\:")
    parts = []
    for i, text in enumerate(lines):
        parts.append(f"drawtext=fontfile='{font}':text='{text}':x=100:y={160 + 60 * i}:"
                     f"fontsize=24:fontcolor=black:enable='gte(t,{start})'")
    return ",".join(parts)


@unittest.skipUnless(FFMPEG, "FFmpeg is not installed")
class BlurBoxTests(unittest.TestCase):
    def test_boxes_at_the_edge_and_tiny_boxes_render(self):
        # Text found in the last pixel row or column of the screen, or a
        # one-pixel box, once made FFmpeg fail the whole recording
        doc = {"width": 1024, "height": 768}
        self.assertEqual(stepdoc.fit_box([1023, 767, 1, 1], 1024, 768), [1016, 760, 8, 8])
        self.assertEqual(stepdoc.fit_box([-3, 5, 20, 10], 1024, 768), [0, 5, 17, 10])
        self.assertIsNone(stepdoc.fit_box([2000, 10, 5, 5], 1024, 768))
        with tempfile.TemporaryDirectory() as tmp:
            frame, out = Path(tmp) / "frame.png", Path(tmp) / "out.png"
            subprocess.run([FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "color=gray:s=1024x768",
                            "-frames:v", "1", str(frame)], check=True)
            for box in ([1023, 767, 1, 1], [0, 767, 3, 1], [1020, 10, 4, 10], [500, 300, 1, 40],
                        [1000, 700, 40, 20], [-3, 5, 20, 10]):
                with self.subTest(box=box):
                    boxes = stepdoc.redaction_boxes({"manual_redactions": [box]}, doc)
                    res = subprocess.run([FFMPEG, "-v", "error", "-y", "-i", str(frame),
                                          "-filter_complex", stepdoc.blur_graph(boxes),
                                          "-frames:v", "1", str(out)],
                                         capture_output=True, text=True)
                    self.assertEqual(res.returncode, 0, res.stderr)


@unittest.skipUnless(FFMPEG and FFPROBE and TESSERACT and FONT,
                     "needs FFmpeg, Tesseract OCR, and a TrueType font")
class RedactionTests(unittest.TestCase):
    SECRET_LINES = ["Server IP\\: 192.168.10.25", "Password\\: Hunter2Secret!",
                    "Product key\\: ABCDE-12345-FGHIJ-67890-KLMNO",
                    "Contact admin@example.com", "Click Next to continue"]

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="screencap_redact_"))
        cls.source = cls.tmp / "source"
        cls.source.mkdir()
        make_video(cls.source / "Login.mp4", text_filter(cls.SECRET_LINES, start=4), duration=10)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_detects_secrets_but_not_ordinary_text(self):
        image = self.tmp / "frame.png"
        sc.run([FFMPEG, "-loglevel", "error", "-y", "-ss", "8", "-i",
                str(self.source / "Login.mp4"), "-frames:v", "1", str(image)])
        found = redact.scan_image(TESSERACT, image, 1280, 720)
        reasons = " ".join(r["reason"] for r in found)
        for expected in ("IP address", "Password", "license key", "email address"):
            self.assertIn(expected, reasons)
        # "Click Next to continue" (y = 400) must not be blurred
        self.assertFalse([r for r in found if r["box"][1] > 390])

    def test_custom_pattern(self):
        lines = [[("Join", [0, 0, 40, 20]), ("CORP-DOMAIN", [50, 0, 120, 20])]]
        self.assertFalse(redact.find_sensitive(lines, 1280, 720))
        self.assertTrue(redact.find_sensitive(lines, 1280, 720, ["corp-domain"]))

    def test_email_split_by_ocr(self):
        # A link underline in Calc makes Tesseract split the address; the
        # whole address is blurred, and ordinary words before it are not
        def boxes(*words):
            line = [(w, [i * 60, 0, 50, 20]) for i, w in enumerate(words)]
            found = redact.find_sensitive([line], 1280, 720)
            return [(r["box"][0], r["box"][0] + r["box"][2]) for r in found
                    if r["reason"] == "email address"]
        pad = 3
        for words in [("\u2018gordon", "freeman@blackmesa.corp"),
                      ("gordon", "freeman", "@blackmesa.corp"),
                      ("gordon", ".freeman@blackmesa.corp")]:
            spans = boxes(*words)
            right = (len(words) - 1) * 60 + 50
            self.assertIn((0, right + pad), spans, words)  # left edge clipped at 0
        # A label, a capitalized word, or "to" stays readable
        for words in [("Contact", "gordon@x.com"), ("Email:", "gordon@x.com"),
                      ("Send", "to", "me@x.com"), ("see", "@x.com")]:
            start = (len(words) - 1) * 60
            self.assertTrue(all(left >= start - pad for left, _ in boxes(*words)), words)

    def test_two_copies_and_switches(self):
        out = self.tmp / "out"
        self.assertEqual(sc.main(["-s", str(self.source), "-o", str(out)]), 0)
        folder = out / "Login"
        doc = stepdoc.load(folder)
        step = doc["steps"][-1]
        self.assertTrue(stepdoc.redaction_boxes(step, doc))
        blurred = folder / step["file"]
        plain = folder / stepdoc.UNREDACTED_DIR / step["file"]
        self.assertTrue(plain.is_file())
        self.assertNotEqual(blurred.read_bytes(), plain.read_bytes())
        self.assertIn("UNREDACTED COPY",
                      (folder / stepdoc.UNREDACTED_INDEX).read_text(encoding="utf-8"))
        # A step with nothing to blur gets an identical copy, without a second render
        clean = [s for s in doc["steps"] if not stepdoc.redaction_boxes(s, doc)]
        self.assertTrue(clean)
        for s in clean:
            self.assertEqual((folder / s["file"]).read_bytes(),
                             (folder / stepdoc.UNREDACTED_DIR / s["file"]).read_bytes())

        for r in step["auto_redactions"]:      # un-blur everything detected
            r["ignored"] = True
        step["manual_redactions"] = [[100, 100, 200, 40]]
        stepdoc.render(folder, doc, FFMPEG, tesseract=TESSERACT)
        self.assertEqual(stepdoc.redaction_boxes(step, doc), [[100, 100, 200, 40]])

        doc["redact"] = False                  # redaction off: no second copy
        stepdoc.render(folder, doc, FFMPEG, tesseract=TESSERACT)
        self.assertFalse((folder / stepdoc.UNREDACTED_INDEX).exists())
        self.assertFalse(list((folder / stepdoc.UNREDACTED_DIR).glob("step_*"))
                         if (folder / stepdoc.UNREDACTED_DIR).exists() else [])

    def test_exports(self):
        out = self.tmp / "export"
        self.assertEqual(sc.main(["-s", str(self.source), "-o", str(out), "--export", "html",
                                  "--doc-author", "Example IT", "--doc-version", "v2.0.0"]), 0)
        folder = out / "Login"
        page = (folder / "export" / "Login.html").read_text(encoding="utf-8")
        self.assertIn("Example IT", page)
        self.assertIn("v2.0.0", page)
        doc = stepdoc.load(folder)
        self.assertEqual(page.count("data:image/png;base64,"), len(doc["steps"]))
        self.assertNotIn("UNREDACTED", page)

        doc["steps"][0]["caption"] = "Type <b>nothing</b> & wait"
        unredacted = export.export(folder, doc, "html", unredacted=True)
        self.assertIn("-UNREDACTED", unredacted.name)
        text = unredacted.read_text(encoding="utf-8")
        self.assertIn("UNREDACTED COPY", text)
        self.assertIn("Type &lt;b&gt;nothing&lt;/b&gt; &amp; wait", text)

        if export.find_pandoc():
            docx = export.export(folder, doc, "docx")
            self.assertGreater(docx.stat().st_size, 1000)
        browser = export.find_browser() or next(
            (p for p in ("/opt/pw-browsers/chromium",) if Path(p).is_file()), None)
        if browser:
            pdf = export.export(folder, doc, "pdf", browser=browser)
            self.assertTrue(pdf.read_bytes().startswith(b"%PDF"))

    def test_no_redact_option(self):
        out = self.tmp / "noredact"
        self.assertEqual(sc.main(["-s", str(self.source), "-o", str(out), "--no-redact"]), 0)
        self.assertFalse((out / "Login" / stepdoc.UNREDACTED_DIR).exists())


if __name__ == "__main__":
    unittest.main()
