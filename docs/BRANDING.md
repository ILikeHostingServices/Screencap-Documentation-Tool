BRANDING.md v1.6.0 (Last Rev: 2026-12-03)

# Branding

The core brand rules for ScreenCap Docs, so the app, installer, README, release notes, website, and store listings stay consistent. The maintainers keep a fuller visual guide (components, tokens, approved artwork) privately; this file holds everything needed to work in this repository.

## The name

- Write **ScreenCap Docs**: capital S, C, and D, one space. Never "Screencap Docs", "ScreenCapDocs", "SCD", or "the tool" in headings.
- "Formerly Screencap Documentation Tool" only where someone may search for the old name: store descriptions, the About window, migration notes.
- The publisher is **ILHS Software, LLC**, an Ohio limited liability company. Use the full legal name in copyright lines, the installer and file properties, store and package listings, and legal text; **ILHS** is fine in running text. **ILikeHostingServices** is only the GitHub organization's name and stays in URLs.
- Copyright line: `Copyright (c) 2026 ILHS Software, LLC`. The years change only when the file's content changes in a new year.
- Identifiers that must never change (they keep upgrades working): the Windows AppId `{39ABD99E-CAC0-48C0-B602-EF8172627F70}` and the taskbar app ID `ILHS.ScreencapDocumentationTool.GUI`. The `screencap` and `screencap-gui` commands stay as they are.

## Positioning

- **One line:** A free Steps Recorder replacement for Windows, Linux, and macOS.
- **Tagline:** Record a task. Get the how-to guide.
- **Summary (under 80 characters):** Free Steps Recorder replacement: record a task, get a step-by-step guide
- **One sentence:** Record a task and get a step-by-step guide: screenshots with click rings, draft captions, auto-blurred secrets, and HTML, Word, PDF, or PowerPoint export.

## Voice

- Plain and direct, active voice, second person ("you"). US English, sentence case for headings and buttons.
- Use the app's own words: step, step editor, click ring, caption, Recording window, Record, Stop, Discard, Export. Quote UI labels: click "Next".
- No em or en dashes, no emoji, no exclamation marks, no hype words.
- Dates YYYY-MM-DD. Versions always have three parts (1.35.0).
- Buttons say what happens ("Download for Windows (x64)", "Save changes"). Errors say what went wrong, why, and what to do next; never just "An error occurred".

## Color

| Name | Light | Dark | Use |
|---|---|---|---|
| brand-blue | `#2563eb` | `#6ea8fe` | The brand: primary buttons, links, export accent, the icon |
| click-red | `#e53935` | `#ff6b66` | Only what the product draws: click rings, change boxes, arrows, markers, the recording dot |
| red-text | `#c62828` | `#ff8a85` | Warning and error text (click-red is too light for text) |
| capture-amber | `#f59e0b` | `#f5a524` | Icon accent; fills and marks only, never text on a light background |
| screen-navy | `#0f1e3d` | `#22355f` | The icon's screen; dark brand fields |
| ink | `#17202b` | `#e8edf3` | Body text |
| muted | `#566273` | `#9aa7b8` | Secondary text, timestamps |
| paper | `#f6f7f9` | `#10151c` | Page background |
| sheet | `#ffffff` | `#18202a` | Raised surfaces: frames, tables, command lines |
| rule | `#d9dee6` | `#2a3542` | Hairline borders |

Every text color above meets 4.5:1 contrast on paper and sheet in both themes. Status always has a word, never color alone.

**Being retired** (replace as each file is next changed): the app accent `#0f6cbd` / `#4ca0e0` in `theme.py` (use brand-blue) and the HTML export warning text `#8e1b17` in `export.py` (use red-text).

## Type

- **Website and marketing:** Familjen Grotesk 700 for headings, Source Sans 3 for text, JetBrains Mono for commands, versions, and labels. The website self-hosts them (`website/assets/fonts/`, SIL Open Font License, copies of the ilhs.app files) and makes no third-party requests; system fonts are the fallback.
- **The app:** the system font (Segoe UI on Windows). No web fonts in the app.
- **Exports:** Segoe UI, then Arial and Helvetica.

## Sizes

- The website follows the **ILHS Shared Sizing Spec** (v2.0.0, kept in the maintainers' internal brand notes), the source of truth for type sizes, spacing, content width, tap targets, and page chrome on every ILHS website, so screencap.ilhs.app and ilhs.app match. At 1920 x 1080: 17 px body text, 44 px home headline, 34 px page titles, 26 px section headings, 1200 px content width, a one-row 56 px header; phones get 0.85x and 4K at 100% scaling grows to 1.15x.
- Its token block is pinned in `docs/shared/ilhs-sizing-tokens.css` and copied unchanged into the top of `website/assets/site.css`; `website/build.py` fails if the two differ. Size everything with those tokens or rem, never px for text. A change to the spec is made in the internal spec first, then the pinned copy and the stylesheet block are replaced here together.

## Website chrome

The header, footer, and page budgets follow the ILHS website baseline so the site feels like the rest of ilhs.app; the colors, icon, and sentence case headings stay ScreenCap Docs' own (see `website/SITE.md`).

- **Header:** one row at every width, 56 px tall: the icon and "ScreenCap Docs" on the left, the menu on the right. Below 600 px the menu links sit behind a Menu button (a `<details>` element, no JavaScript). A "Skip to Content" link comes first.
- **Footer:** the shared ILHS Site Footer for application sites, centered: the tagline and "Version X.Y.Z, built YYYY-MM-DD HH:MM EST"; the `FOSS For All` mark with the copyright; then `info@ilhs.app`, "Source code on GitHub", and Credits. Its text is in `website/layout.html` and `website/site.json`.

## Icon

- The icon is built by `assets/make_icon.py`, which writes `assets/icon.ico` and `assets/icon.png`. Change the artwork there, never by hand.
- Never recolor, outline, rotate, or redraw it. Clear space: a quarter of its width on every side. Minimum 16 px.
- There is no separate wordmark: set "ScreenCap Docs" in the heading font beside the icon.

## Screenshots

- Screenshots in `docs/screenshots/` are made by `packaging/screenshots/make_screenshots.sh` for every feature release.
- Marketing screenshots (website, stores) come from a clean Windows 11 VM at 1920 x 1080 and 100% scaling, light theme, a plain wallpaper, the real current release, and real apps as the example tasks, from more than one kind of program. No real names, emails, or keys: use the made-up people and companies in `packaging/screenshots/sample_data/` (Black Mesa Research Facility and Harris & Thompson Inc, `.tld` and `.corp` email addresses, 555-01xx phone numbers).

## Release notes

- `.github/releases/vX.Y.Z.md`: first line is the title (what matters most, no version, no period), then bold section lines with bullets: the headline feature, **New**, **Improved**, **Fixed**, **Removed** (leave out empty ones).
- Bullets describe what the person can now do or what no longer goes wrong. Start with the thing, not "Added" or "We".

## Exported guides

Guides people export belong to them: their title, logo, and template come first. ScreenCap Docs appears at most as one small "Created with ScreenCap Docs" line and in the document's Application property.

## Brand check before each release

1. The name is "ScreenCap Docs" in all new text (notes, app strings, installer, store text).
2. Release notes follow the format above.
3. New UI text follows the voice rules.
4. New screenshots follow the screenshot rules.
5. Store descriptions still match the positioning above.
