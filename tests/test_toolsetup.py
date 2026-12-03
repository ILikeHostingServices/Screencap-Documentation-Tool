#!/usr/bin/env python3
#
# test_toolsetup.py
# 2026-12-03
# Version: v1.0.0
#
# PURPOSE:
# Tests for toolsetup.py (Help > Helper Programs): the package manager is
# picked for each system and install type, the install and update commands
# fit it (winget, Homebrew, apt, dnf, pacman through pkexec, pip for
# faster-whisper), versions are read from what each program prints, and
# programs installed after the app started are found (the PATH is added
# to).

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import helpers  # noqa: F401  (puts the repository on sys.path)
import toolsetup

TOOLS = {t.attr: t for t in toolsetup.TOOLS}


def which_from(names):
    return lambda exe: f"/usr/bin/{exe}" if exe in names else None


class ManagerTests(unittest.TestCase):
    def test_each_system(self):
        self.assertEqual(toolsetup.manager(which=which_from({"winget"}), platform="win32"),
                         "winget")
        self.assertIsNone(toolsetup.manager(which=which_from(set()), platform="win32"))
        self.assertEqual(toolsetup.manager(which=which_from({"brew"}), platform="darwin"),
                         "brew")
        self.assertEqual(toolsetup.manager(which=which_from({"apt-get"}), platform="linux"),
                         "apt")
        self.assertEqual(toolsetup.manager(which=which_from({"dnf"}), platform="linux"), "dnf")
        self.assertEqual(toolsetup.manager(which=which_from({"pacman"}), platform="linux"),
                         "pacman")
        self.assertEqual(toolsetup.manager("snap", which=which_from({"apt-get"}),
                                           platform="linux"), "snap")


class CommandTests(unittest.TestCase):
    def test_winget_installs_and_upgrades_by_id(self):
        cmd = toolsetup.command(TOOLS["ffmpeg"], "winget", installed=False)
        self.assertEqual(cmd[:5], ["winget", "install", "--id", "Gyan.FFmpeg", "-e"])
        cmd = toolsetup.command(TOOLS["pandoc"], "winget", installed=True)
        self.assertEqual(cmd[1], "upgrade")
        # Edge comes with Windows: nothing to install with winget
        self.assertIsNone(toolsetup.command(TOOLS["browser"], "winget", installed=False))

    def test_homebrew_casks(self):
        cmd = toolsetup.command(TOOLS["vlc"], "brew", installed=False,
                                which=which_from({"brew"}))
        self.assertEqual(cmd, ["/usr/bin/brew", "install", "--cask", "vlc"])

    def test_linux_asks_for_the_password_with_pkexec(self):
        which = which_from({"pkexec"})
        apt = toolsetup.command(TOOLS["tesseract"], "apt", installed=False, which=which)
        self.assertEqual(apt[:3], ["/usr/bin/pkexec", "sh", "-c"])
        self.assertIn("apt-get install -y tesseract-ocr tesseract-ocr-eng", apt[3])
        dnf = toolsetup.command(TOOLS["ffmpeg"], "dnf", installed=True, which=which)
        self.assertEqual(dnf, ["/usr/bin/pkexec", "dnf", "upgrade", "-y", "ffmpeg"])
        pacman = toolsetup.command(TOOLS["pandoc"], "pacman", installed=False, which=which)
        self.assertEqual(pacman[1:], ["pacman", "-S", "--needed", "--noconfirm", "pandoc"])
        # Without pkexec there is a command to copy instead
        self.assertIsNone(toolsetup.command(TOOLS["pandoc"], "apt", False, which=which_from(set())))
        self.assertEqual(toolsetup.command_text(TOOLS["pandoc"], "apt", False),
                         "sudo apt-get update && sudo apt-get install -y pandoc")

    def test_snap_and_speech_recognition(self):
        self.assertIsNone(toolsetup.command(TOOLS["ffmpeg"], "snap", installed=True))
        self.assertIsNone(toolsetup.command_text(TOOLS["ffmpeg"], "snap", installed=True))
        whisper = TOOLS["whisper_python"]
        self.assertEqual(toolsetup.command(whisper, "apt", True, whisper_python="/env/python"),
                         ["/env/python", "-m", "pip", "install", "--upgrade",
                          "--disable-pip-version-check", "faster-whisper"])
        self.assertIsNone(toolsetup.command(whisper, "apt", False))


    def test_administrator_can_turn_it_off(self):
        with mock.patch.dict(os.environ, {"SCREENCAP_NO_TOOL_INSTALL": "1"}):
            self.assertIsNone(toolsetup.command(TOOLS["ffmpeg"], "winget", installed=True))
            self.assertIsNone(toolsetup.command_text(TOOLS["ffmpeg"], "winget", installed=True))


class VersionTests(unittest.TestCase):
    def test_version_is_read_from_the_output(self):
        fake = mock.Mock(stdout="ffmpeg version 7.1.1-full_build Copyright (c)\n", stderr="")
        with mock.patch.object(toolsetup.subprocess, "run", return_value=fake) as run:
            self.assertEqual(toolsetup.tool_version(TOOLS["ffmpeg"], "/x/ffmpeg"), "7.1.1-full_build")
        self.assertEqual(run.call_args[0][0], ["/x/ffmpeg", "-version"])
        fake = mock.Mock(stdout="", stderr="tesseract v5.4.0.20240606\n leptonica-1.84.1")
        with mock.patch.object(toolsetup.subprocess, "run", return_value=fake):
            self.assertEqual(toolsetup.tool_version(TOOLS["tesseract"], "t"), "5.4.0.20240606")
        self.assertEqual(toolsetup.tool_version(TOOLS["browser"], "/x/chrome"), "")
        self.assertEqual(toolsetup.tool_version(TOOLS["ffmpeg"], None), "")

    def test_real_ffmpeg(self):
        if helpers.FFMPEG:
            self.assertRegex(toolsetup.tool_version(TOOLS["ffmpeg"], helpers.FFMPEG), r"\d")


class PathTests(unittest.TestCase):
    def test_new_folders_are_added_once(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = {"PATH": "/usr/bin"}
            folder = str(Path(tmp))
            with mock.patch.object(toolsetup, "_registry_path", return_value=[folder]), \
                    mock.patch.object(toolsetup.os, "name", "nt"):
                self.assertEqual(toolsetup.refresh_path(env), [folder])
                self.assertEqual(toolsetup.refresh_path(env), [])
            self.assertEqual(env["PATH"], os.pathsep.join(["/usr/bin", folder]))

    def test_mac_gets_the_homebrew_folders(self):
        env = {"PATH": "/usr/bin"}
        with mock.patch.object(toolsetup.os, "name", "posix"), \
                mock.patch.object(toolsetup.sys, "platform", "darwin"), \
                mock.patch.object(toolsetup.os.path, "isdir", return_value=True):
            added = toolsetup.refresh_path(env)
        self.assertEqual(added, ["/opt/homebrew/bin", "/usr/local/bin"])

    def test_find_all_names_every_tool(self):
        found = toolsetup.find_all()
        self.assertTrue({t.attr for t in toolsetup.TOOLS} <= set(found))
        self.assertEqual(found["ffmpeg"] is not None, bool(helpers.FFMPEG))


if __name__ == "__main__":
    unittest.main()
