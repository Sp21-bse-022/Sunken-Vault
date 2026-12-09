import os
import secrets
import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException, status
from fastapi.responses import HTMLResponse

from app.game.engine import InvalidAction, new_game, perform
from app.game.view import render
from app.models import ACTIONS, ActionRequest, NewGameRequest
from app.store import store

STATIC_DIR = Path(__file__).parent / "static"

# Set when a reverse proxy serves the app under a prefix and strips it before
# forwarding — e.g. nginx `location /game/ { proxy_pass http://…:7000/; }`
# needs ROOT_PATH=/game. Empty (the default) means served at the root.
ROOT_PATH = os.environ.get("ROOT_PATH", "").rstrip("/")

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


@app.get("/", include_in_schema=False)
def index() -> HTMLResponse:
    # The client resolves every API call against <base href>. Rewriting it
    # here is what lets one build serve correctly at any mount point.
    html = (STATIC_DIR / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(html.replace('<base href="/" />', f'<base href="{ROOT_PATH}/" />'))


@app.get("/health")
def health() -> dict[str, str | int]:
    return {"status": "ok", "games": len(store)}


@app.get("/actions")
def list_actions() -> dict[str, list[str]]:
    return {"actions": ACTIONS}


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
