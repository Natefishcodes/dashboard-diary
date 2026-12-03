# Dashboard Diary

_A diary of your Home Assistant dashboards, written to git._

Exports every Lovelace dashboard and inline custom card from Home Assistant to a branch of your
git repository, on a schedule, with private values swapped for `{{PLACEHOLDERS}}` first. If the
repository also has `tools/config_export.py`, the app runs that too, so automations, scripts and
other settings land on the same branch.

It is built for a repository that already holds the split tooling:
`tools/split_export.py`, `tools/areas.json`, `tools/card_names.json`, `tools/card_homes.json`, with
`tools/private_map.json` gitignored. The app runs the repository's own `split_export.py`, so the
layout on the export branch is exactly what that script writes.

## What it does, every interval

1. Fetches the repository into its own clone (`/data/repo`).
2. Checks out the export branch (created from the default branch the first time) and fast-forwards it
   to the remote. If it can't fast-forward, it stops and notifies you. It never resets over remote commits.
3. Lays the default branch's `tools/` folder over the clone, so the newest tooling runs. It does not
   merge the default branch: the export branch is Home Assistant's own history, so a change made on
   both sides can never stop the export. `tools/` is put back before anything is committed.
4. Copies `private_map.json` from this app's config folder into the clone (where it is gitignored).
5. If the repository has `tools/config_export.py` and **Export automations and settings** is on,
   runs it (see [Config exporter](#config-exporter)).
6. Reads `lovelace/dashboards/list`, `lovelace/config` for each dashboard and `lovelace/resources`
   over the Core WebSocket API and runs `tools/split_export.py`. It only reads; it never changes
   anything in Home Assistant.
7. **Scrub gate:** if any changed file still contains any real value from `private_map.json`,
   nothing is committed. A notification lists the file names (never the values). A value made only
   of letters (a name) counts when it stands as a word or with a plural s (`Sam`, `sams_room`), not
   inside a longer word (`sesame`); any other value counts wherever it appears. File names are
   checked too, except for folders and files that already exist on the default branch (you named
   those yourself).
8. If nothing changed, it stops there. Otherwise it commits as `ha-export bot` and does a plain
   `git push`. It never force-pushes and never writes to the default branch.

Any failure raises a persistent notification in Home Assistant. Nothing in the log, the notifications
or the commits shows a value from `private_map.json`: everything logged goes through the same
replacement as the files.

## Setup

1. Install the app and set **Repository** to the SSH URL, e.g. `git@github.com:you/your-repo.git`.
   Leave **Dry run** on for now. Start the app.
2. The log prints a newly generated public deploy key and stops with "add this deploy key".
   On GitHub open the repository → **Settings** → **Deploy keys** → **Add deploy key**, paste it,
   tick **Allow write access**, save. The key works for that one repository only.
   A write-enabled deploy key can push to every branch of that repository, so protect your default
   branch (**Settings** → **Branches** or **Rules** → require pull requests, block force pushes).
   The app never writes there, but a protected branch keeps a stolen key from doing so.
3. Copy your `tools/private_map.json` into this app's config folder, which is
   `app_configs/<this app's id>/` on the host (reach it with the Samba share or the File editor app).
   Don't send it through any chat or web service: it holds the real values.
4. Restart the app. The log shows `git ls-remote ok`, the number of private map entries loaded,
   the split output and `dry run: would commit N files`.
5. When the list looks right, turn **Dry run** off.

## Options

| Option | Default | |
|---|---|---|
| `repo` | (empty) | SSH URL of the repository |
| `branch` | `ha-live` | Branch to commit to. Refused if it is the repository's default branch. |
| `interval_minutes` | `60` | 5 to 1440 |
| `dry_run` | `true` | Report what would be committed, without committing or pushing. Each file is listed with a short SHA-256 of its contents, so you can compare it with a run on your own computer. |
| `export_config` | `true` | Also run the repository's `tools/config_export.py`, if it has one |

## Config exporter

Dashboards are only part of a Home Assistant setup. If your repository has `tools/config_export.py`,
the app runs it in its clone on every run, before the dashboards, with these environment variables:

| Variable | Value in the app |
|---|---|
| `HA_URL` | `http://supervisor/core` (REST is `$HA_URL/api/...`) |
| `HA_TOKEN` | the app's `SUPERVISOR_TOKEN` |
| `HA_WS_URL` | `ws://supervisor/core/websocket` |
| `HA_CONFIGURATION_YAML` | `/homeassistant/configuration.yaml` (Home Assistant's config folder, mapped read-only) |

What the app expects from it:

- It writes only inside the repository and only scrubbed text. The app's scrub gate checks its files
  like any other, and a non-zero exit stops the whole run with nothing committed.
- It may add new `{{PLACEHOLDERS}}` to `tools/private_map.json`. The app then saves the larger map
  back to its own config folder (not in a dry run), so the next run and your restores know them.
  It refuses a map in which an existing entry changed or disappeared. The app's copy is the one to
  keep: if you ever run the exporter somewhere else, start from a copy of it.
- It reads from Home Assistant and never changes anything there.
- It uses Home Assistant's own APIs only. The app has no Supervisor API access (`hassio_api` is
  off), so `supervisor/api` calls (apps, OS and board info) are refused. A full Home Assistant
  backup covers those.

Turn **Export automations and settings** off to export dashboards only.

## Export now

Call the `hassio.app_stdin` action (it was called `hassio.addon_stdin` before apps were renamed):

```yaml
action: hassio.app_stdin
data:
  app: <this app's id, e.g. 1a2b3c4d_dashboard_diary>
  input: export
```

## The export branch

The export branch is a history of Home Assistant itself: each commit is what changed in HA since the
last one. The app never merges your default branch into it, so it never stops on a conflict. Merging
it into your default branch is up to you and optional. If you change a card in the repository, push
it to Home Assistant; the next export records it on the export branch.

## Where things are kept

- `/data/ssh/id_ed25519`: the deploy key's private half. It never leaves the app (but is included in
  Home Assistant backups of this app, like everything under `/data`).
- `/data/repo`: the clone. Delete it (with the app stopped) to start from a fresh clone.
- `/data/bundle.json`: the last raw export, before replacement. It stays on this machine.
- `private_map.json` in this app's config folder: your real values. The app adds new entries the
  config exporter finds; it never commits this file.
- Home Assistant's config folder is mapped read-only at `/homeassistant`, the whole folder, because
  Home Assistant apps can't map a single file. The app itself reads nothing there. It's for the config
  exporter, which should read only `configuration.yaml`, plus `secrets.yaml` so it can refuse to export
  any secret value. Nothing in that folder can be changed from the app.
