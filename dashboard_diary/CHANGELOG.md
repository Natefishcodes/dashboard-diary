# Changelog

## 0.3.0

- The export branch is now Home Assistant's own history: the app no longer merges the default branch
  into it, so a card changed both in the repository and in HA can't stop the export any more. Each
  run uses the default branch's `tools/` (laid over the clone and put back before committing), so
  tooling updates still apply without a merge.
- Docs: the app has no Supervisor API access, so a config exporter should use Home Assistant's own
  APIs only. The app's `private_map.json` is the copy to keep.

## 0.2.0

- Also runs the repository's own `tools/config_export.py` when it has one (new option `export_config`,
  on by default), so automations, scripts, helpers, `configuration.yaml` and an inventory reach the
  export branch too, through the same scrub gate. New private values the exporter tokenises are
  saved back to the app's `private_map.json`, never to git.
- Maps Home Assistant's config folder read-only at `/homeassistant`, so the exporter can read
  `configuration.yaml`.
- The scrub gate matches a private value made only of letters (a name) as a word, or with a plural
  s, not inside a longer word, so "sesame" no longer counts as a hit for a name like "Sam".
- The scrub gate no longer checks the parts of a file's path that already exist on the default
  branch (folder names you chose), only new ones. File contents are checked as before.
- A dry run prints a short hash next to each file it would commit, to compare with a local run.

## 0.1.0

- First version: scheduled and on-demand (`hassio.app_stdin` with `export`) export of Lovelace
  dashboards and inline cards through the repository's own `tools/split_export.py`, a scrub gate
  before every commit, plain pushes to an export branch only, and persistent notifications on failure.
