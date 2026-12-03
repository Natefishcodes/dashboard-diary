#!/usr/bin/env python3
"""Dashboard Diary: push Lovelace dashboards and inline cards to a git branch on a schedule.

Each run, in a clone kept in /data/repo:
  1. fetch; check out the export branch and fast-forward it to origin (never reset over remote commits).
     The default branch is never merged in: the export branch is Home Assistant's own history
  2. lay the default branch's tools/ over the working tree, so the newest tooling runs (it is put back
     before anything is committed)
  3. copy /config/private_map.json to tools/private_map.json (must be gitignored by the repo)
  4. if the repo has tools/config_export.py (and export_config is on), run it: it reads automations,
     scripts, helpers and so on from HA and writes them into the clone. New private values it adds to
     tools/private_map.json are saved back to /config/private_map.json (never to git)
  5. build the dashboard bundle over the Core WebSocket API (read-only) and run tools/split_export.py on it
  6. scrub gate: abort if any changed file contains any private_map key
  7. nothing changed -> done; otherwise commit and do a plain `git push` (never forced)
Any failure raises a Home Assistant persistent notification.
"""
import hashlib, json, os, queue, re, shutil, subprocess, sys, threading, urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ws_export import build  # noqa: E402  (same file as the repo's tools/ws_export.py)

DATA = Path(os.environ.get("HA_EXPORT_DATA", "/data"))
CONFIG = Path(os.environ.get("HA_EXPORT_CONFIG", "/config"))
OPTIONS = DATA / "options.json"
SSH_DIR = DATA / "ssh"
KEY = SSH_DIR / "id_ed25519"
KNOWN_HOSTS = SSH_DIR / "known_hosts"
REPO = DATA / "repo"
BUNDLE = DATA / "bundle.json"
MAP_FILE = CONFIG / "private_map.json"
WS_URL = os.environ.get("HA_EXPORT_WS_URL", "ws://supervisor/core/websocket")
API_URL = os.environ.get("HA_EXPORT_API_URL", "http://supervisor/core/api")
# Home Assistant's own config folder, mapped read-only (config.yaml: homeassistant_config)
CONFIGURATION_YAML = os.environ.get("HA_EXPORT_CONFIGURATION_YAML", "/homeassistant/configuration.yaml")
CONFIG_EXPORTER = "tools/config_export.py"
NOTIFY_ID = "dashboard_diary"
# GitHub's published host key (https://api.github.com/meta), pinned so the first connection
# can't be intercepted. Other hosts are trusted on first use.
GITHUB_HOST_KEY = "github.com ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOMqqnkVzrm0SdG6UOoqKLsabgH5C9okWi0dh2l9GKJl"
AUTH_ERRORS = ("Permission denied", "Repository not found", "Could not read from remote", "access rights")

private = {}  # real value -> {{PLACEHOLDER}}; loaded each run, never printed


class Abort(Exception):
    """A run stopped on purpose; the message is safe to log and notify."""


def scrub(text):
    for real, token in sorted(private.items(), key=lambda kv: -len(kv[0])):
        text = text.replace(real, token)
    return text


def leaks(text, real):
    """Does text still hold this private value? A value made only of letters (a name) counts when it
    stands as a word, or with a plural s ("Sam", "sams_room"), not inside a longer word ("Samuel",
    "sesame"); anything else counts wherever it appears."""
    if real.isalpha():
        return re.search(r"(?<![A-Za-z])%s(?=s?(?![A-Za-z]))" % re.escape(real), text) is not None
    return real in text


def log(msg):
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    for line in scrub(str(msg)).splitlines() or [""]:
        print(f"[{stamp}] {line}", flush=True)


def notify(title, message, nid=NOTIFY_ID):
    body = json.dumps({"notification_id": nid, "title": title, "message": scrub(message)}).encode()
    call_service("persistent_notification", "create", body)


def dismiss(nid=NOTIFY_ID):
    call_service("persistent_notification", "dismiss", json.dumps({"notification_id": nid}).encode())


def call_service(domain, service, body):
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        log(f"(no SUPERVISOR_TOKEN; would call {domain}.{service})")
        return
    req = urllib.request.Request(f"{API_URL}/services/{domain}/{service}", data=body, method="POST",
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=15).read()
    except Exception as e:  # a notification failure must not hide the original problem
        log(f"could not call {domain}.{service}: {e}")


def options():
    o = json.loads(OPTIONS.read_text()) if OPTIONS.exists() else {}
    return {
        "repo": (o.get("repo") or "").strip(),
        "branch": (o.get("branch") or "ha-live").strip(),
        "interval_minutes": int(o.get("interval_minutes") or 60),
        "dry_run": bool(o.get("dry_run", True)),
        "export_config": bool(o.get("export_config", True)),
    }


def git_env():
    ssh = f"ssh -i {KEY} -o IdentitiesOnly=yes -o UserKnownHostsFile={KNOWN_HOSTS} -o StrictHostKeyChecking=accept-new -o BatchMode=yes"
    return {**os.environ, "GIT_SSH_COMMAND": ssh, "GIT_TERMINAL_PROMPT": "0"}


def git(*args, check=True, cwd=REPO):
    r = subprocess.run(["git", *args], cwd=cwd, env=git_env(), capture_output=True, text=True)
    if check and r.returncode != 0:
        raise Abort(f"git {' '.join(args[:2])} failed:\n{(r.stderr or r.stdout).strip()}")
    return r


def ensure_key():
    SSH_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
    if not KEY.exists():
        subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "dashboard-diary", "-f", str(KEY)], check=True)
        log("generated a new deploy key")
    hosts = KNOWN_HOSTS.read_text() if KNOWN_HOSTS.exists() else ""
    if GITHUB_HOST_KEY not in hosts:
        KNOWN_HOSTS.write_text(hosts + GITHUB_HOST_KEY + "\n")
    return (SSH_DIR / "id_ed25519.pub").read_text().strip()


def load_map():
    global private
    if not MAP_FILE.exists():
        private = {}
        raise Abort(f"{MAP_FILE.name} is missing: copy the repo's tools/private_map.json into this app's "
                    "config folder (app_configs/<this app>/ on the host). Without it real names would be exported.")
    private = read_map(MAP_FILE)
    log(f"private map: {len(private)} entries loaded")


def read_map(path):
    data = json.loads(path.read_text())
    if not isinstance(data, dict) or not all(isinstance(k, str) and k and isinstance(v, str) for k, v in data.items()):
        raise Abort(f"{path.name} must be a JSON object of real value -> placeholder")
    return data


def run_config_export(o):
    """Run the repo's own tools/config_export.py in the clone, against HA through the Supervisor."""
    global private
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        raise Abort("no SUPERVISOR_TOKEN; is homeassistant_api enabled?")
    env = {**os.environ, "HA_URL": API_URL[:-len("/api")] if API_URL.endswith("/api") else API_URL,
           "HA_TOKEN": token, "HA_WS_URL": WS_URL, "HA_CONFIGURATION_YAML": CONFIGURATION_YAML}
    log(f"running {CONFIG_EXPORTER}")
    r = subprocess.run([sys.executable, CONFIG_EXPORTER], cwd=REPO, env=env, capture_output=True, text=True,
                       timeout=900)
    for line in r.stdout.splitlines():
        log("  " + line)
    if r.returncode != 0:
        raise Abort(f"{CONFIG_EXPORTER} stopped, so nothing was committed:\n"
                    f"{scrub((r.stdout + r.stderr).strip()[-1500:])}")
    # the exporter may have tokenised new private values: keep them, in this app's config folder only
    new = read_map(REPO / "tools" / "private_map.json")
    if any(new.get(k) != v for k, v in private.items()):
        raise Abort(f"{CONFIG_EXPORTER} changed or dropped existing private map entries; refusing to continue")
    added = len(new) - len(private)
    if added:
        if o["dry_run"]:
            log(f"private map: {added} new entries found (dry run: not saved)")
        else:
            tmp = MAP_FILE.with_name(MAP_FILE.name + ".tmp")
            shutil.copyfile(REPO / "tools" / "private_map.json", tmp)
            os.replace(tmp, MAP_FILE)
            log(f"private map: {added} new entries saved to this app's {MAP_FILE.name} ({len(new)} in all)")
    private = new


def check_remote(repo):
    r = git("ls-remote", "--heads", repo, check=False, cwd=DATA)
    if r.returncode != 0:
        raise Abort(f"git ls-remote failed:\n{(r.stderr or r.stdout).strip()}")
    log(f"git ls-remote ok: {len(r.stdout.splitlines())} branches on the remote")


def new_path_part(f, known):
    """The part of a path the default branch doesn't have yet. Folder and file names already on the
    default branch were committed there on purpose, so only the rest of the path is checked."""
    parts = f.split("/")
    for i in range(len(parts), 0, -1):
        if "/".join(parts[:i]) in known:
            return "/".join(parts[i:])
    return f


def changed_files():
    out = git("status", "--porcelain", "-z", "--untracked-files=all").stdout
    files, parts, i = [], out.split("\0"), 0
    while i < len(parts):
        entry = parts[i]
        if entry:
            files.append(entry[3:])
            if entry[0] in "RC":  # renames carry the old path as the next field
                i += 1
        i += 1
    return files


def tidy_clone():
    """Leave the add-on's own clone clean: finish nothing half-done from an earlier aborted run.
    Only local, uncommitted state is discarded; commits (local or remote) are never touched."""
    if (REPO / ".git" / "MERGE_HEAD").exists():
        git("merge", "--abort", check=False)  # left by versions before 0.3.0, which merged the default branch
    git("reset", "--quiet", check=False)  # unstage only (e.g. the tools/ overlay); HEAD does not move
    git("checkout", "--", ".", check=False)
    git("clean", "-fdq", check=False)  # untracked, not ignored: leftovers of an aborted split


def prepare(o):
    if not (REPO / ".git").exists():
        if REPO.exists():
            shutil.rmtree(REPO)
        log("cloning the repository")
        git("clone", "--quiet", o["repo"], str(REPO), cwd=DATA)
        git("config", "user.name", "ha-export bot")
        git("config", "user.email", "dashboard-diary@localhost")
    if git("remote", "get-url", "origin").stdout.strip() != o["repo"]:
        git("remote", "set-url", "origin", o["repo"])
    tidy_clone()
    git("fetch", "--quiet", "--prune", "origin")
    git("remote", "set-head", "origin", "--auto", check=False)
    default = git("symbolic-ref", "--short", "refs/remotes/origin/HEAD").stdout.strip()  # e.g. origin/main
    if default == f"origin/{o['branch']}":
        raise Abort(f"branch '{o['branch']}' is the repository's default branch; the export never writes there")
    b = o["branch"]
    remote_has = git("rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{b}", check=False).returncode == 0
    local_has = git("rev-parse", "--verify", "--quiet", f"refs/heads/{b}", check=False).returncode == 0
    if local_has:
        git("checkout", "--quiet", b)
    elif remote_has:
        git("checkout", "--quiet", "-b", b, f"origin/{b}")
    else:
        log(f"creating branch {b} from {default}")
        git("checkout", "--quiet", "-b", b, default)
    if remote_has:
        r = git("merge", "--ff-only", "--quiet", f"origin/{b}", check=False)
        if r.returncode != 0:
            raise Abort(f"local {b} and origin/{b} have diverged; not resetting over remote commits. "
                        f"Fix the branch on GitHub (or delete this app's /data/repo to re-clone).\n{r.stderr.strip()}")
    return default


def overlay_tools(default):
    """Use the default branch's tools/ for this run without merging the default branch."""
    if git("cat-file", "-e", f"{default}:tools", check=False).returncode != 0:
        raise Abort(f"{default} has no tools/ folder; this app needs the repo's split tooling")
    git("checkout", default, "--", "tools")


def drop_tools_overlay():
    """Put tools/ back as the export branch has it, so a commit only ever holds what HA changed.
    Ignored files (tools/private_map.json) are left alone."""
    git("reset", "--quiet", "--", "tools", check=False)
    git("checkout", "--", "tools", check=False)
    git("clean", "-fdq", "--", "tools", check=False)


def run_export(o):
    if not o["repo"]:
        raise Abort("set the 'repo' option to the SSH URL of your repository, e.g. git@github.com:you/your-repo.git")
    load_map()
    default = prepare(o)
    overlay_tools(default)
    for f in ("tools/split_export.py", "tools/areas.json"):
        if not (REPO / f).exists():
            tidy_clone()
            raise Abort(f"the repository has no {f}; this app needs the repo's split tooling")

    dest = REPO / "tools" / "private_map.json"
    shutil.copyfile(MAP_FILE, dest)
    if git("check-ignore", "-q", "tools/private_map.json", check=False).returncode != 0:
        dest.unlink()
        tidy_clone()
        raise Abort("tools/private_map.json is not gitignored in the repository; refusing to continue")

    if o["export_config"] and (REPO / CONFIG_EXPORTER).exists():
        try:
            run_config_export(o)
        except Exception:
            tidy_clone()
            raise
    elif o["export_config"]:
        log(f"the repository has no {CONFIG_EXPORTER}; exporting dashboards only")

    token = os.environ.get("SUPERVISOR_TOKEN")
    if os.environ.get("HA_EXPORT_BUNDLE"):  # local testing only
        shutil.copyfile(os.environ["HA_EXPORT_BUNDLE"], BUNDLE)
    else:
        if not token:
            raise Abort("no SUPERVISOR_TOKEN; is homeassistant_api enabled?")
        bundle = build(WS_URL, token)
        BUNDLE.write_text(json.dumps(bundle, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    b = json.loads(BUNDLE.read_text())
    log(f"bundle: {len(b['dashboards'])} dashboards, {len(b['resources'])} resources")

    r = subprocess.run([sys.executable, "tools/split_export.py", str(BUNDLE)], cwd=REPO, capture_output=True, text=True)
    for line in r.stdout.splitlines():
        log("  " + line)
    drop_tools_overlay()
    if r.returncode != 0:
        tidy_clone()
        raise Abort(f"split_export.py failed:\n{r.stderr.strip()[-1500:]}")
    unmapped = [scrub(l) for l in r.stdout.splitlines() if l.startswith("!!")]
    if unmapped:
        notify("Dashboard Diary: dashboards not exported",
               "These dashboards are not in tools/areas.json, so they were skipped:\n" + "\n".join(unmapped),
               nid=NOTIFY_ID + "_warning")
    else:
        dismiss(NOTIFY_ID + "_warning")

    files = changed_files()
    known = set(git("ls-tree", "-r", "-t", "-z", "--name-only", default).stdout.split("\0"))
    hits = []
    for f in files:
        p = REPO / f
        text = p.read_text(encoding="utf-8", errors="replace") if p.is_file() else ""
        path = new_path_part(f, known)
        if any(leaks(text, k) or leaks(path, k) for k in private):
            hits.append(f)
    log(f"scrub gate: {len(files)} changed files checked, {len(hits)} with private values")
    if hits:
        tidy_clone()
        raise Abort("scrub gate: these files would contain a private value, so nothing was committed. "
                    "Add the value to private_map.json or remove it in HA:\n" + "\n".join(scrub(h) for h in hits))

    if not files:
        log("no changes in HA; nothing to commit")
        if not o["dry_run"]:
            push_pending(o, default)
        return
    areas = sorted({f.split("/")[1] if f.startswith("areas/") and f.count("/") > 1 else f.split("/")[0] for f in files})
    if o["dry_run"]:
        log(f"dry run: would commit {len(files)} files ({', '.join(areas)}); not committing or pushing")
        for f in files:  # a short hash of the (already scrubbed) file, to compare with a local run
            p = REPO / f
            digest = hashlib.sha256(p.read_bytes()).hexdigest()[:12] if p.is_file() else "deleted"
            log(f"  would commit {f}  {digest}")
        tidy_clone()
        return
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")
    git("add", "--all", "--", *files)
    git("commit", "--quiet", "-m", scrub(f"HA live export {now}: {', '.join(areas)}"))
    push_pending(o, default)


def push_pending(o, default):
    """Push bot commits that aren't on the remote yet. A merge of the default branch alone is not
    pushed, so the export branch only moves when HA changed. Never forced."""
    b = o["branch"]
    base = f"origin/{b}" if git("rev-parse", "--verify", "--quiet", f"refs/remotes/origin/{b}", check=False).returncode == 0 else default
    # only the export's own commits: on neither the remote export branch nor the default branch
    pending = git("rev-list", "--count", "--no-merges", "HEAD", f"^{base}", f"^{default}").stdout.strip()
    if pending in ("", "0"):
        return
    head = git("rev-parse", "--short", "HEAD").stdout.strip()
    r = git("push", "--quiet", "origin", f"HEAD:refs/heads/{b}", check=False)  # never forced
    if r.returncode != 0:
        raise Abort(f"push to {b} failed; commit {head} is kept and the next run tries again:\n{r.stderr.strip()}")
    log(f"pushed {head} to {b} ({pending} new commit{'s' if pending != '1' else ''})")


def run_once(o, state):
    try:
        run_export(o)
        if state.get("failed"):
            dismiss()
        state["failed"] = False
    except Exception as e:
        msg = str(e) if isinstance(e, Abort) else f"{type(e).__name__}: {e}"
        log("run failed: " + msg)
        notify("Dashboard Diary: export failed", msg)
        state["failed"] = True


def stdin_reader(q):
    for line in sys.stdin:
        line = line.strip()
        try:
            v = json.loads(line)
        except ValueError:
            v = line
        if isinstance(v, dict):
            v = v.get("command") or v.get("input") or ""
        if str(v).strip().lower() == "export":
            q.put("export")
        elif line:
            log("stdin: ignoring unknown input (send \"export\")")


def main():
    o = options()
    log(f"Dashboard Diary starting: branch {o['branch']}, every {o['interval_minutes']} min, "
        f"dry_run {'on' if o['dry_run'] else 'off'}")
    try:
        load_map()  # so even startup errors are logged with private values replaced
    except Abort as e:
        log(str(e))
    pub = ensure_key()
    log("deploy key (public, safe to share):")
    log(pub)
    if not o["repo"]:
        notify("Dashboard Diary: needs setup", "Set the 'repo' option to your repository's SSH URL, then restart the app.")
        log("set the 'repo' option, then restart the app")
        sys.exit(1)
    try:
        check_remote(o["repo"])
    except Abort as e:
        msg = str(e)
        log(msg)
        if any(s in msg for s in AUTH_ERRORS):
            log("check the 'repo' option, and add this deploy key to the repository on GitHub "
                "(Settings > Deploy keys > Add deploy key) with 'Allow write access' ticked, then restart the app:")
            log(pub)
            notify("Dashboard Diary: can't reach the repository",
                   "Check the 'repo' option, and add this app's deploy key to the repository with write access, "
                   "then restart the app. The key is printed in the app's log.")
            sys.exit(1)
        notify("Dashboard Diary: export failed", msg)  # e.g. network down at boot: keep the schedule running
    q, state = queue.Queue(), {"failed": True}  # first success clears any notice left from before a restart
    threading.Thread(target=stdin_reader, args=(q,), daemon=True).start()
    while True:
        log("export run starting")
        run_once(options(), state)
        try:
            q.get(timeout=o["interval_minutes"] * 60)
            log("export requested via stdin")
        except queue.Empty:
            pass
        while not q.empty():  # collapse repeated requests into one run
            q.get_nowait()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--once":  # local testing
        o, state = options(), {}
        run_once(o, state)
        sys.exit(1 if state.get("failed") else 0)
    main()
