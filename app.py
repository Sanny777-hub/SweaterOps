#!/usr/bin/env python3
"""SweaterOps — a personal GitHub attention agent running in a Fly Sprite.

Stdlib only. Talks to GitHub exclusively through the Sprite connector
gateway (no token in this process): the gateway base URL is discovered
at runtime via `sprite-env connectors find github`, or overridden with
the GITHUB_GATEWAY_URL environment variable for local development.
"""
import html
import json
import os
import subprocess
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("PORT", "8080"))
MAX_REPOS = int(os.environ.get("MAX_REPOS", "12"))
STALE_DAYS = int(os.environ.get("STALE_DAYS", "14"))
CACHE_SECONDS = int(os.environ.get("CACHE_SECONDS", "300"))

_gateway = None
_cache = {"at": 0.0, "brief": None}
_lock = threading.Lock()


def discover_gateway():
    """Find the GitHub connector gateway base URL. No auth header needed:
    the Sprite gateway attaches the OAuth credential itself."""
    global _gateway
    if _gateway:
        return _gateway
    env = os.environ.get("GITHUB_GATEWAY_URL")
    if env:
        _gateway = env.rstrip("/")
        return _gateway
    out = subprocess.run(
        ["sprite-env", "connectors", "find", "github"],
        capture_output=True, text=True, timeout=20,
    )
    if out.returncode != 0:
        raise RuntimeError(f"sprite-env connectors find failed: {out.stderr.strip()[:200]}")
    data = json.loads(out.stdout)
    connector = data.get("connector") or {}
    url = connector.get("gateway_base_url")
    if not url:
        raise RuntimeError("GitHub connector not connected to this Sprite")
    _gateway = url.rstrip("/")
    return _gateway


def gh(path):
    req = urllib.request.Request(
        discover_gateway() + path,
        headers={"Accept": "application/vnd.github+json",
                 "User-Agent": "SweaterOps/1.0"},
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        return json.loads(resp.read().decode("utf-8"))


def parse_ts(ts):
    if not ts:
        return None
    try:
        return datetime.strptime(ts, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def age_days(ts, now=None):
    dt = parse_ts(ts)
    if dt is None:
        return None
    now = now or datetime.now(timezone.utc)
    return max(0, (now - dt).days)


def attention_score(item, now=None):
    """Rank open issues/PRs: stale first, PRs before issues, then oldest."""
    age = age_days(item.get("updated_at"), now) or 0
    stale = 1 if age >= STALE_DAYS else 0
    is_pr = 1 if "pull_request" in item else 0
    return (stale, is_pr, age)


def build_brief(now=None):
    now = now or datetime.now(timezone.utc)
    user = gh("/user")
    repos = gh("/user/repos?sort=updated&per_page=30&type=owner")
    # Public demo: never surface private repos.
    repos = [r for r in repos if not r.get("archived") and not r.get("private")][:MAX_REPOS]
    attention, repo_rows, errors = [], [], []
    total_stars = total_forks = 0
    for repo in repos:
        total_stars += repo.get("stargazers_count", 0)
        total_forks += repo.get("forks_count", 0)
        row = {
            "full_name": repo["full_name"],
            "html_url": repo["html_url"],
            "description": repo.get("description") or "",
            "stars": repo.get("stargazers_count", 0),
            "forks": repo.get("forks_count", 0),
            "open_issues": repo.get("open_issues_count", 0),
            "pushed_at": repo.get("pushed_at"),
            "fork": bool(repo.get("fork")),
        }
        repo_rows.append(row)
        if row["open_issues"] == 0:
            continue
        try:
            items = gh(f"/repos/{repo['full_name']}/issues?state=open&per_page=30")
        except Exception as exc:  # honest per-repo error, keep going
            errors.append({"repo": repo["full_name"], "error": str(exc)[:200]})
            continue
        for it in items:
            age = age_days(it.get("updated_at"), now)
            attention.append({
                "repo": repo["full_name"],
                "number": it["number"],
                "title": it["title"],
                "html_url": it["html_url"],
                "is_pr": bool("pull_request" in it),
                "updated_at": it.get("updated_at"),
                "age_days": age,
                "stale": age is not None and age >= STALE_DAYS,
                "comments": it.get("comments", 0),
                "_score": attention_score(it, now),
            })
    attention.sort(key=lambda a: a["_score"], reverse=True)
    for a in attention:
        del a["_score"]
    return {
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "user": {
            "login": user.get("login"),
            "html_url": user.get("html_url"),
            "avatar_url": user.get("avatar_url"),
            "public_repos": user.get("public_repos"),
            "followers": user.get("followers"),
        },
        "totals": {
            "repos_scanned": len(repo_rows),
            "stars": total_stars,
            "forks": total_forks,
            "open_items": len(attention),
            "stale_items": sum(1 for a in attention if a["stale"]),
            "open_prs": sum(1 for a in attention if a["is_pr"]),
        },
        "attention": attention[:25],
        "repos": repo_rows,
        "errors": errors,
    }


def get_brief(force=False):
    with _lock:
        if not force and _cache["brief"] and time.time() - _cache["at"] < CACHE_SECONDS:
            return _cache["brief"], True
        brief = build_brief()
        _cache.update(at=time.time(), brief=brief)
        return brief, False


def esc(v):
    return html.escape(str(v if v is not None else ""), quote=True)


def render(brief, cached):
    t, u = brief["totals"], brief["user"]
    items = ""
    for a in brief["attention"]:
        kind = "PR" if a["is_pr"] else "ISSUE"
        badge = '<span class="stale">STALE</span>' if a["stale"] else ""
        items += (
            f'<li>{badge}<span class="kind">{kind}</span> '
            f'<a href="{esc(a["html_url"])}">{esc(a["repo"])}#{a["number"]}</a> '
            f'{esc(a["title"])} <small>({a["age_days"]}d quiet, {a["comments"]} comments)</small></li>'
        )
    if not items:
        items = "<li>Nothing open needs you. The sweater is calm. 🎄</li>"
    repos = ""
    for r in brief["repos"]:
        repos += (
            f'<tr><td><a href="{esc(r["html_url"])}">{esc(r["full_name"])}</a>'
            f'{" (fork)" if r["fork"] else ""}</td>'
            f'<td>{esc(r["description"][:70])}</td>'
            f'<td>★ {r["stars"]}</td><td>⑂ {r["forks"]}</td>'
            f'<td>{r["open_issues"]} open</td></tr>'
        )
    errs = "".join(
        f'<li>{esc(e["repo"])}: {esc(e["error"])}</li>' for e in brief["errors"])
    err_block = f'<div class="errors"><h2>⚠ Partial failures</h2><ul>{errs}</ul></div>' if errs else ""
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>SweaterOps — GitHub attention brief</title><style>
body{{margin:0;font-family:Georgia,serif;color:#fff8e7;
background:repeating-linear-gradient(45deg,#7a0c0c 0 28px,#0d5c2e 28px 56px,#7a0c0c 56px 84px,#f4e3c1 84px 92px)}}
.wrap{{max-width:880px;margin:24px auto;padding:24px;background:rgba(20,40,24,.93);
border:6px dashed #ffd75e;border-radius:18px;box-shadow:0 0 40px #000}}
h1{{text-align:center;font-size:2.4em;margin:.1em;color:#ffd75e;text-shadow:3px 3px #7a0c0c}}
.sub{{text-align:center;color:#cdeac0}}
.stats{{display:flex;flex-wrap:wrap;gap:10px;justify-content:center;margin:18px 0}}
.stat{{background:#7a0c0c;border:3px dotted #ffd75e;border-radius:12px;padding:10px 16px;text-align:center}}
.stat b{{font-size:1.6em;display:block;color:#ffd75e}}
a{{color:#9be7ff}} li{{margin:.45em 0;line-height:1.45}}
.kind{{background:#0d5c2e;border:1px solid #ffd75e;border-radius:6px;padding:1px 7px;font-size:.8em}}
.stale{{background:#ffd75e;color:#7a0c0c;font-weight:bold;border-radius:6px;padding:1px 7px;margin-right:6px}}
table{{width:100%;border-collapse:collapse}} td{{padding:6px;border-bottom:1px dotted #ffd75e55}}
.errors{{background:#5c0d0d;border:2px solid #ff8a8a;border-radius:12px;padding:10px 18px}}
form{{text-align:center}} button{{background:#ffd75e;color:#7a0c0c;font-weight:bold;font-size:1.05em;
border:3px solid #0d5c2e;border-radius:999px;padding:10px 26px;cursor:pointer}}
footer{{text-align:center;color:#cdeac0;font-size:.9em;margin-top:18px}}
</style></head><body><div class="wrap">
<h1>🧶 SweaterOps 🦌</h1>
<p class="sub">Your personal GitHub guard-elf, living in a Fly Sprite.<br>
Watching <a href="{esc(u["html_url"])}">@{esc(u["login"])}</a> ·
brief generated {esc(brief["generated_at"])}{' (cached)' if cached else ''}</p>
<div class="stats">
<div class="stat"><b>{t["repos_scanned"]}</b>repos scanned</div>
<div class="stat"><b>{t["open_items"]}</b>open items</div>
<div class="stat"><b>{t["stale_items"]}</b>stale &gt;{STALE_DAYS}d</div>
<div class="stat"><b>{t["open_prs"]}</b>open PRs</div>
<div class="stat"><b>★ {t["stars"]}</b>stars</div>
<div class="stat"><b>⑂ {t["forks"]}</b>forks</div>
</div>
<h2>🎁 Needs your attention (stale first)</h2><ol>{items}</ol>
{err_block}
<h2>🎄 Repos on the nice list</h2><table>{repos}</table>
<form method="post" action="/refresh"><button>↻ Re-knit the brief</button></form>
<footer>SweaterOps · Fly Hack-mas 2026 · GitHub via Sprite connector ·
<a href="/api/brief">JSON</a> · <a href="/healthz">health</a></footer>
</div></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_body(self, code, body, ctype):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        try:
            if self.path == "/healthz":
                self.send_body(200, json.dumps({"ok": True, "service": "sweaterops"}),
                               "application/json")
            elif self.path == "/api/brief":
                brief, cached = get_brief()
                self.send_body(200, json.dumps({**brief, "cached": cached}),
                               "application/json")
            elif self.path in ("/", "/index.html"):
                brief, cached = get_brief()
                self.send_body(200, render(brief, cached), "text/html; charset=utf-8")
            else:
                self.send_body(404, "not found", "text/plain")
        except Exception as exc:
            self.send_body(502, json.dumps({"ok": False, "error": str(exc)[:300]}),
                           "application/json")

    def do_POST(self):
        if self.path == "/refresh":
            try:
                brief, _ = get_brief(force=True)
                self.send_body(200, render(brief, False), "text/html; charset=utf-8")
            except Exception as exc:
                self.send_body(502, json.dumps({"ok": False, "error": str(exc)[:300]}),
                               "application/json")
        else:
            self.send_body(404, "not found", "text/plain")


if __name__ == "__main__":
    print(f"SweaterOps listening on :{PORT}", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), Handler).serve_forever()
