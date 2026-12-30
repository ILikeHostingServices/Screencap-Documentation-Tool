SITE.md v1.0.1 (Last Rev: 2026-12-30)

# Site: screencap

- Live: https://screencap.ilhs.app   (GitHub Pages, custom domain; no Worker)
- Staging: none (see exceptions)
- Source: `website/` (pages, layout, `site.json`, `assets/`, `static/`), built by `website/build.py` and published by `.github/workflows/package-repos.yml`
- Hosting: GitHub Pages. The same site also serves the signed apt and dnf repositories (`/apt`, `/rpm`, `ilhs-archive-key.asc`), which is why it has not moved. The owner decided on 2026-12-30 to move it to Cloudflare Workers (baseline section 7), planned in stages with no fixed date; the hostname must stay `screencap.ilhs.app` so existing repository URLs keep working
- Headers: none sent. GitHub Pages cannot set response headers, so the baseline's CSP, HSTS (GitHub Pages sends its own), referrer policy, permissions policy, and frame blocking are missing. The pages load nothing from third parties (fonts are self-hosted), which the build test checks
- Own branding: ScreenCap Docs blue (`#2563eb`), its icon, and light-first paper surfaces that follow the device theme (`docs/BRANDING.md`). The header, footer, sizes, fonts, and page budgets follow the ILHS baseline (owner choice, 2026-12-03)
- Exceptions to the ILHS website baseline:
  - No staging site and no `staging` branch: the site publishes from `main` through the package workflow, whose pull request run builds and tests it first. Revisit with the Cloudflare move
  - Hosting and headers, as above
  - Headings and buttons use sentence case, as the product guide (`docs/BRANDING.md`) says; the ILHS Title Case guideline applies to ilhs.app pages and the footer mark
  - Light surfaces by default instead of dark first; both themes follow the device setting
- Baseline: https://github.com/ILikeHostingServices/ILHS-Internal/blob/main/org/baseline/WEBSITES.md (version this site started from: 1.3.0; Sizing Spec 2.0.0)
- Runbook: projects/screencap-documentation-tool/HANDOFF.md in ILHS-Internal
- Renewals: `static/.well-known/security.txt` expires 2027-12-03; renew it every year
