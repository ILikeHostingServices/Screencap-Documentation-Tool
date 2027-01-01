docs/TESTING.md v1.1.0 (Last Rev: 2027-01-01)

# Testing Standard

How ScreenCap Docs is tested before a release, so that bugs are found before users find them. Applies from v1.39.0. It is a plan until each item under **New Automated Tests** is marked done.

## Why

Bugs that reached users, and what would have caught each one:

| Bug | Fixed in | What was missing |
| --- | --- | --- |
| Deleting an archive did nothing | v1.38.1 | A test that presses every button |
| Restore errors could not be shown | v1.38.1 | A test of the failure path |
| Recording failed with the newest FFmpeg | v1.38.0 | A regular run against the newest helper programs |
| Steps missed when the screen keeps changing | v1.36.3 | A test with a difficult recording |
| Sound longer than the picture failed | v1.36.2 | A test with a difficult recording |
| An admin prompt or lock screen stopped a recording | v1.36.2 | A test on a real Windows PC |
| Blurring at the edge of the screen failed | v1.36.0 | A test at the limits |

## Rules

1. **A bug gets a test first.** Write a test that fails, then fix the bug.
2. **Checked by hand twice, then automated.** Hand testing is for what a test cannot do.
3. **No skipped test without a reason** printed in the test output.
4. **A test never passes by hiding an error.** Any error from the window toolkit fails it.
5. **Release what was tested.** Any change to the program after the last test run means running it again.

## Levels

| Level | Where | When |
| --- | --- | --- |
| 1. Unit and window tests, lint, 80% coverage | GitHub Actions, Windows and Linux | Every push |
| 2. Build, install, process, export, uninstall | GitHub Actions, every package | Every pull request |
| 3. Newest FFmpeg, Tesseract, and Pandoc | GitHub Actions | Weekly |
| 4. Upgrade from the last release | GitHub Actions | Release candidate |
| 5. Real desktop test with a written brief | Windows VM and Linux | Release candidate |

## New Automated Tests

In order of value.

| # | Test | Passes when | Status |
| --- | --- | --- | --- |
| 1 | Press every menu command and button in every window, with data and with none (`tests/test_gui_everything.py`) | No error from any of them | Done 2027-01-01 |
| 2 | Blur accuracy on generated screens: forms, spreadsheet cells, text partly covered by a menu, several sizes and both themes (`tests/test_blur_accuracy.py`) | Every secret is fully covered | Done 2027-01-01, one known gap |
| 3 | Difficult recordings: always-changing screen, menus and submenus, pointer over a word, pauses, long sound | The expected steps and captions | Planned |
| 4 | Upgrade: install the last release, make settings, presets, and archives, install the candidate | Everything is still there and works | Planned |
| 5 | Weekly run of the recording and processing tests with the newest helper programs | All pass | Planned |

## Release Candidate

For v1.39.0:

| Date | Step |
| --- | --- |
| By 2027-01-10 | Tests 1 and 2 are in place, and the bugs below are fixed or deferred in writing |
| By 2027-01-17 | Tests 3 to 5 are in place. First desktop test run |
| 2027-01-24 | Freeze: only fixes from here |
| 2027-01-24 to 2027-01-29 | Release candidate: levels 1 to 5, all on the same commit |
| About 2027-01-31 | Release |

**The release goes ahead only when:** every level passes on the same commit, no open bug loses data, shows a secret, or stops recording, processing, export, or update, and every desktop check is marked pass or deliberately deferred. A check marked "not done" is not a pass.

## Desktop Test

What a test in GitHub Actions cannot do: a first install on a clean PC, an admin prompt, the lock screen, a real microphone, a phone recording, and how it looks. The brief lists each check with its pass condition and ends with a report. A phone recording must be supplied, or those checks are reported as not done.

## Known Bugs To Cover

Found on 2026-12-31 while testing v1.38.1.

| Bug | Severity |
| --- | --- |
| Automatic blurring misses an address that is mostly hidden behind a menu (addresses split by the text reader, including in spreadsheet cells, were fixed on 2027-01-01) | High |
| Clicks in menus can be captioned with the wrong name, or missed | Medium |
| The click ring covers part of the name it points at | Medium |
| The change box can cover most of the picture, or fall outside the crop | Medium |
| Time at an admin prompt or lock screen is left out of the video without a note | Low |
| A blank, near-duplicate last step is kept | Low |
| Adding an annotation switches to the unblurred original frame | Needs a decision |
| The document title stays after its recording is archived | Low |
| About can open in the corner of the screen | Low |
