import secrets
import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException, status
from fastapi.responses import FileResponse

from app.game.engine import InvalidAction, new_game, perform
from app.game.view import render
from app.models import ACTIONS, ActionRequest, NewGameRequest
from app.store import store

STATIC_DIR = Path(__file__).parent / "static"

app = FastAPI(
    title="Sunken Vault",
    description=(
        "A seeded turn-based roguelike. Every dungeon is reproducible from its "
        "seed, so the whole engine is deterministic and testable."
    ),
    version="1.0.0",
)


@app.get("/", include_in_schema=False)
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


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
