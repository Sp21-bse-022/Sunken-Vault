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
