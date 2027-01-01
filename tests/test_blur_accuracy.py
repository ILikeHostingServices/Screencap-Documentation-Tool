#!/usr/bin/env python3
#
# test_blur_accuracy.py
# 2027-01-01
# Version: v1.0.0
#
# PURPOSE:
# Measures what automatic blurring really covers (test 2 of docs/TESTING.md).
# Screens with known secrets are drawn with FFmpeg and read with Tesseract,
# and for each secret the test counts how many of its own pixels end up
# inside a blur box. The secret's pixels are found by drawing the screen
# twice, with and without it, so nothing depends on font measurements.
# Also checks that ordinary text stays readable. All secrets are made up.
# Skipped without FFmpeg (with text drawing), Tesseract, or a monospace font.

import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from helpers import FFMPEG

import redact  # noqa: E402

FONTS = ("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
         "/usr/share/fonts/dejavu-sans-mono-fonts/DejaVuSansMono.ttf",
         "C:/Windows/Fonts/consola.ttf",
         "/System/Library/Fonts/Supplemental/Courier New.ttf")
FONT = next((f for f in FONTS if Path(f).is_file()), None)
TESSERACT = redact.find_tesseract()
WIDTH, HEIGHT = 1280, 720
COVERED = 0.98          # share of a secret's pixels that must be blurred
LIGHT = ("white", "black")
DARK = ("0x1e1e1e", "0xe6e6e6")


def can_draw_text():
    if not FFMPEG:
        return False
    res = subprocess.run([FFMPEG, "-hide_banner", "-filters"], capture_output=True, text=True)
    return " drawtext " in res.stdout


class Screen:
    """Lines of text and boxes on a plain background. A line is
    (x, y, before, secret, after): only the middle part is a secret."""

    def __init__(self, colors=LIGHT, size=16):
        self.paper, self.ink = colors
        self.size = size
        self.lines, self.boxes, self.covers = [], [], []

    def line(self, y, before, secret="", after="", x=80):
        self.lines.append((x, y, before, secret, after))
        return self

    def grid(self, x, y, w, h):
        self.boxes.append((x, y, w, h, "gray", 1))
        return self

    def cover(self, x, y, w, h, text=""):
        """Something on top of the text, such as an open menu."""
        self.covers.append((x, y, w, h, text))
        return self

    def render(self, folder, name, without=None):
        """Draw to a PNG; `without` leaves out the secret of that line."""
        filters = [f"drawbox=x={x}:y={y}:w={w}:h={h}:color={c}:t={t}"
                   for x, y, w, h, c, t in self.boxes]
        texts = []

        def draw(x, y, text):
            file = f"{name}_{len(texts)}.txt"
            (folder / file).write_text(text, encoding="utf-8")
            texts.append(file)
            # y - max_glyph_a puts every string on the same baseline
            filters.append(f"drawtext=fontfile=font.ttf:textfile={file}:expansion=none:"
                           f"fontsize={self.size}:fontcolor={self.ink}:x={x}:y={y}-max_glyph_a")

        for i, (x, y, before, secret, after) in enumerate(self.lines):
            draw(x, y, before + (" " * len(secret) if i == without else secret) + after)
        for x, y, w, h, text in self.covers:
            filters.append(f"drawbox=x={x}:y={y}:w={w}:h={h}:color={self.paper}:t=fill")
            filters.append(f"drawbox=x={x}:y={y}:w={w}:h={h}:color=gray:t=1")
            if text:
                draw(x + 10, y + self.size + 6, text)
        png = folder / f"{name}.png"
        subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi",
                        "-i", f"color={self.paper}:s={WIDTH}x{HEIGHT}", "-vf",
                        ",".join(filters) or "null", "-frames:v", "1", png.name],
                       cwd=folder, check=True)
        return png


def gray(png):
    res = subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-i", str(png),
                          "-f", "rawvideo", "-pix_fmt", "gray", "-"],
                         capture_output=True, check=True)
    return res.stdout


@unittest.skipUnless(TESSERACT and FONT and can_draw_text(),
                     "needs Tesseract, a monospace font, and FFmpeg that can draw text")
class BlurAccuracyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp(prefix="screencap_blur_"))
        shutil.copy(FONT, cls.tmp / "font.ttf")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def measure(self, screen):
        """(results, boxes): for each secret, its text and the share of it
        that is blurred."""
        png = screen.render(self.tmp, self.id().rsplit(".", 1)[-1])
        full = gray(png)
        boxes = [r["box"] for r in redact.scan_image(TESSERACT, png, WIDTH, HEIGHT,
                                                     ffmpeg=FFMPEG)]
        results = []
        for i, (_x, _y, _before, secret, _after) in enumerate(screen.lines):
            if not secret:
                continue
            bare = gray(screen.render(self.tmp, f"without{i}", without=i))
            pixels = [(n % WIDTH, n // WIDTH) for n, (a, b) in enumerate(zip(full, bare))
                      if abs(a - b) > 40]
            self.assertTrue(pixels, f"{secret!r} is not visible at all: fix the screen")
            inside = sum(any(x <= px < x + w and y <= py < y + h for x, y, w, h in boxes)
                         for px, py in pixels)
            results.append((secret, inside / len(pixels)))
        return results, boxes

    def assert_covered(self, screen):
        results, boxes = self.measure(screen)
        missed = [f"{secret!r}: {share:.0%} blurred" for secret, share in results
                  if share < COVERED]
        if missed:      # what was read tells a reading error from a pattern's
            png = self.tmp / (self.id().rsplit(".", 1)[-1] + ".png")
            with tempfile.TemporaryDirectory() as tmp:
                big = redact.enlarge(FFMPEG, png, tmp)
                read = [[w for w, _box in line] for line in redact.read_words(TESSERACT, big)]
        self.assertEqual(missed, [], f"{len(missed)} of {len(results)} secrets not covered; "
                                     f"read: {read if missed else ''}")
        area = sum(w * h for _x, _y, w, h in boxes)
        self.assertLess(area, WIDTH * HEIGHT / 3, "far more than the secrets was blurred")

    def form(self, colors=LIGHT, size=16):
        return (Screen(colors, size)
                .line(60, "New account")
                .line(120, "Email: ", "jane.doe@example.com")
                .line(180, "Server address: ", "10.20.30.40")
                .line(240, "Password: ", "Sunny-Day-4821")
                .line(300, "Department: Accounting"))

    # --------------------------------------------------------------- screens

    def test_form(self):
        self.assert_covered(self.form())

    def test_form_in_a_dark_theme(self):
        self.assert_covered(self.form(DARK))

    def test_form_in_small_text(self):
        self.assert_covered(self.form(size=12))

    def test_form_in_large_text(self):
        self.assert_covered(self.form(size=28))

    def test_terminal(self):
        screen = (Screen(DARK, 16)
                  .line(80, "$ ssh ", "admin@192.168.1.10")
                  .line(120, "API key ", "sk-test4Fq9Zr2Lm8Xv1Bn7Tc3Wd")
                  .line(160, "ether ", "00:1a:2b:3c:4d:5e")
                  .line(200, "tenant ", "3f2504e0-4f89-11d3-9a0c-0305e82c3301")
                  .line(240, "Product Key: ", "QX7R2-MN4KD-8HT3V-PL9WC-Z5BGA")
                  .line(280, "$ echo done"))
        self.assert_covered(screen)

    def test_spreadsheet_cells(self):
        screen = Screen(size=13)
        people = ("w.breen", "barney.calhoun", "gordon.freeman", "isaac.kleiner",
                  "eli.vance", "judith.mossman", "a.shephard", "colette.green")
        for row, name in enumerate(people):
            y = 100 + row * 22
            screen.line(y, f"{4100 + row}", x=60)
            screen.line(y, "", f"{name}@example.com", x=180)
            screen.line(y, "Research", x=520)
        for row in range(len(people) + 1):
            screen.grid(40, 82 + row * 22, 640, 1)
        for x in (40, 170, 510, 680):
            screen.grid(x, 82, 1, len(people) * 22)
        self.assert_covered(screen)

    # KNOWN GAP: when most of an address is hidden, what is left ("jane.do")
    # no longer looks like one, and each picture is scanned on its own. Fixing
    # it means carrying blur areas from step to step (planned for v1.39.0).
    @unittest.expectedFailure
    def test_menu_over_part_of_the_line(self):
        """An open menu leaves only the start of each secret showing."""
        screen = (self.form()
                  .cover(260, 96, 300, 170, "Undo   Ctrl+Z"))
        self.assert_covered(screen)

    def test_ordinary_text_is_left_alone(self):
        screen = Screen()
        for y, text in ((80, "Open the View menu and choose Zoom."),
                        (120, "Version 1.38.1 was installed on 2027-01-01."),
                        (160, "Meeting room B, second floor, 14:30."),
                        (200, "Save your changes, then restart the program."),
                        (240, "Step 5 of 9 at 00:00:26.350, stable 00:00:19.000"),
                        (280, "Timecode 01:02:03:04, started 9:41:07 PM")):
            screen.line(y, text)
        png = screen.render(self.tmp, "ordinary")
        found = redact.scan_image(TESSERACT, png, WIDTH, HEIGHT, ffmpeg=FFMPEG)
        self.assertEqual(found, [], "ordinary text was blurred")


class AddressPatternTests(unittest.TestCase):
    """The IPv6 pattern (needs no Tesseract)."""

    def reasons(self, text):
        line = [(w, [i * 100, 10, 90, 12]) for i, w in enumerate(text.split())]
        return [r["reason"] for r in redact.find_sensitive([line], 2000, 100)]

    def test_addresses(self):
        for text in ("2001:0db8:85a3:0000:0000:8a2e:0370:7334", "2001:db8::8a2e:370:7334",
                     "fe80::1c2b:3d4e:5f60:7182", "gateway fe80:: up"):
            with self.subTest(text=text):
                self.assertIn("IPv6 address", self.reasons(text))

    def test_a_mac_address_with_a_reading_mistake(self):
        for text in ("00:1a:2b:3c:4d:5e", "00:1la:2b:3c:4d:5e", "0@:1A-2B-3C-4D-5E"):
            with self.subTest(text=text):
                self.assertTrue(self.reasons(text), "not blurred")   # either pattern

    def test_times_are_not_addresses(self):
        for text in ("00:00:26.350", "at 9:41:07 PM", "01:02:03:04", "7:00:15.", "std::string"):
            with self.subTest(text=text):
                self.assertEqual(self.reasons(text), [])


class RejoinTests(unittest.TestCase):
    """Addresses that OCR read as two words (needs no Tesseract)."""

    def joined(self, *words):
        line = [(w, [i * 100, 10, 90, 12]) for i, w in enumerate(words)]
        return [w for w, _box in redact.rejoin(line)]

    def test_split_addresses_are_put_together(self):
        for words in (("jane.doe@example.", "com"), ("jane.doe@", "example.com"),
                      ("jane.doe@example", ".com"), ("x@mail.example.", "org"),
                      ("10.20.", "30.40"), ("3f2504e0-4f89-11d3-9a0c", "-0305e82c3301"),
                      ("QX7R2-MN4KD-", "8HT3V")):
            with self.subTest(words=words):
                self.assertEqual(self.joined(*words), ["".join(words)])

    def test_the_end_of_a_sentence_stays_apart(self):
        for words in (("x@example.com.", "Then"), ("Version", "1.38.", "Open"),
                      ("see", "x@example.com", "today"), ("Windows-11", "-Verbose"),
                      ("built", "-1")):
            with self.subTest(words=words):
                self.assertEqual(self.joined(*words), list(words))

    def test_the_joined_box_covers_both_words(self):
        self.assertEqual(redact.rejoin([("a@b.", [10, 5, 20, 10]), ("com", [34, 6, 30, 11])]),
                         [("a@b.com", [10, 5, 54, 12])])


if __name__ == "__main__":
    unittest.main()
