# Sunken Vault

A turn-based roguelike served by FastAPI, with a playable browser client.
Eight levels down, a Shard. Everything in between wants you dead.

Every dungeon is generated from a seed, so **the entire game engine is
deterministic** — the same seed plus the same key presses always produce the
same run. That makes a game, of all things, genuinely unit-testable, which is
why it works as a CI/CD target.

```
        ########
    #####......#     @  you              !  potion
    #.g.......>#     r g s O W D  monsters
    #...!...####     $  gold          *  the Shard
    #..@..#          >  stairs down
    #..$..#          fog of war: unseen tiles stay dark,
    #######          explored tiles dim when out of sight
```

## Run it

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload
```

Open <http://127.0.0.1:8000> to play, or <http://127.0.0.1:8000/docs> for the API.

## Play

| Keys | Action |
| --- | --- |
| arrows / `wasd` / `hjkl` | move or attack |
| `y` `u` `b` `n` | diagonals |
| `.` | wait a turn |
| `q` | quaff a healing potion |
| `>` | take the stairs down |

Moving into a monster attacks it. Monsters only act after you do, so there is
always time to think. Kills give XP; levelling restores you to full health.
Paste a seed in the box to replay an exact dungeon.

## API

| Method | Path | Description |
| --- | --- | --- |
| `GET` | `/` | the browser client |
| `GET` | `/health` | health check + live game count |
| `GET` | `/actions` | every valid action verb |
| `POST` | `/games` | start a run (`{"seed": 1234}`, or omit for random) |
| `GET` | `/games/{id}` | current state |
| `POST` | `/games/{id}/actions` | take a turn (`{"action": "n"}`) |
| `DELETE` | `/games/{id}` | abandon a run |

Responses are fog-of-war filtered server-side — the client is never sent map
it hasn't earned. Illegal moves return `409` with a reason; unknown games `404`.

```bash
ID=$(curl -s -X POST localhost:8000/games -H 'content-type: application/json' \
       -d '{"seed":42}' | python3 -c 'import sys,json;print(json.load(sys.stdin)["id"])')
curl -s -X POST localhost:8000/games/$ID/actions \
     -H 'content-type: application/json' -d '{"action":"e"}'
```

## Docker

Three stages: `builder` installs dependencies into a venv, `test` runs the
suite against them, `runtime` carries only Python, that venv, and the app — no
compilers, no pip cache, no test code.

```bash
docker build -t sunken-vault .            # runtime image (255MB)
docker run --rm -p 8000:8000 sunken-vault
```

Run the suite as a build step — the build fails if tests fail:

```bash
docker build --target test -t sunken-vault:test .
```

The runtime image runs as the unprivileged `vault` user (uid 10001) and ships
a `HEALTHCHECK` that polls `/health`. Override the port with `-e PORT=9000`.

## CI/CD

GitHub Actions — [`.github/workflows/ci.yml`](.github/workflows/ci.yml).
`bitbucket-pipelines.yml` is kept alongside it as a reference and is not wired
to anything.

| Trigger | Jobs |
| --- | --- |
| push to `main` | preflight -> lint + test -> sonarqube -> build-and-push -> deploy |
| pull request | lint + test -> sonarqube |
| push to any other branch | lint + test |

Lint and test run in parallel. Runs on a branch are cancelled when a newer
commit lands; runs on `main` are not, because a half-finished deploy is worse
than a few wasted minutes.

### Secrets

Settings -> Secrets and variables -> Actions -> **Secrets**:

| Secret | Used by |
| --- | --- |
| `SONAR_HOST_URL` | sonarqube — e.g. `http://100.x.y.z:9000` |
| `SONAR_TOKEN` | sonarqube |
| `DOCKERHUB_USERNAME` | build-and-push, deploy |
| `DOCKERHUB_TOKEN` | build-and-push |
| `TS_AUTHKEY` | sonarqube, deploy — a **reusable, ephemeral** key tagged `tag:ci` |
| `DEPLOY_HOST` | deploy — the server's tailnet IP or MagicDNS name |

And under **Variables** (optional, not secret):

| Variable | Default |
| --- | --- |
| `IMAGE_NAME` | `sunken-vault` |
| `COVERAGE_THRESHOLD` | `85` |

The `preflight` job fails fast on `main` if any required secret is empty, so a
missing value costs one minute instead of a full pipeline.

### Reaching SonarQube from a GitHub runner

The `sonarqube` and `deploy` jobs join your tailnet with
`tailscale/github-action` as ephemeral nodes. Three things have to be true or
the Sonar job hangs until it times out:

1. **SonarQube must listen beyond loopback.** `sonarqube/.env` ships with
   `SONAR_BIND=127.0.0.1`. Set it to `0.0.0.0` (or the host's tailnet IP) and
   `docker compose up -d` again.
2. **`SONAR_HOST_URL` must be an IP, not a MagicDNS name.** The scan and
   quality-gate actions run inside Docker containers, which don't inherit the
   runner's MagicDNS resolver.
3. **The machine running SonarQube has to be online** for the whole job, and
   your tailnet ACLs must let the ephemeral `gha-*` nodes reach port `9000`
   on it and port `22` on the deploy host.

### Tailscale SSH instead of a deploy key

The deploy job authenticates with the ephemeral runner's own tailnet identity
rather than a stored private key, so there is no `DEPLOY_SSH_KEY` secret to
leak or rotate. Three things have to line up:

1. The home server runs `tailscale up --ssh` and carries `tag:server`.
2. The `TS_AUTHKEY` secret is a key tagged `tag:ci` — the ACL grants access by
   tag, so an untagged node is refused at the policy layer, not by sshd.
3. The tailnet ACL has an `ssh` rule with **`"action": "accept"`** from
   `tag:ci` to `tag:server` for the `deploy` user. `"check"` requires an
   interactive browser re-auth, which no CI job can complete — it hangs until
   the step times out.

Tagging the server removes it from `autogroup:self`, so keep a separate
`ssh` rule letting your own devices reach `tag:server` or you lose interactive
access to your own machine.

`SONAR_SCANNER_SKIP_JRE_PROVISIONING=true` is set on the scan step. Without it
the scanner pulls an entire JRE from your SonarQube server on every run — which
over a tunnel is most of the build.

The quality gate reads a verdict; it does not define one. The coverage
condition lives in SonarQube itself — see [`sonarqube/README.md`](sonarqube/README.md).

## Serving behind a reverse proxy

The client resolves every API call against `<base href>` rather than the site
root, and the server rewrites that tag from the `ROOT_PATH` environment
variable. One image therefore serves correctly at `/` or under a prefix,
without a rebuild.

| Arrangement | nginx |
| --- | --- |
| At the root | `location / { proxy_pass http://127.0.0.1:7000; }` |
| Under `/game/` | `location /game/ { proxy_pass http://127.0.0.1:7000/; proxy_set_header X-Forwarded-Prefix /game; }` |

The trailing slash on `proxy_pass` is what strips the prefix. Without it the
app receives `/game/games` and returns 404 — the failure looks like a broken
frontend rather than a proxy mistake, because the page loads and only the API
calls underneath it fail.

`location /game` without a trailing slash is a prefix match: it also captures
`/games`, and a `proxy_pass` ending in `/` then rewrites that to `/s`. The page
loads and only the API calls fail, so it presents as a broken frontend.
[`deploy/nginx-sunken-vault.conf`](deploy/nginx-sunken-vault.conf) is a drop-in
`location` block that avoids this.

nginx announces the mount point with `X-Forwarded-Prefix`, so the proxy config
is the only place the prefix appears — no environment variable, and moving the
app needs no redeploy. `ROOT_PATH` remains as a fallback for running the
container without a proxy.

The header is validated before it reaches the `<base href>` attribute.
`//evil.example.com` is a plausible-looking path but a protocol-relative URL,
and would silently retarget every API call to another origin; it and anything
else unexpected is discarded in favour of the root.

The container publishes on `127.0.0.1:7000`, so nginx is the only listener
reachable from outside the host.

## Layout

```
app/
  main.py            routes
  models.py          request schemas
  store.py           in-memory game store (LRU-capped)
  game/
    entities.py      player, monsters, items, depth-scaled spawn tables
    dungeon.py       seeded room-and-corridor generation
    engine.py        FOV, movement, combat, descent — one turn at a time
    view.py          fog-of-war rendering
  static/index.html  the client
tests/               58 tests
Dockerfile           builder -> test -> runtime
deploy/              nginx reverse-proxy config
.github/workflows/   GitHub Actions pipeline
```

## Test

```bash
pytest
```

58 tests covering generation determinism, combat, levelling, line of sight,
win/lose conditions, and the HTTP surface — including a parametrised check that
**every seed produces a winnable final depth**.

## Balance

Tuned against a greedy bot that fights everything it meets and drinks at 45%
health. Across 120 seeded runs it wins ~51%, and its deaths land on depths 5-8:

```
d5:2  d6:12  d7:16  d8:29
```

Early floors are a warm-up; wraiths and the cave dragon are where runs end.
