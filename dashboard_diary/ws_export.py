#!/usr/bin/env python3
"""Build the same export bundle as the browser snippet, over HA's WebSocket API.

Usage:  tools/ws_export.py [<url>] [-o bundle.json] [--token-env NAME] [--env-file secrets.env]
  <url>         http(s)://host:8123, ws(s)://host:8123/api/websocket,
                or ws://supervisor/core/websocket from inside an add-on
                (default: $HA_URL, or HA_URL in --env-file)
  --token-env   environment variable that holds the access token (default HA_TOKEN;
                an add-on uses SUPERVISOR_TOKEN). The token is never taken on the command
                line, so it can't show up in `ps` or shell history, and it is never printed.
  --env-file    KEY=VALUE file to read the token variable from (e.g. the gitignored secrets.env)
  -o            output file (default: _incoming/bundle.json)

Output shape, key order and compact JSON match the browser snippet's JSON.stringify:
  {"exported_at", "dashboards", "configs": {id: config}, "resources"}
Read-only: it sends only lovelace/dashboards/list, lovelace/config and lovelace/resources.
Needs the `websockets` package (pip install websockets).
"""
import argparse, json, os
from datetime import datetime, timezone
from pathlib import Path

from websockets.sync.client import connect


def ws_url(url):
    url = url.rstrip("/")
    if url.startswith(("ws://", "wss://")):
        return url
    if url.startswith(("http://", "https://")):
        return "ws" + url[4:] + "/api/websocket"
    raise SystemExit(f"ws_export: unsupported URL scheme: {url}")


def read_env_file(path, name):
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if line.startswith("export "):
            line = line[7:]
        k, sep, v = line.partition("=")
        if sep and k.strip() == name:
            return v.strip().strip("'\"")
    return None


class HA:
    def __init__(self, url, token):
        # max_size=None: inline cards make lovelace/resources several MB
        self.ws = connect(ws_url(url), max_size=None, open_timeout=20, close_timeout=5)
        first = json.loads(self.ws.recv(timeout=20))
        if first.get("type") != "auth_required":
            raise SystemExit(f"ws_export: unexpected greeting: {first.get('type')}")
        self.ws.send(json.dumps({"type": "auth", "access_token": token}))
        reply = json.loads(self.ws.recv(timeout=20))
        if reply.get("type") != "auth_ok":
            raise SystemExit(f"ws_export: authentication failed ({reply.get('type')})")
        self.next_id = 1

    def call(self, msg, missing_ok=False):
        mid = self.next_id; self.next_id += 1
        self.ws.send(json.dumps({"id": mid, **msg}))
        while True:
            reply = json.loads(self.ws.recv(timeout=60))
            if reply.get("id") != mid:
                continue
            if not reply.get("success"):
                err = reply.get("error") or {}
                if missing_ok and err.get("code") == "config_not_found":
                    return None  # a dashboard created but never edited has no config yet
                raise SystemExit(f"ws_export: {msg['type']} failed: {err.get('code')} {err.get('message')}")
            return reply["result"]

    def close(self):
        self.ws.close()


def build(url, token):
    ha = HA(url, token)
    try:
        dashboards = ha.call({"type": "lovelace/dashboards/list"})
        configs = {d["id"]: ha.call({"type": "lovelace/config", "url_path": d["url_path"]}, missing_ok=True) for d in dashboards}
        resources = ha.call({"type": "lovelace/resources"})
    finally:
        ha.close()
    now = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    return {"exported_at": now, "dashboards": dashboards, "configs": configs, "resources": resources}


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("url", nargs="?", help="default: $HA_URL, or HA_URL in --env-file")
    p.add_argument("-o", "--output", default=str(Path(__file__).resolve().parent.parent / "_incoming" / "bundle.json"))
    p.add_argument("--token-env", default="HA_TOKEN")
    p.add_argument("--env-file")
    a = p.parse_args()
    token = os.environ.get(a.token_env) or (read_env_file(a.env_file, a.token_env) if a.env_file else None)
    if not token:
        raise SystemExit(f"ws_export: no token in ${a.token_env}" + (f" or {a.env_file}" if a.env_file else ""))
    url = a.url or os.environ.get("HA_URL") or (read_env_file(a.env_file, "HA_URL") if a.env_file else None)
    if not url:
        raise SystemExit("ws_export: give a URL, or set HA_URL")
    bundle = build(url, token)
    out = Path(a.output); out.parent.mkdir(parents=True, exist_ok=True)
    # separators/ensure_ascii match JSON.stringify, so the file looks like a browser export
    out.write_text(json.dumps(bundle, separators=(",", ":"), ensure_ascii=False), encoding="utf-8")
    print(f"ws_export: {len(bundle['dashboards'])} dashboards, {len(bundle['resources'])} resources -> {out}")


if __name__ == "__main__":
    main()
