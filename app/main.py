import os
import re
import secrets
import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles

from app.game.dungeon import MAX_DEPTH
from app.game.engine import InvalidAction, new_game, perform
from app.game.entities import ITEM_GLYPHS, MONSTER_KINDS
from app.game.view import render
from app.models import ACTIONS, ActionRequest, NewGameRequest
from app.store import store

STATIC_DIR = Path(__file__).parent / "static"

# Fallback for when no proxy announces a prefix — running the container
# directly, say. A proxy's X-Forwarded-Prefix header takes precedence.
ROOT_PATH = os.environ.get("ROOT_PATH", "").rstrip("/")

# The prefix is interpolated into a <base href> attribute, so it is validated
# rather than trusted. Only nginx can reach this container (it binds
# 127.0.0.1), but a header that reaches an HTML attribute unchecked is how
# markup injection starts; anything unexpected is dropped and the app falls
# back to serving at the root.
# The (?!/) matters: "//evil.example.com" is a valid path-looking string but
# a protocol-relative URL in a <base href>, which would silently retarget
# every API call to another origin.
_SAFE_PREFIX = re.compile(r"\A/(?!/)[A-Za-z0-9._~-]+(?:/[A-Za-z0-9._~-]+)*\Z")


def _resolve_prefix(forwarded: str | None) -> str:
    """Mount point to write into <base href>, proxy header first."""
    raw = (forwarded or ROOT_PATH).strip().rstrip("/")
    if not raw or ".." in raw:
        return ""
    return raw if _SAFE_PREFIX.match(raw) else ""


# ROOT_PATH is read above only to rewrite <base href>. The ASGI root_path
# that fixes generated URLs in /docs is passed to uvicorn instead — the
# FastAPI(root_path=...) parameter is deprecated.
app = FastAPI(
    title="Sunken Vault",
    description=(
        "A seeded turn-based roguelike. Every dungeon is reproducible from its "
        "seed, so the whole engine is deterministic and testable."
    ),
    version="1.0.0",
)


# index.html is served by the route below so its <base href> can be rewritten;
# everything else beside it (stylesheet, script) is served straight from disk.
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
def index(request: Request) -> HTMLResponse:
    # The client resolves every API call against <base href>. nginx strips its
    # prefix before forwarding, so the request alone cannot reveal the mount
    # point — the proxy has to announce it via X-Forwarded-Prefix.
    prefix = _resolve_prefix(request.headers.get("x-forwarded-prefix"))
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(html.replace('<base href="/" />', f'<base href="{prefix}/" />'))


@app.get("/health")
def health() -> dict[str, str | int]:
    return {"status": "ok", "games": len(store)}


@app.get("/actions")
def list_actions() -> dict[str, list[str]]:
    return {"actions": ACTIONS}


@app.get("/bestiary")
def bestiary() -> dict:
    """The glyph legend and creature stats, so the UI never hardcodes them.

    Derived from the same constants the engine uses, and describes the game in
    general rather than any particular dungeon — it reveals nothing about a
    level the player has not explored.
    """
    return {
        "max_depth": MAX_DEPTH,
        "monsters": [
            {
                "key": k.key,
                "name": k.name,
                "glyph": k.glyph,
                "hp": k.hp,
                "attack": k.attack,
                "defense": k.defense,
                "xp": k.xp,
                "min_depth": k.min_depth,
            }
            for k in MONSTER_KINDS.values()
        ],
        "items": ITEM_GLYPHS,
    }


@app.post("/games", status_code=status.HTTP_201_CREATED)
def create_game(payload: NewGameRequest | None = None) -> dict:
    seed = payload.seed if payload else None
    if seed is None:
        seed = secrets.randbelow(2**31)
    game = store.put(new_game(uuid.uuid4().hex[:12], seed))
    return render(game)


@app.get("/games/{game_id}")
def get_game(game_id: str) -> dict:
    return render(_load(game_id))


@app.post("/games/{game_id}/actions")
def act(game_id: str, payload: ActionRequest) -> dict:
    game = _load(game_id)
    try:
        perform(game, payload.action)
    except InvalidAction as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return render(game)


@app.delete("/games/{game_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_game(game_id: str) -> None:
    if not store.delete(game_id):
        raise HTTPException(status_code=404, detail="Game not found")


def _load(game_id: str):
    game = store.get(game_id)
    if game is None:
        raise HTTPException(status_code=404, detail="Game not found")
    return game
