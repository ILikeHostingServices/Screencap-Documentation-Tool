#!/usr/bin/env python3
#
# gui_tools.py
# 2026-12-03
# Version: v1.0.0
#
# PURPOSE:
# Help > Helper Programs: each program ScreenCap Docs uses, whether it is
# installed and which version, with Install or Update buttons that use the
# package manager of this computer (see toolsetup.py), and Update All. The
# work runs in the background, its output goes to the Log tab, and the app
# finds newly installed programs without a restart.

import shutil
import threading
import weakref

import tkinter as tk
from tkinter import messagebox, ttk

import toolsetup
import updates
import version
from i18n import N_, _

MANAGER_NOTES = {
    "winget": N_("Install and update with winget, the Windows package manager. A window "
                 "shows its progress, and Windows may ask for permission."),
    "brew": N_("Install and update with Homebrew."),
    "linux": N_("Install and update with the system's package manager. It asks for an "
                "administrator password."),
    "snap": N_("This snap comes with its own copies of these programs. They are updated "
               "when the snap is."),
    None: N_("No package manager was found on this computer. README.md lists how to "
             "install each program."),
}


class ToolsWindow(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        self.title(_("Helper Programs"))
        self.transient(app.root)
        self.resizable(False, False)
        self.busy = False
        self.mgr = toolsetup.manager(updates.install_kind())
        self.versions = {}

        body = ttk.Frame(self, padding=(20, 18))
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)
        ttk.Label(body, text=_("Helper Programs"), style="Heading.TLabel").grid(
            row=0, column=0, sticky="w")
        key = "linux" if self.mgr in ("apt", "dnf", "pacman") else self.mgr
        note = _(MANAGER_NOTES[key])
        if self.mgr in ("apt", "dnf", "pacman") and not shutil.which("pkexec"):
            note = _("Copy a command and run it in a terminal to install or update a program.")
        if toolsetup.disabled_by_policy():
            note = _("Your administrator manages these programs, so they cannot be installed "
                     "or updated from here.")
        if toolsetup.bundled_ffmpeg():
            note += "\n\n" + _("This copy uses its own FFmpeg (in its tools folder), which "
                               "is updated with the app.")
        ttk.Label(body, text=note, style="Muted.TLabel", wraplength=560, justify="left").grid(
            row=1, column=0, sticky="w", pady=(2, 12))

        card = ttk.Frame(body, style="Card.TFrame", padding=(14, 10))
        card.grid(row=2, column=0, sticky="ew")
        card.columnconfigure(2, weight=1)
        self.rows = {}
        for n, tool in enumerate(toolsetup.TOOLS):
            mark = ttk.Label(card, width=2)
            mark.grid(row=n, column=0, sticky="w", padx=(0, 6), pady=3)
            ttk.Label(card, text=_(tool.name), style="Card.TLabel").grid(
                row=n, column=1, sticky="w", pady=3)
            ttk.Label(card, text=_(tool.purpose), style="Card.Muted.TLabel").grid(
                row=n, column=2, sticky="w", padx=(16, 0), pady=3)
            state = ttk.Label(card, style="Card.Muted.TLabel")
            state.grid(row=n, column=3, sticky="e", padx=(16, 10), pady=3)
            button = ttk.Button(card, width=0, command=lambda t=tool: self.act([t]))
            button.grid(row=n, column=4, sticky="e", pady=3)
            self.rows[tool.attr] = (mark, state, button)

        bar = ttk.Frame(body)
        bar.grid(row=3, column=0, sticky="ew", pady=(16, 0))
        self.btn_all = ttk.Button(bar, text=_("Update All"), command=self.update_all)
        self.btn_all.pack(side="left")
        self.btn_refresh = ttk.Button(bar, text=_("Check Again"), command=self.refresh)
        self.btn_refresh.pack(side="left", padx=(8, 0))
        ttk.Button(bar, text=_("Close"), style="Accent.TButton", command=self.close).pack(
            side="right")
        self.status = tk.StringVar()
        ttk.Label(body, textvariable=self.status, style="Muted.TLabel").grid(
            row=4, column=0, sticky="w", pady=(10, 0))
        self.bind("<Escape>", lambda e: self.close())
        self.protocol("WM_DELETE_WINDOW", self.close)
        if hasattr(app, "theme"):
            app.theme.style_widgets(self)
        self.refresh()

    # ----------------------------------------------------------------- state

    def installed(self, tool):
        return bool(getattr(self.app, tool.attr, None))

    def show(self):
        """Marks, versions, and buttons from what the app has found."""
        for tool in toolsetup.TOOLS:
            mark, state, button = self.rows[tool.attr]
            found = self.installed(tool)
            mark.configure(text="✓" if found else "✗",
                           style="Card.Ok.TLabel" if found else "Card.Error.TLabel")
            if found:
                text = self.versions.get(tool.attr) or _("Installed")
            else:
                text = _("Not installed")
            state.configure(text=text)
            cmd = self.command(tool)
            copy = toolsetup.command_text(tool, self.mgr, found)
            if cmd:
                button.configure(text=_("Update") if found else _("Install"),
                                 command=lambda t=tool: self.act([t]))
                button.grid()
            elif copy:
                button.configure(text=_("Copy Command"),
                                 command=lambda c=copy: self.copy(c))
                button.grid()
            else:
                button.grid_remove()
            button.state(["disabled"] if self.busy else ["!disabled"])
        updatable = [t for t in toolsetup.TOOLS if self.installed(t) and self.command(t)]
        self.btn_all.state(["disabled"] if self.busy or not updatable else ["!disabled"])
        self.btn_refresh.state(["disabled"] if self.busy else ["!disabled"])

    def command(self, tool):
        if tool.attr == "ffmpeg" and toolsetup.bundled_ffmpeg():
            return None
        return toolsetup.command(tool, self.mgr, self.installed(tool),
                                 whisper_python=getattr(self.app, "whisper_python", None))

    def refresh(self):
        """Look for the programs again and read their versions (in the
        background: some take a moment to answer)."""
        self.app.redetect_tools()
        self.status.set(_("Checking versions..."))
        self.show()
        found = {t.attr: getattr(self.app, t.attr, None) for t in toolsetup.TOOLS}
        q, me = self.app.q, weakref.ref(self)   # the thread holds no Tk objects

        def work():
            versions = {t.attr: toolsetup.tool_version(t, found[t.attr]) for t in toolsetup.TOOLS}
            q.put(("call", lambda: me() is not None and me().versions_read(versions)))

        threading.Thread(target=work, daemon=True).start()

    def versions_read(self, versions):
        if not self.winfo_exists():
            return
        self.versions = versions
        self.status.set("")
        self.show()

    # --------------------------------------------------------------- actions

    def copy(self, text):
        self.clipboard_clear()
        self.clipboard_append(text)
        self.status.set(_("Copied: {command}").format(command=text))

    def update_all(self):
        self.act([t for t in toolsetup.TOOLS if self.installed(t) and self.command(t)])

    def act(self, tools):
        if self.busy or not tools:
            return
        jobs = [(t, self.command(t)) for t in tools]
        jobs = [(t, cmd) for t, cmd in jobs if cmd]
        if not jobs:
            return
        self.busy = True
        self.show()
        log, q, me = self.app.log, self.app.q, weakref.ref(self)   # no Tk objects in the thread

        def say(text):
            if me() is not None and me().winfo_exists():
                me().status.set(text)

        def work():
            failed = []
            for n, (tool, cmd) in enumerate(jobs, start=1):
                text = _("Working on {name} ({n} of {total})...").format(
                    name=_(tool.name), n=n, total=len(jobs))
                q.put(("call", lambda text=text: say(text)))
                log.info("Helper programs: %s", " ".join(cmd))
                code, output = toolsetup.run(cmd)
                for line in output.splitlines()[-15:]:
                    log.info("  %s", line)
                if code != 0:
                    log.warning("Helper programs: %s ended with exit code %s", tool.name, code)
                    failed.append(tool)
            q.put(("call", lambda: me() is not None and me().done(failed)))

        threading.Thread(target=work, daemon=True).start()

    def done(self, failed):
        self.busy = False
        toolsetup.refresh_path()
        open_now = self.winfo_exists()
        if open_now:
            self.refresh()
        else:
            self.app.redetect_tools()
        if failed:
            # winget answers "no newer version" with a non-zero code too
            messagebox.showinfo(version.APP_NAME, _(
                "Finished. Some programs were not changed: {names}. They may already be "
                "the newest version; the Log tab shows the details.").format(
                names=", ".join(_(t.name) for t in failed)),
                parent=self if open_now else self.app.root)
        else:
            self.app.set_status(_("Helper programs are installed and up to date."))

    def close(self):
        if self.busy and not messagebox.askyesno(
                version.APP_NAME, _("An install or update is still running. It goes on in "
                                    "the background. Close this window anyway?"), parent=self):
            return
        self.destroy()
