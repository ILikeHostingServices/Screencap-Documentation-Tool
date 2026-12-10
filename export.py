#!/usr/bin/env python3
#
# export.py
# 2026-12-10
# Version: v1.6.1
#
# PURPOSE:
# Turns a recording's saved steps into a finished document: a single
# self-contained HTML file (images embedded), a Word .docx (via Pandoc), a
# PDF (printed by a headless Microsoft Edge, Google Chrome, or Chromium), or
# a PowerPoint .pptx (written by pptxwriter.py, no other program needed).
# Each document starts with a header block: title, version, date, author,
# and optionally a company logo. Word exports can use a Word template (a
# "reference document": its fonts, colors, margins, and page header and
# footer are applied).
#
# Exports use the blurred screenshots. The unblurred set can be exported on
# request; those files get "UNREDACTED" in the name and a warning inside.

import base64
import html
import os
import re
import shutil
import subprocess
import sys
import tempfile
import logging
from pathlib import Path

import clips
import pptxwriter
import region
import stepdoc
from i18n import N_, UserError

NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
EXPORT_DIR = "export"
FORMATS = ("html", "docx", "pdf", "pptx")
TOOL_NAME = "ScreenCap Docs"
LOGO_TYPES = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
              ".gif": "image/gif", ".svg": "image/svg+xml"}
LOGO_HEIGHT = 56          # px in HTML and PDF
LOGO_WORD_WIDTH = "1.6in"

PANDOC_MISSING_HELP = N_(
    "Pandoc was not found, so Word export is unavailable. Install it with:\n"
    "  Windows 11:  winget install --id JohnMacFarlane.Pandoc -e\n"
    "  Linux:       sudo apt install pandoc\n"
    "  macOS:       brew install pandoc")
BROWSER_MISSING_HELP = N_(
    "No Microsoft Edge, Google Chrome, or Chromium was found, so PDF export is "
    "unavailable. Windows 11 includes Edge; on Linux install Chromium, or open "
    "the HTML export in any browser and print it to PDF.")


# ---------------------------------------------------------------------------
# Finding the helper programs
# ---------------------------------------------------------------------------

def find_pandoc(explicit=None):
    if explicit:
        return explicit if Path(explicit).is_file() else None
    found = shutil.which("pandoc")
    if found:
        return found
    if os.name == "nt":
        for base in (os.environ.get("LOCALAPPDATA"), os.environ.get("ProgramFiles")):
            if base and (Path(base) / "Pandoc" / "pandoc.exe").is_file():
                return str(Path(base) / "Pandoc" / "pandoc.exe")
    return None


def find_browser(explicit=None):
    """A Chromium-based browser that can print HTML to PDF without a window."""
    explicit = explicit or os.environ.get("SCREENCAP_BROWSER")
    if explicit:
        return explicit if Path(explicit).is_file() else None
    candidates = []
    if os.name == "nt":
        for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"),
                     os.environ.get("LOCALAPPDATA")):
            if base:
                candidates += [Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
                               Path(base) / "Google" / "Chrome" / "Application" / "chrome.exe"]
    elif sys.platform == "darwin":
        for app in ("Microsoft Edge", "Google Chrome", "Chromium"):
            candidates.append(Path(f"/Applications/{app}.app/Contents/MacOS/{app}"))
    else:
        for name in ("microsoft-edge", "google-chrome", "google-chrome-stable",
                     "chromium", "chromium-browser"):
            found = shutil.which(name)
            if found:
                return found
    for c in candidates:
        if c.is_file():
            return str(c)
    return None


# ---------------------------------------------------------------------------
# Document content
# ---------------------------------------------------------------------------

def metadata(doc):
    meta = doc.get("document", {})
    return {
        "title": meta.get("title") or Path(doc.get("source_video", "Steps")).stem,
        "version": meta.get("version") or "v1.0.0",
        "author": meta.get("author") or "",
        "date": region.format_date(),
    }


def safe_name(title):
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]+', "_", title).strip(" .")
    return name or "steps"


def image_path(out_dir, step, unredacted):
    folder = Path(out_dir) / stepdoc.UNREDACTED_DIR if unredacted else Path(out_dir)
    path = folder / step["file"]
    if not path.is_file():
        raise UserError(N_("Screenshot {name} is missing. Save the steps in the Steps "
                           "tab (or reprocess) and export again."), name=path.name)
    return path


def check_logo(logo):
    """The logo as a Path, or None. Raises RuntimeError for a missing file or
    a picture type that the documents cannot show."""
    if not logo:
        return None
    logo = Path(logo)
    if not logo.is_file():
        raise UserError(N_("The logo {path} was not found. Choose it again under Logo "
                           "and Template, or clear it."), path=logo)
    if logo.suffix.lower() not in LOGO_TYPES:
        raise UserError(N_("The logo must be a PNG, JPG, GIF, or SVG picture, not {name}."),
                        name=logo.name)
    return logo


def check_template(template):
    if not template:
        return None
    template = Path(template)
    if not template.is_file():
        raise UserError(N_("The Word template {path} was not found. Choose it again under "
                           "Logo and Template, or clear it."), path=template)
    if template.suffix.lower() != ".docx":
        raise UserError(N_("The Word template must be a .docx file, not {name}."),
                        name=template.name)
    return template


def create_template(dest, pandoc=None):
    """Write Pandoc's default Word template to dest, to edit in Word (change
    the styles, add a logo to the page header) and then use for exports."""
    pandoc = pandoc or find_pandoc()
    if not pandoc:
        raise UserError(PANDOC_MISSING_HELP)
    dest = Path(dest)
    with tempfile.TemporaryDirectory(prefix="screencap_template_") as tmp:
        tmp_file = Path(tmp) / "template.docx"
        _run([pandoc, "-o", str(tmp_file), "--print-default-data-file", "reference.docx"],
             "Pandoc")
        shutil.copyfile(tmp_file, dest)
    return dest


def warning_text():
    return ("UNREDACTED COPY: these screenshots are not blurred and may show passwords, "
            "keys, or internal addresses. Do not publish or share this document.")


def build_html(out_dir, doc, unredacted=False, embed=True, logo=None):
    meta = metadata(doc)
    e = html.escape
    logo = check_logo(logo)
    parts = [
        "<!DOCTYPE html>", '<html lang="en">', "<head>", '<meta charset="utf-8">',
        f"<title>{e(meta['title'])}</title>",
        "<style>",
        "body{font-family:Segoe UI,Arial,Helvetica,sans-serif;color:#1b1b1b;max-width:960px;"
        "margin:24px auto;padding:0 16px;line-height:1.45}",
        "header{border-bottom:2px solid #2563eb;margin-bottom:24px;padding-bottom:8px;"
        "display:flex;align-items:center;gap:20px}",
        f"header img.logo{{max-height:{LOGO_HEIGHT}px;max-width:240px;border:0}}",
        "h1{margin:0 0 8px}.meta{color:#555;font-size:0.95em}",
        ".warn{background:#fdecea;border:1px solid #e53935;color:#8e1b17;padding:10px;"
        "margin:12px 0;font-weight:bold}",
        "section.step{margin:0 0 28px;page-break-inside:avoid;break-inside:avoid}",
        "h2{font-size:1.15em;margin:0 0 8px}.time{color:#777;font-weight:normal;font-size:0.85em}",
        "img{max-width:100%;border:1px solid #ccc}",
        "img.clip{display:block;margin-top:8px}",
        "p.caption{margin:8px 0 0;white-space:pre-wrap}",
        "footer{color:#888;font-size:0.8em;border-top:1px solid #ddd;margin-top:32px;padding-top:8px}",
        "</style>", "</head>", "<body>", "<header>",
    ]
    if logo:
        mime = LOGO_TYPES[logo.suffix.lower()]
        data = base64.b64encode(logo.read_bytes()).decode("ascii")
        parts.append(f'<img class="logo" src="data:{mime};base64,{data}" alt="Logo">')
    parts += [
        "<div>",
        f"<h1>{e(meta['title'])}</h1>",
        f'<div class="meta">Version {e(meta["version"])} &middot; {e(meta["date"])}'
        + (f" &middot; {e(meta['author'])}" if meta["author"] else "") + "</div>",
        "</div>",
        "</header>",
    ]
    if unredacted:
        parts.append(f'<div class="warn">{e(warning_text())}</div>')
    for i, step in enumerate(doc["steps"], 1):
        img = image_path(out_dir, step, unredacted)
        if embed:
            mime = "image/jpeg" if img.suffix.lower() == ".jpg" else "image/png"
            src = f"data:{mime};base64,{base64.b64encode(img.read_bytes()).decode('ascii')}"
        else:
            src = img.as_uri()
        parts += ['<section class="step">',
                  f'<h2>Step {i} <span class="time">({stepdoc.fmt_ts(step["time"])})</span></h2>',
                  f'<img src="{src}" alt="{e(stepdoc.alt_text(step, i), quote=True)}">']
        clip = clips.clip_path(out_dir, step)
        if clip:
            gif = (f"data:image/gif;base64,{base64.b64encode(clip.read_bytes()).decode('ascii')}"
                   if embed else clip.as_uri())
            parts.append(f'<img class="clip" src="{gif}" alt="Animated clip of step {i}">')
        caption = (step.get("caption") or "").strip()
        if caption:
            parts.append(f'<p class="caption">{e(caption)}</p>')
        parts.append("</section>")
    # The recording's file name is left out: it can reveal internal names
    parts += [f"<footer>Created with {TOOL_NAME}</footer>",
              "</body>", "</html>"]
    return "\n".join(parts)


def build_markdown(out_dir, doc, unredacted=False, logo=None):
    """Pandoc Markdown with a metadata block, for the Word export. With a
    logo, the title block is written in the document itself (with Word's
    Title, Subtitle, Author, and Date styles) so the logo can go above it."""
    meta = metadata(doc)
    logo = check_logo(logo)

    def yaml(value):
        return '"' + value.replace("\\", "\\\\").replace('"', '\\"') + '"'

    def styled(style, text):
        return [f'::: {{custom-style="{style}"}}', md_escape(text), ":::", ""]

    if logo:
        lines = ["---", f"title-meta: {yaml(meta['title'])}", "---", "",
                 f"![]({logo.as_posix()}){{width={LOGO_WORD_WIDTH}}}", ""]
        lines += styled("Title", meta["title"])
        lines += styled("Subtitle", "Version " + meta["version"])
        if meta["author"]:
            lines += styled("Author", meta["author"])
        lines += styled("Date", meta["date"])
    else:
        lines = ["---", f"title: {yaml(meta['title'])}",
                 f"subtitle: {yaml('Version ' + meta['version'])}",
                 f"date: {yaml(meta['date'])}"]
        if meta["author"]:
            lines.append(f"author: {yaml(meta['author'])}")
        lines += ["---", ""]
    if unredacted:
        lines += [f"**{warning_text()}**", ""]
    for i, step in enumerate(doc["steps"], 1):
        img = image_path(out_dir, step, unredacted).as_posix()
        alt = stepdoc.markdown_alt(stepdoc.alt_text(step, i))
        lines += [f"## Step {i}", "", f"![{alt}]({img}){{width=100%}}", ""]
        clip = clips.clip_path(out_dir, step)
        if clip:
            lines += [f"![Animated clip of step {i}]({clip.as_posix()}){{width=100%}}", ""]
        caption = (step.get("caption") or "").strip()
        if caption:
            lines += [md_caption(caption), ""]
    return "\n".join(lines)


def md_caption(caption):
    """A caption for the Word export, shown exactly as typed (like the HTML,
    PDF, and PowerPoint exports): Markdown characters are escaped, so text
    read from the screen cannot add formatting, links, or raw Word markup,
    and each line break is kept."""
    lines = [md_escape(line.strip()) for line in caption.splitlines() if line.strip()]
    return "\\\n".join(lines)


def build_pptx(out_dir, doc, dest, unredacted=False, logo=None):
    """A PowerPoint presentation: a title slide, then one slide per step
    (and one more for a step's animated clip). Narration goes in the speaker
    notes."""
    meta = metadata(doc)
    if logo is not None and logo.suffix.lower() not in pptxwriter.IMAGE_TYPES:
        logging.getLogger("screencap").warning(
            "PowerPoint cannot show the %s logo; it is left out (use a PNG, JPG, or GIF).",
            logo.suffix.lower().lstrip(".").upper())
        logo = None
    deck = pptxwriter.Deck()
    pptxwriter.title_slide(deck, meta, logo=logo, warning=warning_text() if unredacted else None)
    for i, step in enumerate(doc["steps"], 1):
        img = image_path(out_dir, step, unredacted)
        notes = (step.get("narration") or "").strip() or None
        pptxwriter.step_slide(deck, i, stepdoc.fmt_ts(step["time"]), img, stepdoc.alt_text(step, i),
                        step.get("caption"), notes=notes, logo=logo)
        clip = clips.clip_path(out_dir, step)
        if clip:
            pptxwriter.step_slide(deck, i, None, clip, f"Animated clip of step {i}", None, logo=logo,
                            heading=f"Step {i}: animation")
    return deck.write(dest, title=meta["title"], author=meta["author"])


# ---------------------------------------------------------------------------
# Export
# ---------------------------------------------------------------------------

def md_escape(text):
    """Text that Markdown shows exactly as typed."""
    return re.sub(r"([\\`*_{}\[\]()#+\-.!<>|~^$])", r"\\\1", text)


def export(out_dir, doc, fmt, unredacted=False, pandoc=None, browser=None, logo=None,
           template=None):
    """Write one export and return its path. logo: a picture shown at the top
    of the document. template: a Word .docx whose styles, margins, and page
    header and footer are used for the Word export."""
    out_dir = Path(out_dir)
    logo = check_logo(logo)
    template = check_template(template) if fmt == "docx" else None
    if unredacted and not (out_dir / stepdoc.UNREDACTED_DIR).is_dir():
        raise UserError(N_("There are no unblurred screenshots for this recording "
                           "(blurring is off, so the normal export already shows "
                           "everything)."))
    dest_dir = out_dir / EXPORT_DIR
    dest_dir.mkdir(exist_ok=True)
    stem = safe_name(metadata(doc)["title"]) + ("-UNREDACTED" if unredacted else "")
    dest = dest_dir / f"{stem}.{fmt}"

    if fmt == "html":
        dest.write_text(build_html(out_dir, doc, unredacted, logo=logo), encoding="utf-8")
    elif fmt == "docx":
        pandoc = pandoc or find_pandoc()
        if not pandoc:
            raise UserError(PANDOC_MISSING_HELP)
        with tempfile.TemporaryDirectory(prefix="screencap_export_") as tmp:
            md = Path(tmp) / "steps.md"
            md.write_text(build_markdown(out_dir, doc, unredacted, logo=logo), encoding="utf-8")
            # no implicit figures: the alt text would also be printed as a caption
            cmd = [pandoc, str(md), "-f", "markdown-implicit_figures", "-o", str(dest),
                   f"--resource-path={out_dir}"]
            if template:
                cmd.append(f"--reference-doc={template}")
            _run(cmd, "Pandoc")
    elif fmt == "pptx":
        build_pptx(out_dir, doc, dest, unredacted, logo=logo)
    elif fmt == "pdf":
        browser = browser or find_browser()
        if not browser:
            raise UserError(BROWSER_MISSING_HELP)
        with tempfile.TemporaryDirectory(prefix="screencap_export_") as tmp:
            page = Path(tmp) / "steps.html"
            page.write_text(build_html(out_dir, doc, unredacted, logo=logo), encoding="utf-8")
            if dest.exists():
                dest.unlink()
            cmd = [browser, "--headless=new", "--disable-gpu", "--no-first-run",
                   "--no-pdf-header-footer", "--print-to-pdf-no-header",
                   f"--user-data-dir={Path(tmp) / 'profile'}",
                   f"--print-to-pdf={dest}", page.as_uri()]
            if (hasattr(os, "geteuid") and os.geteuid() == 0) or os.environ.get("SCREENCAP_NO_SANDBOX"):
                # Chromium refuses to run as root, and some Linux CI machines
                # block its sandbox; SCREENCAP_NO_SANDBOX=1 is set only there
                cmd.insert(1, "--no-sandbox")
            _run(cmd, "The browser", timeout=180)
            if not dest.is_file():
                raise UserError(N_("The browser did not produce a PDF."))
    else:
        raise ValueError(f"Unknown export format: {fmt}")
    return dest


def _run(cmd, what, timeout=300):
    try:
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                             errors="replace", stdin=subprocess.DEVNULL,
                             creationflags=NO_WINDOW, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"{what} did not finish within {timeout // 60} minutes "
                           "and was stopped.") from None
    if res.returncode != 0:
        raise RuntimeError(f"{what} failed: {res.stderr.strip()[-400:]}")
    return res
