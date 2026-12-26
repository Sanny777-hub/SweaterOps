# 🧶 SweaterOps

A personal GitHub attention agent that lives in a [Fly Sprite](https://fly.io/sprites),
built for **Fly Hack-mas 2026** (build window 26 Dec 2026 – 1 Jan 2027).

It guards your GitHub account and knits one ranked brief: which open issues
and PRs need you first (stale > 14 days first, PRs before issues), plus
stars/forks across your most recently updated repos — all served in a
deliberately tacky ugly-sweater UI.

## How it works

- **Runtime:** one Python 3 stdlib-only process (`app.py`) inside the Sprite,
  registered as the `http` service on port 8080.
- **GitHub access:** exclusively through the Sprite **GitHub connector**
  gateway. The app discovers the gateway at runtime with
  `sprite-env connectors find github`; no token ever enters the process,
  the repo, or the UI. The connector grant is name-prefix scoped to
  Sprites starting with `sweaterops`.
- **Bounded:** scans at most 12 repos, 30 open items per repo, caches the
  brief for 5 minutes. Per-repo failures are reported honestly in the UI
  instead of failing the whole brief.

## Endpoints

| Path | What |
|---|---|
| `/` | Ugly-sweater attention brief (HTML) |
| `/api/brief` | Same brief as JSON |
| `/refresh` | POST — force re-knit (bypass cache) |
| `/healthz` | Liveness JSON |

## Run locally

```sh
GITHUB_GATEWAY_URL=http://sprite.internal/v1/gateway/github/<connection-id> \
  python3 app.py
python3 -m unittest discover -s tests
```

Inside a Sprite no env var is needed; discovery is automatic.

## Deploy to a Sprite

```sh
fly sprites create -o <org> sweaterops --skip-console
# connect the GitHub connector in the Fly dashboard, prefix: sweaterops
fly sprites exec -s sweaterops -- mkdir -p /home/sprite/sweaterops
fly sprites file push -s sweaterops app.py /home/sprite/sweaterops/app.py
fly sprites exec -s sweaterops -- sprite-env services create http \
  --cmd /usr/bin/python3 --args /home/sprite/sweaterops/app.py \
  --http-port 8080 --dir /home/sprite/sweaterops
```

MIT licensed. Knitted with spite and tinsel. 🦌
