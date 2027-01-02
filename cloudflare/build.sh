#!/usr/bin/env bash
# build.sh
# 2027-01-02
# Version: v1.0.0
#
# PURPOSE:
# Builds the website for the Cloudflare staging Worker (see wrangler.jsonc).
# Staging has the web pages only: the signed apt and dnf repositories are
# built by package-repos.yml and join at a later stage of the move, so their
# files are allowed to be missing here.
set -euo pipefail
cd "$(dirname "$0")/.."
rm -rf site
python3 website/build.py --out site \
  --allow-missing ilhs-archive-key.asc \
  --allow-missing ilhs-archive-keyring.gpg \
  --allow-missing apt/screencap-docs.sources \
  --allow-missing rpm/screencap-docs.repo
cp cloudflare/staging_headers site/_headers
