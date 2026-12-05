#!/usr/bin/env python3
#
# test_website.py
# 2026-12-03
# Version: v1.3.0
#
# PURPOSE:
# Tests for the website build (website/build.py): every menu page is built
# with the shared header, the links between pages and to their pictures
# exist, the download links name the release asked for, and the addresses
# of the old single-page site still lead somewhere. Also the ILHS website
# baseline: the shared header and footer, self-hosted fonts and no
# third-party requests, security.txt, and version.json.

import importlib.util
import json
import re
import tempfile
import unittest
from unittest import mock
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("website_build", ROOT / "website" / "build.py")
build = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build)

# The repositories step of the workflow adds this file to the same folder
ADDED_BY_WORKFLOW = ("ilhs-archive-key.asc",)


class WebsiteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.site = Path(cls.tmp.name)
        cls.problems = build.build(cls.site, "9.8.7", ADDED_BY_WORKFLOW, "2026-11-22")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def page(self, rel):
        return (self.site / rel).read_text(encoding="utf-8")

    def test_every_link_between_pages_exists(self):
        self.assertEqual(self.problems, [])

    def test_one_page_per_menu_link_with_the_shared_menu(self):
        for slug in ("features", "steps-recorder", "requirements", "download", "for-it"):
            text = self.page(f"{slug}/index.html")
            self.assertIn(f'<a href="../{slug}/" aria-current="page">', text)
            self.assertIn('href="../download/"', text)
            self.assertIn('<link rel="canonical" href="https://screencap.ilhs.app/' + slug + '/">', text)
        self.assertIn('<a href="download/">Download</a>', self.page("index.html"))
        self.assertIn('content="noindex"', self.page("404.html"))
        # the credits page is linked from every page's footer
        self.assertIn("Valve Corporation", self.page("credits/index.html"))
        self.assertIn('href="../credits/">Credits</a>', self.page("features/index.html"))

    def test_download_links_name_the_release(self):
        text = self.page("download/index.html")
        links = re.findall(r'href="(https://github.com/[^"]+/releases/download/[^"]+)"', text)
        self.assertEqual(len(links), 8)
        for link in links:
            self.assertIn("/releases/download/v9.8.7/", link)
            self.assertIn("9.8.7", link.rsplit("/", 1)[1])
        self.assertNotIn("{{", text)

    def test_a_broken_link_is_reported(self):
        (self.site / "features" / "extra.html").write_text(
            '<a href="../nowhere/">x</a><a href="../download/#nowhere">y</a>', encoding="utf-8")
        try:
            problems = build.check_links(self.site, ADDED_BY_WORKFLOW)
        finally:
            (self.site / "features" / "extra.html").unlink()
        self.assertEqual(len(problems), 2)
        self.assertIn("../nowhere/", problems[0] + problems[1])

    def test_old_single_page_addresses_still_lead_somewhere(self):
        # ilhs.app and older links point at sections of the old page
        script = (ROOT / "website" / "assets" / "site.js").read_text(encoding="utf-8")
        for section in ("install", "install-windows", "install-linux", "install-mac",
                        "features", "psr", "requirements", "it"):
            self.assertRegex(script, rf"'{section}': '[a-z-]+/(#[a-z]+)?'")
        for target in re.findall(r"': '([a-z-]+)/(?:#([a-z]+))?'", script):
            page = self.page(f"{target[0]}/index.html")
            if target[1]:
                self.assertIn(f'id="{target[1]}"', page)
        self.assertIn('id="how"', self.page("index.html"))

    def test_sizes_follow_the_shared_sizing_spec(self):
        # The ILHS Shared Sizing Spec block is copied in unchanged, and no
        # text size is written in px (it would not follow the browser's
        # text size setting)
        css = (ROOT / "website" / "assets" / "site.css").read_text(encoding="utf-8")
        start = css.index("/* ILHS Shared Sizing Spec v")
        end = css.index(" end */", start)
        self.assertLess(start, end)
        self.assertIn("--wrap-max: 75rem;", css[start:end])
        rest = css[:start] + css[end:]
        self.assertNotRegex(rest, r"font(-size)?:[^;}]*\d+px")
        # ...and exactly as pinned: a changed block stops the build
        build.check_sizing()
        with mock.patch.object(build, "SIZING_PIN", self.site / "pin.css"):
            (self.site / "pin.css").write_text(css[start:end].replace("75rem", "70rem") + " end */",
                                               encoding="utf-8")
            with self.assertRaises(build.BuildError):
                build.check_sizing()

    def test_shared_header_and_footer(self):
        for rel in ("index.html", "download/index.html", "404.html"):
            text = self.page(rel)
            self.assertIn('<a class="skip" href="#main">Skip to Content</a>', text)
            self.assertIn('<main id="main">', text)
            self.assertIn("<summary>Menu</summary>", text)     # phones: menu button, one header row
            self.assertIn("Version 9.8.7, built ", text)
            self.assertRegex(text, r"built \d{4}-\d{2}-\d{2} \d{2}:\d{2} [A-Z]{3,4}<")
            self.assertIn('<strong class="foot-tag">FOSS For All</strong>', text)
            self.assertIn("Copyright (c) 2026 ILHS Software, LLC", text)
            self.assertIn('href="mailto:info@ilhs.app">info@ilhs.app</a>', text)
            self.assertIn(">Source code on GitHub</a>", text)

    def test_nothing_loads_from_a_third_party(self):
        # fonts are self-hosted; links to other sites are plain links, never resources
        for page in self.site.rglob("*.html"):
            text = page.read_text(encoding="utf-8")
            self.assertNotRegex(text, r"<(?:link rel=\"(?:stylesheet|preload|icon)\"|script|img|iframe)[^>]*(?:href|src)=\"(?:https?:)?//",
                                page.name)
        css = (self.site / "assets" / "site.css").read_text(encoding="utf-8")
        self.assertNotIn("googleapis", css)
        self.assertNotRegex(css, r"url\((?:https?:)?//")
        for font in re.findall(r'url\("(fonts/[^"]+)"\)', css):
            self.assertTrue((self.site / "assets" / font).is_file(), font)

    def test_security_txt_robots_and_version_file(self):
        txt = self.page(".well-known/security.txt")
        self.assertIn("Canonical: https://screencap.ilhs.app/.well-known/security.txt", txt)
        self.assertRegex(txt, r"Expires: 20\d\d-\d\d-\d\dT")
        self.assertIn("User-agent: *", self.page("robots.txt"))
        self.assertEqual(json.loads(self.page("version.json")),
                         {"version": "9.8.7", "released": "2026-11-22"})

    def test_bad_version_or_page_is_an_error(self):
        with self.assertRaises(build.BuildError):
            build.render("1.2")
        self.assertEqual(build.release_version().count("."), 2)


if __name__ == "__main__":
    unittest.main()
