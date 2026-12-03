#!/usr/bin/env python3
#
# gui_bugreport.py
# 2026-12-03
# Version: v1.0.0
#
# PURPOSE:
# Help > Report a Problem: a window to describe what went wrong. It can
# include the end of the app log (with the user's home folder and user name
# taken out) and, if the user asks, a screenshot of the app window. Open on
# GitHub saves everything in a .zip on this computer, copies the report to
# the clipboard, and opens the GitHub issue form in the browser with the
# fields filled in, so the user reviews it, drags the .zip in, and submits.
# Nothing is sent without the user doing that. The work without a window is
# in bugreport.py.

import tkinter as tk
from tkinter import messagebox, ttk

import bugreport
import gui_help
import presets
import version
from i18n import _


class ReportWindow(tk.Toplevel):
    WIDTH = 560

    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        self.title(_("Report a Problem"))
        self.transient(app.root)
        self.minsize(520, 480)
        self.v_summary = tk.StringVar()
        self.v_log = tk.BooleanVar(value=True)
        self.v_shot = tk.BooleanVar(value=False)
        self.shot_reason = bugreport.screenshot_supported()

        body = ttk.Frame(self, padding=(20, 18))
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        body.rowconfigure(4, weight=1)
        ttk.Label(body, text=_("Report a Problem"), style="Heading.TLabel").grid(
            row=0, column=0, sticky="w")
        ttk.Label(body, style="Muted.TLabel", wraplength=self.WIDTH, justify="left", text=_(
            "Open on GitHub opens a new issue in your browser with these details filled in. "
            "Nothing is sent until you submit it there. A .zip with the full report is "
            "saved on this computer for you to attach.")).grid(
            row=1, column=0, sticky="w", pady=(2, 12))

        ttk.Label(body, text=_("Summary")).grid(row=2, column=0, sticky="w")
        self.entry_summary = ttk.Entry(body, textvariable=self.v_summary)
        self.entry_summary.grid(row=3, column=0, sticky="ew", pady=(2, 10))
        what = ttk.Frame(body)
        what.grid(row=4, column=0, sticky="nsew")
        what.columnconfigure(0, weight=1)
        what.rowconfigure(1, weight=2)
        what.rowconfigure(3, weight=1)
        ttk.Label(what, text=_("What happened, and what did you expect?")).grid(
            row=0, column=0, sticky="w")
        self.text_what = tk.Text(what, height=6, wrap="word", undo=True, padx=8, pady=6,
                                 font="TkDefaultFont")
        self.text_what.grid(row=1, column=0, sticky="nsew", pady=(2, 10))
        ttk.Label(what, text=_("Steps to reproduce (optional)")).grid(row=2, column=0, sticky="w")
        self.text_steps = tk.Text(what, height=4, wrap="word", undo=True, padx=8, pady=6,
                                  font="TkDefaultFont")
        self.text_steps.grid(row=3, column=0, sticky="nsew", pady=(2, 0))
        for widget in (self.text_what, self.text_steps):     # Tab moves on, as in a form
            widget.bind("<Tab>", lambda e: (e.widget.tk_focusNext().focus_set(), "break")[1])

        include = ttk.Frame(body, style="Card.TFrame", padding=(12, 8))
        include.grid(row=5, column=0, sticky="ew", pady=(12, 0))
        include.columnconfigure(0, weight=1)
        ttk.Checkbutton(include, text=_("Include the app log (your user name is taken out)"),
                        variable=self.v_log, style="Card.TCheckbutton").grid(
            row=0, column=0, sticky="w")
        shot = ttk.Checkbutton(include, text=_("Include a screenshot of the app window"),
                               variable=self.v_shot, style="Card.TCheckbutton")
        shot.grid(row=1, column=0, sticky="w", pady=(4, 0))
        note = (_("Check the screenshot for passwords and other private details before "
                  "you attach it.") if not self.shot_reason else self.shot_reason)
        if self.shot_reason:
            shot.state(["disabled"])
        ttk.Label(include, text=note, style="Card.Muted.TLabel", wraplength=self.WIDTH - 40,
                  justify="left").grid(row=2, column=0, sticky="w", padx=(26, 0))
        ttk.Button(include, text=_("Preview"), style="Card.Link.TButton",
                   command=self.preview).grid(row=0, column=1, sticky="e")

        bar = ttk.Frame(body)
        bar.grid(row=6, column=0, sticky="ew", pady=(16, 0))
        ttk.Button(bar, text=_("Save Report Only"), command=lambda: self.send(False)).pack(
            side="left")
        ttk.Button(bar, text=_("Open on GitHub"), style="Accent.TButton",
                   command=lambda: self.send(True)).pack(side="right")
        ttk.Button(bar, text=_("Cancel"), command=self.destroy).pack(side="right", padx=(0, 8))
        self.bind("<Escape>", lambda e: self.destroy())
        if hasattr(app, "theme"):
            app.theme.style_widgets(self)
        self.entry_summary.focus_set()
        bugreport.clean_old_reports(presets.settings_dir())

    # ------------------------------------------------------------------ text

    def fields(self):
        what = self.text_what.get("1.0", "end").strip()
        steps = self.text_steps.get("1.0", "end").strip()
        log = ""
        if self.v_log.get() and hasattr(self.app, "log_text"):
            log = bugreport.log_tail(self.app.log_text.get("1.0", "end"))
        details = bugreport.scrub(gui_help.details_text(self.app))
        return self.v_summary.get().strip(), what, steps, details, log

    def preview(self):
        summary, what, steps, details, log = self.fields()
        win = tk.Toplevel(self)
        win.title(_("Preview"))
        win.transient(self)
        text = tk.Text(win, width=90, height=30, wrap="word", padx=10, pady=8)
        text.pack(fill="both", expand=True, padx=12, pady=12)
        text.insert("1.0", bugreport.report_text(summary, what, steps, details, log))
        text.configure(state="disabled")
        ttk.Button(win, text=_("Close"), command=win.destroy).pack(pady=(0, 12))
        win.bind("<Escape>", lambda e: win.destroy())
        if hasattr(self.app, "theme"):
            self.app.theme.style_widgets(win)
        return win

    # ------------------------------------------------------------------ send

    def send(self, open_github):
        summary, what, steps, _details, _log = self.fields()
        if not summary or not what:
            messagebox.showinfo(version.APP_NAME, _("Write a short summary and what happened "
                                                    "first."), parent=self)
            (self.entry_summary if not summary else self.text_what).focus_set()
            return
        try:
            folder = bugreport.new_report_folder(presets.settings_dir())
        except OSError as exc:
            messagebox.showerror(version.APP_NAME, _("Could not save the report:\n{error}")
                                 .format(error=exc), parent=self)
            return
        if self.v_shot.get() and not self.shot_reason:
            # Hide this window (and its preview) so the picture shows the app
            self.withdraw()
            self.app.root.update()
            self.after(400, lambda: self.finish(folder, open_github, self.screenshot(folder)))
        else:
            self.finish(folder, open_github, None)

    def screenshot(self, folder):
        root = self.app.root
        rect = (root.winfo_rootx(), root.winfo_rooty(), root.winfo_width(), root.winfo_height())
        return bugreport.take_screenshot(getattr(self.app, "ffmpeg", None),
                                         folder / "screenshot.png", rect, title=root.title())

    def finish(self, folder, open_github, shot):
        summary, what, steps, details, log = self.fields()
        report = bugreport.report_text(summary, what, steps, details, log)
        try:
            bundle = bugreport.write_bundle(folder, report, log, shot)
        except OSError as exc:
            self.deiconify()
            messagebox.showerror(version.APP_NAME, _("Could not save the report:\n{error}")
                                 .format(error=exc), parent=self)
            return
        self.app.root.clipboard_clear()
        self.app.root.clipboard_append(report)
        if open_github:
            gui_help.open_url(bugreport.issue_url(
                summary, what, steps, details, version.RELEASE,
                gui_help.platform.platform(), log))
        try:
            self.app.open_path(folder)
        except OSError:
            pass
        message = _("Saved the report to {path} and copied it to the clipboard.").format(
            path=bundle)
        if open_github:
            message += "\n\n" + _("Your browser shows the new issue. Drag the .zip into it, "
                                  "check it, then click Create.")
        if self.v_shot.get() and not shot and not self.shot_reason:
            message += "\n\n" + _("The screenshot could not be taken.")
        self.app.set_status(_("Saved the problem report to {path}").format(path=bundle))
        self.destroy()
        messagebox.showinfo(version.APP_NAME, message, parent=self.app.root)

