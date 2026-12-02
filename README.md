# Dashboard Diary

A Home Assistant app that keeps a diary of your dashboards in git.

Every hour it reads your Lovelace dashboards and inline custom cards, swaps private values (names,
LAN addresses, anything you list) for `{{PLACEHOLDERS}}`, and commits whatever changed to a branch of
your repository. You read the diff and merge it when you're happy. Nothing is ever force-pushed, and it
never writes to your main branch.

- **Read-only towards Home Assistant.** It only asks the WebSocket API for dashboards, their configs and resources.
- **Private values stay home.** A scrub gate checks every changed file before each commit and aborts if a real value slipped through.
- **Never silent.** Any failed run raises a persistent notification in Home Assistant.
- **Your layout.** It runs your repository's own `tools/split_export.py`, so files land where you want them.

## Install

In Home Assistant open **Settings → Apps → App store → ⋮ → Repositories**, add
`https://github.com/Natefishcodes/dashboard-diary`, then install **Dashboard Diary**.
Setup takes about five minutes: see the [docs](dashboard_diary/DOCS.md).

## What it needs from your repository

A `tools/` folder with `split_export.py`, `areas.json`, `card_names.json` and `card_homes.json`, and
`tools/private_map.json` in `.gitignore`. Your real `private_map.json` lives only in the app's config
folder on your Home Assistant machine.

This repository holds only generic code. Your repository address, private value map and deploy key stay
in the app's own settings and storage on your Home Assistant machine.
