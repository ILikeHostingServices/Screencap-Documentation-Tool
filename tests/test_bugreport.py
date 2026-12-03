#!/usr/bin/env python3
#
# test_bugreport.py
# 2026-12-03
# Version: v1.0.0
#
# PURPOSE:
# Tests for bugreport.py (Help > Report a Problem): the user's home folder
# and user name are taken out of the log, the issue link fills in the form
# and stays short enough for GitHub however long the log is, the .zip holds
# the report, log, and screenshot, old reports are cleaned up, and the
# screenshot command fits each system.

import datetime
import os
import tempfile
import unittest
import urllib.parse
import zipfile
from pathlib import Path
from unittest import mock

import helpers  # noqa: F401  (puts the repository on sys.path)
import bugreport


class ScrubTests(unittest.TestCase):
    def test_home_folder_and_user_name_are_taken_out(self):
        text = ("Saved C:\\Users\\Jordan\\Videos\\a.mp4\n"
                "Using c:/users/jordan/AppData/ffmpeg.exe\n"
                "jordan opened /home/jordan/x and sample.mp4")
        out = bugreport.scrub(text, home="C:\\Users\\Jordan", user="jordan")
        self.assertNotIn("ordan", out.replace("<user>", ""))
        self.assertIn("~\\Videos\\a.mp4", out)
        self.assertIn("~/AppData/ffmpeg.exe", out)
        self.assertIn("sample.mp4", out)

    def test_short_user_names_are_left_alone(self):
        self.assertEqual(bugreport.scrub("al is in algebra", home="/nowhere", user="al"),
                         "al is in algebra")

    def test_log_tail_keeps_the_newest_lines(self):
        log = "\n".join(f"line {n}" for n in range(500))
        tail = bugreport.log_tail(log, lines=10)
        self.assertEqual(tail.splitlines(), [f"line {n}" for n in range(490, 500)])


class IssueLinkTests(unittest.TestCase):
    def fields(self, url):
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
        return {k: v[0] for k, v in query.items()}

    def test_the_form_is_filled_in(self):
        url = bugreport.issue_url("Crash on export", "It closed.", "1. Export", "Details here",
                                  "1.39.0", "Windows-11", log="boom")
        fields = self.fields(url)
        self.assertEqual(fields["template"], "bug_report.yml")
        self.assertEqual(fields["title"], "Crash on export")
        self.assertEqual(fields["version"], "1.39.0")
        self.assertEqual(fields["os"], "Windows-11")
        self.assertIn("It closed.", fields["what"])
        self.assertIn("Details here", fields["what"])
        self.assertEqual(fields["steps"], "1. Export")
        self.assertEqual(fields["log"], "boom")

    def test_a_long_log_is_cut_from_the_top(self):
        log = "\n".join(f"{n:05d} something happened in the recorder" for n in range(3000))
        url = bugreport.issue_url("T", "W", "", "D", "1", "OS", log=log)
        self.assertLessEqual(len(url), bugreport.URL_LIMIT)
        shown = self.fields(url)["log"]
        self.assertIn("02999 something", shown)        # the newest line is kept
        self.assertNotIn("00000 something", shown)
        self.assertIn("full log is in the attached report", shown)

    def test_a_very_long_description_is_shortened(self):
        url = bugreport.issue_url("T", "word " * 4000, "", "D", "1", "OS")
        self.assertLessEqual(len(url), bugreport.URL_LIMIT)


class BundleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="screencap_report_"))

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_zip_holds_report_log_and_screenshot(self):
        folder = bugreport.new_report_folder(self.tmp, now=datetime.datetime(2026, 12, 3, 9, 30))
        shot = folder / "screenshot.png"
        shot.write_bytes(b"\x89PNG")
        report = bugreport.report_text("Title", "What", "Steps", "Details", "Log line")
        bundle = bugreport.write_bundle(folder, report, "Log line", shot)
        with zipfile.ZipFile(bundle) as zf:
            self.assertEqual(sorted(zf.namelist()), ["log.txt", "report.md", "screenshot.png"])
            text = zf.read("report.md").decode("utf-8")
        for part in ("# Title", "What", "## Steps to reproduce", "Details", "Log line"):
            self.assertIn(part, text)
        # A second report in the same second gets its own folder
        again = bugreport.new_report_folder(self.tmp, now=datetime.datetime(2026, 12, 3, 9, 30))
        self.assertNotEqual(again, folder)

    def test_old_reports_are_removed(self):
        old = bugreport.new_report_folder(self.tmp)
        (old / "report.md").write_text("x")
        new = bugreport.new_report_folder(self.tmp)
        month_ago = datetime.datetime.now().timestamp() - 40 * 86400
        os.utime(old, (month_ago, month_ago))
        bugreport.clean_old_reports(self.tmp)
        self.assertFalse(old.exists())
        self.assertTrue(new.exists())


class ScreenshotCommandTests(unittest.TestCase):
    def test_each_system(self):
        rect = (10, 20, 801, 601)
        with mock.patch.object(bugreport.recorder, "platform_name", return_value="windows"):
            cmd = bugreport.screenshot_command("ffmpeg", "s.png", rect, title="ScreenCap Docs")
            self.assertIn("title=ScreenCap Docs", cmd)
        with mock.patch.object(bugreport.recorder, "platform_name", return_value="macos"):
            cmd = bugreport.screenshot_command("ffmpeg", "s.png", rect)
            self.assertEqual(cmd[:4], ["screencapture", "-x", "-R", "10,20,801,601"])
        with mock.patch.object(bugreport.recorder, "platform_name", return_value="linux"):
            cmd = bugreport.screenshot_command("ffmpeg", "s.png", rect, display=":1")
            self.assertIn(":1+10,20", cmd)
            self.assertIn("800x600", cmd)          # even sizes for the encoder

    def test_no_ffmpeg_no_screenshot(self):
        with mock.patch.object(bugreport.recorder, "platform_name", return_value="linux"):
            self.assertIsNone(bugreport.take_screenshot(None, "s.png", (0, 0, 10, 10)))


if __name__ == "__main__":
    unittest.main()
