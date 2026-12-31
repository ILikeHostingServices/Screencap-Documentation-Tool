#!/usr/bin/env python3
#
# gui_shots.py
# 2026-12-31
# Version: v1.5.1
#
# PURPOSE:
# Opens the GUI on the three demo recordings made by make_screenshots.sh
# (made-up sample data from sample_data/: Gordon Freeman's onboarding web
# form and staff directory entry at the Black Mesa Research Facility, and a
# Harris & Thompson partner's tax portal login saved in KeePassXC)
# and takes the store screenshots: the Steps tab, the Annotate menu, the
# Record window, the dark theme, a recording in progress, and the update
# window (as a user of the previous release sees this one). Also exports
# the web form steps as HTML and the KeePassXC steps as PowerPoint (with a
# made-up logo) for the document screenshots. Run by make_screenshots.sh.
#
# Before the pictures, the steps are tidied as a person would before
# publishing (see tidy below): repeats deleted, blank or misread captions
# written, and clipped or oversized red boxes switched off. No blur boxes
# are added: every blur in a picture is the app's own.
#
# Usage: gui_shots.py DEMO_DOCUMENTS_FOLDER OUTPUT_FOLDER

import os
import subprocess
import sys
import tempfile
import time
from importlib.machinery import SourceFileLoader
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
D = Path(sys.argv[1])
OUT = Path(sys.argv[2])
OUT.mkdir(parents=True, exist_ok=True)
sys.path.insert(0, str(ROOT))
prof = Path(tempfile.mkdtemp())
os.environ["APPDATA"] = os.environ["XDG_CONFIG_HOME"] = str(prof)
os.environ["SCREENCAP_NO_UPDATE_CHECK"] = "1"
import tkinter as tk  # noqa: E402
from tkinter import ttk  # noqa: E402
gui = SourceFileLoader("screencap_gui", str(ROOT / "screencap_gui.pyw")).load_module()
root = tk.Tk(className="ScreencapDocTool"); gui.set_window_icon(root)
app = gui.App(root); app.open_path = lambda p: None
root.geometry("1560x900+18+36")
def pump(s=0.3):
    end = time.monotonic() + s
    while time.monotonic() < end: root.update(); time.sleep(0.02)
def shot(name): pump(0.8); subprocess.run(["import", "-window", "root", str(OUT / f"{name}.png")]); print("shot", name, flush=True)
def widgets(w):
    yield w
    for c in w.winfo_children(): yield from widgets(c)
def menubutton(text):
    return next(w for w in widgets(root) if isinstance(w, ttk.Menubutton) and w.cget("text") == text)
def click(w):
    root.update_idletasks()
    subprocess.run(["xdotool", "mousemove", str(w.winfo_rootx() + w.winfo_width() // 2),
                    str(w.winfo_rooty() + w.winfo_height() // 2), "click", "1"])
app.v_source.set(str(D / "Recordings")); app.v_output.set(str(D / "Output"))
app.refresh_videos(); pump(1)
ed = app.editor
TITLES = {"Fill in the onboarding form": "Onboard a new employee (HR web form)",
          "Add to the staff directory": "Add a new employee to the staff directory",
          "Save a login in KeePassXC": "Save the federal tax portal login in KeePassXC"}
def open_recording(name):
    """Show the steps of the recording called name, with its document title."""
    iid = next(i for i, (video, _) in app.videos.items() if video.stem == name)
    app.tree.selection_set(iid); pump(); app.show_steps(); pump(1)
    if ed.v_doc_title.get() != TITLES[name]:
        ed.v_doc_title.set(TITLES[name]); ed.v_doc_version.set("v1.0.0"); ed.v_doc_author.set("ILHS")
        ed.save(wait=True); pump(1)
def tidy(name):
    """Tidy the recording's steps as a person would before publishing: delete
    the steps that show nothing new, write the captions the first draft left
    blank or misread, and switch off a red box that is cut off by the crop or
    covers much of the picture."""
    open_recording(name)
    steps = ed.doc["steps"]
    # The empty desktop, recorded after the demo closed its app
    if not steps[-1].get("actions") and abs(steps[-1].get("still_to", 0) - ed.doc["duration"]) < 0.5:
        del steps[-1]
    # The screen before the app had drawn its window
    if not steps[0].get("actions"):
        del steps[0]
    # A repeat of the saved sheet
    if name == "Add to the staff directory" and not steps[-1].get("actions"):
        del steps[-1]
    for st in steps:
        clicked = [(a["x"], a["y"]) for a in st.get("actions") or [] if a["type"] == "click"]
        key = clicked[-1] if clicked else None if st is steps[-1] else "between"
        caption = CAPTIONS[name].get(key)
        if caption and (clicked or not st.get("caption")):
            st["caption"], st["caption_auto"] = caption, False
    cx, cy, cw, ch = ed.doc["crop"]
    for st in steps:
        if not st.get("change_box"):
            continue
        x, y, w, h = st["change_box"]
        edge = 6    # room for the box's own line
        inside = x >= cx + edge and y >= cy + edge and x + w <= cx + cw - edge and y + h <= cy + ch - edge
        if not inside or w * h > MAX_BOX * cw * ch:
            st["highlight"] = False
    ed.set_dirty(); ed.save(wait=True); pump(1)
    ed.reload(); pump(1)             # the list of steps too
MAX_BOX = 0.35                          # of the picture
# By the last place clicked in the step (see the demos). For a step with no
# click and a blank caption: None if it is the last one, else "between"
CAPTIONS = {
    "Save a login in KeePassXC": {
        (800, 536): 'Click "Create new database".',
        (1044, 670): 'Click next to "Database Name", press Ctrl+A, type the text, then click "Continue".',
        (445, 182): 'Click the "Add a new entry" button.',
        (600, 316): "Type the entry's title, username, and password.",
        None: "The login is now saved in the database.",
        "between": "The new, empty database opens.",
    },
    "Add to the staff directory": {
        (75, 237): 'Click the first empty cell under "Last name".',
        (75, 152): 'Click the "Last name" heading.',
    },
    "Fill in the onboarding form": {
        (373, 618): 'Tick "grp_research_lvl3".',
        (326, 681): 'Tick the other two groups, then click "Submit".',
        None: "Check the confirmation that the request was submitted.",
    },
}
for name in TITLES:
    tidy(name)
open_recording("Save a login in KeePassXC")
def goto(caption_start, fallback):
    """Show the step whose caption starts with caption_start (else step
    number fallback): the steps can differ a little between recordings."""
    steps = ed.doc["steps"]
    want = next((i for i, st in enumerate(steps) if st.get("caption", "").startswith(caption_start)),
                min(fallback, len(steps)) - 1)
    ed.step_by(want - (ed.current_index() or 0)); pump(0.5)
goto('Click next to "Confirm password"', 5)           # the typed password, blurred
ed.v_view.set("final"); ed.on_select(); pump(2.5)
shot("01-steps-editor")
# Annotations on the finished web form (points in recording pixels)
open_recording("Fill in the onboarding form")
goto("Tick the other two groups", len(ed.doc["steps"]) - 1)
st = ed.current_step()
# Take the click rings off (as with Annotate > Edit or Remove): three of them
# would cover the checkbox labels, and the arrow already points at Submit
st["annotations"] = [a for a in st.get("annotations") or [] if a["kind"] != "click"]
st["annotations"].extend([
    {"kind": "number", "at": [236, 681], "n": 1},
    {"kind": "arrow", "from": [600, 765], "to": [340, 706]},
    {"kind": "text", "at": [610, 750], "text": "Check every field, then submit"}])
ed.set_dirty(); ed.save(wait=True); pump(1)
ed.v_view.set("final"); ed.on_select(); pump(2.5)
click(menubutton("Annotate")); pump(1)
shot("02-annotate-menu")
subprocess.run(["xdotool", "key", "Escape"]); pump(0.5)
# Record window
app.start_recording(); pump(1.5)
shot("03-record-window")
dlg = next(w for w in root.winfo_children() if isinstance(w, gui.gui_recorder.RecordDialog)); dlg.destroy(); pump()
# Dark theme, the finished step
app.set_theme("dark"); pump(1)
# The submitted web form, its email address blurred by the app itself
open_recording("Fill in the onboarding form")
goto("Check the confirmation", len(ed.doc["steps"]))
if not ed.current_step().get("auto_redactions"):
    sys.exit("04-dark-theme: the email address was not blurred automatically")
# The red box would run through the last word of the confirmation
ed.current_step()["highlight"] = False
ed.set_dirty(); ed.save(wait=True); pump(1)        # the status bar names this one
ed.v_view.set("final"); ed.on_select(); pump(2.5)
shot("04-dark-theme")
app.set_theme("light"); pump(1)
# The update window, as someone on the previous release sees this release
import gui_help  # noqa: E402
import updates  # noqa: E402
import version  # noqa: E402
from unittest import mock  # noqa: E402
notes = (ROOT / ".github" / "releases" / f"v{version.RELEASE}.md").read_text(encoding="utf-8")
new = version.RELEASE
major, minor, patch = (int(n) for n in new.split("."))
previous = f"{major}.{minor}.{patch - 1}" if patch else f"{major}.{minor - 1}.0"
with mock.patch.object(updates, "can_install", return_value=True), \
        mock.patch.object(updates, "install_scope", return_value="ALLUSERS"), \
        mock.patch.object(gui_help.version, "RELEASE", previous):
    upd = gui_help.UpdateDialog(app, {"version": new, "url": updates.LATEST_URL,
                                      "published": version.RELEASE_DATE,
                                      "notes": notes.split("\n", 2)[2], "assets": {}})
    pump(1.5)
    # Just the window and the frame openbox drew around it
    subprocess.run(["import", "-window", upd.wm_frame(), str(OUT / "08-update.png")])
    print("shot 08-update", flush=True)
    upd.destroy(); pump()
# Recording in progress: the web form on screen, the Recording window in the corner
wiz = subprocess.Popen([sys.executable, str(HERE / "web_demo.py"), "--static"])
pump(4)
# The whole window on the screen: openbox adds a title bar and a border
win = subprocess.run(["xdotool", "search", "--onlyvisible", "--name", "New Employee Onboarding"],
                     capture_output=True, text=True).stdout.split()[0]
subprocess.run(["xdotool", "windowsize", win, "1598", "946", "windowmove", win, "1", "20"])
pump(1)
app.start_recording(); pump(1)
dlg = next(w for w in root.winfo_children() if isinstance(w, gui.gui_recorder.RecordDialog))
dlg.v_mic.set(gui.gui_recorder.NO_MIC); dlg.start()
end = time.monotonic() + 20
while not (app.recording and app.recording.rec and app.recording.rec.recording()) and time.monotonic() < end:
    pump(0.2)
pump(4.2)
shot("05-recording")
app.recording.discard(); pump(1)
wiz.terminate(); wiz.wait(10)
root.deiconify(); pump(1)
import export  # noqa: E402
open_recording("Fill in the onboarding form")
html = export.export(ed.out_dir, ed.doc, "html")
(OUT / "export.path").write_text(str(html))
logo = OUT.parent / "demo-logo.png"
import annotate  # noqa: E402
font = annotate.find_font()
font_opt = f"fontfile={annotate.filter_path(font)}:" if font else ""
open_recording("Save a login in KeePassXC")
subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=0x1f3a5f:s=560x120",
                "-vf", f"drawtext={font_opt}text='HARRIS & THOMPSON':fontcolor=white:fontsize=40:"
                "x=(w-text_w)/2:y=(h-text_h)/2", "-frames:v", "1", str(logo)], check=True)
ed.doc["steps"][0]["narration"] = "Open KeePassXC from the applications menu."
deck = export.export(ed.out_dir, ed.doc, "pptx", logo=logo)
logo.unlink()
(OUT / "pptx.path").write_text(str(deck))
app.on_close()
