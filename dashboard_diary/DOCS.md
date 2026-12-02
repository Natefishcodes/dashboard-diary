# Dashboard Diary

_A diary of your Home Assistant dashboards, written to git._

Exports every Lovelace dashboard and inline custom card from Home Assistant to a branch of your
git repository, on a schedule, with private values swapped for `{{PLACEHOLDERS}}` first.

It is built for a repository that already holds the split tooling:
`tools/split_export.py`, `tools/areas.json`, `tools/card_names.json`, `tools/card_homes.json`, with
`tools/private_map.json` gitignored. The app runs the repository's own `split_export.py`, so the
layout on the export branch is exactly what that script writes.

## What it does, every interval

1. Fetches the repository into its own clone (`/data/repo`).
2. Checks out the export branch (created from the default branch the first time) and fast-forwards it
   to the remote. If it can't fast-forward, it stops and notifies you. It never resets over remote commits.
3. Merges the default branch into the export branch so the tooling stays current. A conflict stops the run.
4. Reads `lovelace/dashboards/list`, `lovelace/config` for each dashboard and `lovelace/resources`
   over the Core WebSocket API. It only reads; it never changes anything in Home Assistant.
5. Copies `private_map.json` from this app's config folder into the clone (where it is gitignored)
   and runs `tools/split_export.py`.
6. **Scrub gate:** if any changed file still contains any real value from `private_map.json`,
   nothing is committed. A notification lists the file names (never the values).
7. If nothing changed, it stops there. Otherwise it commits as `ha-export bot` and does a plain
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
| `dry_run` | `true` | Report what would be committed, without committing or pushing |

## Export now

Call the `hassio.app_stdin` action (it was called `hassio.addon_stdin` before apps were renamed):

```yaml
action: hassio.app_stdin
data:
  app: <this app's id, e.g. 1a2b3c4d_dashboard_diary>
  input: export
```

## Accepting changes

The export branch shows how Home Assistant differs from your default branch. Merge it (for example
with a pull request) when you want to accept the changes. If you change cards in the repository,
push them to Home Assistant before the next export, or the export branch will show HA's older copy.

## Where things are kept

- `/data/ssh/id_ed25519`: the deploy key's private half. It never leaves the app (but is included in
  Home Assistant backups of this app, like everything under `/data`).
- `/data/repo`: the clone. Delete it (with the app stopped) to start from a fresh clone.
- `/data/bundle.json`: the last raw export, before replacement. It stays on this machine.
