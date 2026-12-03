# Dashboard Diary

A Home Assistant app that keeps a diary of your dashboards in git.

Every hour it reads your Lovelace dashboards and inline custom cards (and, if your repository has a
`tools/config_export.py`, your automations, scripts and settings), swaps private values (names,
LAN addresses, anything you list) for `{{PLACEHOLDERS}}`, and commits whatever changed to
its own branch of your repository, so you get a readable history of every change. Nothing is ever
force-pushed, and it never writes to your main branch.

- **Read-only towards Home Assistant.** It only reads dashboards, their configs and resources (and whatever your own config exporter reads); its view of Home Assistant's config folder is read-only.
- **Private values stay home.** A scrub gate checks every changed file before each commit and aborts if a real value slipped through.
- **Never silent.** Any failed run raises a persistent notification in Home Assistant.
- **Your layout.** It runs your repository's own `tools/split_export.py`, so files land where you want them.

## Install

In Home Assistant open **Settings → Apps → App store → ⋮ → Repositories**, add
`https://github.com/Natefishcodes/dashboard-diary`, then install **Dashboard Diary**.
Setup takes about five minutes: see the [docs](dashboard_diary/DOCS.md).

## What it needs from your repository

A `tools/` folder with `split_export.py`, `areas.json`, `card_names.json` and `card_homes.json`, and
`tools/private_map.json` in `.gitignore`. Optionally `tools/config_export.py`: see
[Config exporter](dashboard_diary/DOCS.md#config-exporter). Your real `private_map.json` lives only in the app's config
folder on your Home Assistant machine.

This repository holds only generic code. Your repository address, private value map and deploy key stay
in the app's own settings and storage on your Home Assistant machine.
