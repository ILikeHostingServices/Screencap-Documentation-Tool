CONTRIBUTING.md v1.7.0 (Last Rev: 2027-01-02)

# Contributing

Thank you for helping with ScreenCap Docs. Bug reports, ideas, and pull requests are all welcome.

## Reporting Bugs And Ideas

- Use **Help > Report a Problem...** or **Suggest an Idea...** in the app, or [open an issue](https://github.com/ILikeHostingServices/Screencap-Documentation-Tool/issues/new/choose). Include the details from **Help > About > Copy Details**.
- Never attach real recordings or screenshots: they can show passwords, license keys, and internal names. A synthetic example is enough.
- Report security problems privately, as described in [SECURITY.md](SECURITY.md), never in a public issue.

## Proposing A Change

1. For anything larger than a small fix, open an issue first so the approach can be agreed before you spend time on it.
2. Fork the repository, make a branch, and keep each pull request to one change.
3. Sign off every commit (see below), run the checks below, then open a pull request that says what changed and why.

Every pull request is tested on Windows and Linux by GitHub Actions, scanned by CodeQL and the dependency review, and the packages are built and installed on several systems. A pull request is merged only when all of that passes. Who decides, and who has access to what, is described in [GOVERNANCE.md](GOVERNANCE.md).

## Signing Off Your Commits

Every commit must carry a `Signed-off-by:` line with your name and email, which certifies the [Developer Certificate of Origin](https://developercertificate.org/): that you wrote the change, or otherwise have the right to submit it under the project's license. Add it with `git commit -s`. The **DCO** check fails a pull request that has a commit without it; fix that with `git commit --amend -s` (one commit) or `git rebase --signoff main` (several), then push again. Commits from bots such as Dependabot are exempt.

## What A Change Must Include

- **Tests.** Every major change, new feature, and bug fix comes with tests in `tests/` that fail without the change and pass with it. Changes to the installers or packages come with a check in the matching workflow under `.github/workflows/`. The testing standard, including what is run before a release, is in [docs/TESTING.md](docs/TESTING.md).
- **Documentation.** Update `README.md` for anything a person using the app or an administrator would notice.
- **Headers.** Each file starts with its name, date, and version. Bump the file's own version when you change it (patch for fixes, minor for features).
- **Writing rules.** Follow [docs/BRANDING.md](docs/BRANDING.md): the name is "ScreenCap Docs", plain US English, sentence case, dates as YYYY-MM-DD, versions with three parts, and no em or en dashes.
- **Coding standards.** Python follows [PEP 8](https://peps.python.org/pep-0008/) as checked by [Ruff](https://docs.astral.sh/ruff/) with the settings in `ruff.toml`; the one exception is that short guard clauses may stay on one line (`if not x: return`). Shell scripts must pass [ShellCheck](https://www.shellcheck.net/), and PowerShell scripts must parse without errors. CI enforces all three on every push and pull request.
- **Dependencies.** The app uses only the Python standard library, so it installs on locked-down PCs without extra packages. A new dependency (a Python package, a helper program, or a GitHub Action) needs a reason in the pull request, must be free and open source, actively maintained, and installable from the standard source (PyPI, winget, the distribution's packages, or the GitHub Marketplace). Third-party GitHub Actions are pinned to a full commit SHA and kept up to date by Dependabot. Helper programs are installed by the installers and listed in the README; the components of the Windows build and of the snaps are listed in the SBOMs attached to each release.
- **No secrets or personal data.** No keys, tokens, real email addresses, recordings, or screenshots of real systems in commits.

Pull requests do not change the app's version. Add a short note for each change people will notice under `## Unreleased` at the top of `CHANGELOG.md`; the maintainer turns those notes into the release notes when the release is cut.

## Release Process

ScreenCap Docs ships on a release train: changes are collected and released together, about every 4 weeks, instead of one release per change.

1. **Between releases.** Pull requests merge into `main` once every check passes. `main` is always tested but never published by itself: nothing reaches users until a release is cut. Changes that only touch the documentation, the website, or the workflows never get a version of their own.
2. **Scope.** What goes into the next release is agreed at the start of the cycle. An idea that comes up during the cycle goes on the list for the following release.
3. **Release preparation.** One pull request per release:
   - no new features are merged into `main` while it is open;
   - a full code, security, and dependency review of everything since the last release;
   - a hands-on test of the Windows installer on a clean Windows 11 PC, and of the Linux packages;
   - new screenshots when the app looks different;
   - the version number (Major.Minor.Patch), `CHANGELOG.md`, and the release notes in `.github/releases/`.
4. **Publishing.** After the preparation pull request merges, the release is listed in `.github/releases/manifest.txt` and the Publish releases workflow builds and publishes it everywhere at once.
5. **Bug fix releases.** Bug fixes and security fixes do not wait for the train. When a bug is found well before the next release, its fix ships on its own as a bug fix release that only adds 1 to the last number (Patch): v1.38.0, then v1.38.1, v1.38.2, and so on. A bug fix release holds only fixes, never new features:
   - it is made on a `release/X.Y` branch started from the last release's tag (for example `release/1.38` from `v1.38.0`), with the fix copied onto it from `main` and the current `.github/workflows/` files (GitHub refuses a release tag on a commit whose workflow files are out of date);
   - the fix also stays in `main`, under **Fixed** in "Unreleased", so the next train release includes it;
   - it gets the same checks as any release, its own `CHANGELOG.md` entry and release notes, and a line in `.github/releases/manifest.txt` pointing at the `release/X.Y` commit;
   - when the next train release is a few days away, the fix rides that release instead.

The website's pages about new features are merged with the release preparation, so the website never describes something that is not released yet.

### When Chocolatey Is Down

The Windows CI jobs install FFmpeg, Tesseract, Pandoc, VLC, and Inno Setup with Chocolatey (`.github/scripts/install-windows-tools.ps1`). The script tries three times over about five minutes, installs only what is still missing, and checks that each program is really there, because Chocolatey can report success when its feed timed out. A short outage is handled by re-running the failed jobs.

Scoop is the last resort, for when Chocolatey has been down for a few hours or a release cannot wait. It downloads each tool from the project's own site and checks the SHA-256 in its manifest. A person turns it on; nothing switches to it by itself:

1. Check https://status.chocolatey.org. If the outage is short, wait and re-run instead.
2. For one run: start the workflow from the **Actions** tab (**Run workflow**) and pick **scoop** under the tool source. **Publish releases** passes the choice on to the Windows build.
3. For every run until Chocolatey is back: set the repository variable `WINDOWS_TOOLS_SOURCE` to `scoop` (**Settings > Secrets and variables > Actions > Variables**).
4. Runs that used Scoop show a warning and a note in the run summary.
5. Once Chocolatey is back: delete the variable (or set it to `chocolatey`), then run **Tests** and **Windows build** again on the same commit or release tag with **chocolatey**, and check that they pass. If they do not, treat it as a bug in the release.

## Website Staging

The website is moving from GitHub Pages to Cloudflare. Until the move is done, https://screencap.ilhs.app is still published from `main`. A push to the `staging` branch also publishes a staging copy at screencap-staging.ilhs.app (`.github/workflows/staging-site.yml`, `wrangler.jsonc`): the web pages, which only the maintainers can open, and signed apt and dnf repositories for testing the move. Do not use the staging repositories to install the app.

## Running From Source And Building

You need Python 3.8 or newer (with Tkinter, included in the Windows and macOS installers from python.org; `python3-tk` on Debian and Ubuntu) and FFmpeg on the PATH. Tesseract OCR, Pandoc, Edge or Chrome, and VLC are optional; see the README Quick Start. No Python packages are needed to run the app.

```bash
git clone https://github.com/ILikeHostingServices/Screencap-Documentation-Tool.git
cd Screencap-Documentation-Tool
python screencap_gui.pyw          # the GUI
python screencap.py --help        # the command line tool
```

The release files are built by the workflows in `.github/workflows/`, which are the exact build instructions:

| Build | Tools | Workflow |
|---|---|---|
| Windows app and setup | PyInstaller 6 (`python -m PyInstaller packaging/screencap.spec`), then Inno Setup 6 (`ISCC packaging/installer.iss`) | `build-windows.yml` |
| .deb and .rpm | nfpm (`packaging/linux/build_packages.py`) | `build-linux.yml` |
| Arch package, snap | makepkg (`packaging/aur/`), snapcraft (`snap/snapcraft.yaml`) | `build-linux.yml` |
| Homebrew formula | `packaging/homebrew/make_formula.py` | `build-macos.yml` |

## Running The Checks

The same checks run in GitHub Actions on every push and pull request (`ci.yml`), the packages are built and installed on every pull request and release (`build-windows.yml`, `build-linux.yml`, `build-macos.yml`), and the install scripts are tested when they change and every Monday (`installers.yml`). Run them locally before opening a pull request:

```bash
python -m pip install ruff coverage
python -m ruff check .
python -m unittest discover -s tests -v
```

FFmpeg must be on the PATH for the processing tests. On Linux, run the tests under `xvfb-run -a` so the GUI tests have a display. `shellcheck install.sh` checks the shell installer.

**Coverage.** CI measures statement coverage with coverage.py (`.coveragerc`) on Windows and Linux, including the GUI and recorder tests, and fails if the combined result drops below 80%. To measure locally, set `COVERAGE_SOURCE` and `COVERAGE_DATA_DIR` to absolute paths, run `python -m coverage run -m unittest discover -s tests`, then `python -m coverage combine` and `python -m coverage report`. The combined number is shown in each CI run's summary.

## License

By contributing, you agree that your work is released under the project's [MIT License](LICENSE).
