from pydantic import BaseModel, Field

from app.game.engine import DIRECTIONS

ACTIONS = [*sorted(DIRECTIONS), "wait", "quaff", "descend"]


class NewGameRequest(BaseModel):
    seed: int | None = Field(
        default=None,
        ge=0,
        le=2**31 - 1,
        description="Omit for a random dungeon; pass a seed to replay the same one.",
    )


class ActionRequest(BaseModel):
    action: str = Field(description=f"One of: {', '.join(ACTIONS)}")
