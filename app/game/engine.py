"""Turn resolution: field of view, movement, combat, descent."""

from dataclasses import dataclass, field
from random import Random

from app.game.dungeon import MAX_DEPTH, STAIRS, Level, generate_level
from app.game.entities import Monster, Player

SIGHT_RADIUS = 8
POTION_HEAL = 18
MAX_MESSAGES = 60

DIRECTIONS: dict[str, tuple[int, int]] = {
    "n": (0, -1),
    "s": (0, 1),
    "w": (-1, 0),
    "e": (1, 0),
    "ne": (1, -1),
    "nw": (-1, -1),
    "se": (1, 1),
    "sw": (-1, 1),
}


class InvalidAction(ValueError):
    """Raised when an action cannot be performed in the current state."""


@dataclass
class Game:
    id: str
    seed: int
    depth: int
    player: Player
    level: Level
    rng: Random
    status: str = "playing"  # playing | dead | won
    turn: int = 0
    messages: list[str] = field(default_factory=list)
    # Structured twin of `messages`, for a client that wants to style a hit
    # differently from a heal. `messages` keeps its exact wording and type —
    # tests assert on both, and parsing prose back into events is a silent
    # failure waiting for the first reword.
    events: list[dict] = field(default_factory=list)
    visible: set[tuple[int, int]] = field(default_factory=set)
    killed_by: str | None = None

    def log(self, message: str, kind: str = "info", **data) -> None:
        self.messages.append(message)
        del self.messages[:-MAX_MESSAGES]
        self.events.append({"turn": self.turn, "kind": kind, "text": message, **data})
        del self.events[:-MAX_MESSAGES]


def new_game(game_id: str, seed: int) -> Game:
    level = generate_level(seed, 1)
    player = Player(*level.entry)
    game = Game(
        id=game_id,
        seed=seed,
        depth=1,
        player=player,
        level=level,
        rng=Random(seed ^ 0x5EED),
    )
    game.log("You descend into the Sunken Vault. Find the Shard on depth 8.", "start")
    update_fov(game)
    return game


def line_of_sight(level: Level, x0: int, y0: int, x1: int, y1: int) -> bool:
    """Bresenham walk; walls block sight but are themselves visible."""
    dx, dy = abs(x1 - x0), abs(y1 - y0)
    sx = 1 if x0 < x1 else -1
    sy = 1 if y0 < y1 else -1
    err = dx - dy
    x, y = x0, y0
    while (x, y) != (x1, y1):
        if (x, y) != (x0, y0) and not level.walkable(x, y):
            return False
        err2 = err * 2
        if err2 > -dy:
            err -= dy
            x += sx
        if err2 < dx:
            err += dx
            y += sy
    return True


def update_fov(game: Game) -> None:
    level, player = game.level, game.player
    game.visible = set()
    for dy in range(-SIGHT_RADIUS, SIGHT_RADIUS + 1):
        for dx in range(-SIGHT_RADIUS, SIGHT_RADIUS + 1):
            if dx * dx + dy * dy > SIGHT_RADIUS * SIGHT_RADIUS:
                continue
            x, y = player.x + dx, player.y + dy
            if not (0 <= x < len(level.tiles[0]) and 0 <= y < len(level.tiles)):
                continue
            if line_of_sight(level, player.x, player.y, x, y):
                game.visible.add((x, y))
                level.explored[y][x] = True


def _roll_damage(rng: Random, attack: int, defense: int, spread: int = 3) -> int:
    return max(1, attack + rng.randint(0, spread) - defense)


def _attack_monster(game: Game, monster: Monster) -> None:
    damage = _roll_damage(game.rng, game.player.attack, monster.spec.defense)
    monster.hp -= damage
    monster.awake = True
    if monster.hp > 0:
        game.log(
            f"You hit the {monster.spec.name} for {damage}.",
            "player_hit",
            target=monster.spec.name,
            damage=damage,
            target_hp=monster.hp,
            target_max_hp=monster.spec.hp,
        )
        return
    game.level.monsters.remove(monster)
    game.player.kills += 1
    game.log(f"The {monster.spec.name} dies.", "kill", target=monster.spec.name)
    # Tagged here rather than inside grant_xp, which returns plain strings and
    # whose signature is asserted on by the engine tests.
    for message in game.player.grant_xp(monster.spec.xp):
        game.log(message, "level_up", level=game.player.level)


def _pick_up(game: Game) -> None:
    player = game.player
    for item in list(game.level.items):
        if (item.x, item.y) != (player.x, player.y):
            continue
        game.level.items.remove(item)
        if item.kind == "gold":
            player.gold += item.amount
            game.log(f"You pocket {item.amount} gold.", "loot", gold=item.amount)
        elif item.kind == "potion":
            player.potions += 1
            game.log("You pick up a healing potion.", "loot", potions=player.potions)
        elif item.kind == "shard":
            player.has_shard = True
            game.status = "won"
            game.log("You seize the Sunken Shard. The vault trembles — you win!", "win")


def _move_player(game: Game, direction: str) -> None:
    dx, dy = DIRECTIONS[direction]
    x, y = game.player.x + dx, game.player.y + dy
    monster = game.level.monster_at(x, y)
    if monster:
        _attack_monster(game, monster)
        return
    if not game.level.walkable(x, y):
        game.log("A wall blocks your way.", "blocked")
        return
    game.player.x, game.player.y = x, y
    _pick_up(game)


def _quaff(game: Game) -> None:
    player = game.player
    if player.potions <= 0:
        raise InvalidAction("You have no potions.")
    if player.hp >= player.max_hp:
        raise InvalidAction("You are already at full health.")
    player.potions -= 1
    healed = min(POTION_HEAL, player.max_hp - player.hp)
    player.hp += healed
    game.log(
        f"You quaff a potion and recover {healed} HP.",
        "heal",
        healed=healed,
        player_hp=player.hp,
    )


def _descend(game: Game) -> None:
    if game.level.tiles[game.player.y][game.player.x] != STAIRS:
        raise InvalidAction("There are no stairs here.")
    game.depth += 1
    game.level = generate_level(game.seed, game.depth)
    game.player.x, game.player.y = game.level.entry
    depth_note = " You sense the Shard nearby." if game.depth == MAX_DEPTH else ""
    game.log(f"You descend to depth {game.depth}.{depth_note}", "descend", depth=game.depth)


def _monster_turns(game: Game) -> None:
    player = game.player
    for monster in list(game.level.monsters):
        distance_sq = (monster.x - player.x) ** 2 + (monster.y - player.y) ** 2
        if not monster.awake:
            if distance_sq > SIGHT_RADIUS**2 or not line_of_sight(
                game.level, monster.x, monster.y, player.x, player.y
            ):
                continue
            monster.awake = True

        if max(abs(monster.x - player.x), abs(monster.y - player.y)) == 1:
            damage = _roll_damage(game.rng, monster.spec.attack, player.defense, spread=2)
            player.hp -= damage
            game.log(
                f"The {monster.spec.name} hits you for {damage}.",
                "monster_hit",
                source=monster.spec.name,
                damage=damage,
                player_hp=player.hp,
            )
            if player.hp <= 0:
                player.hp = 0
                game.status = "dead"
                game.killed_by = monster.spec.name
                game.log(
                    f"You are slain by the {monster.spec.name} on depth {game.depth}.",
                    "death",
                    killer=monster.spec.name,
                    depth=game.depth,
                )
                return
            continue

        step_x = (player.x > monster.x) - (player.x < monster.x)
        step_y = (player.y > monster.y) - (player.y < monster.y)
        for nx, ny in (
            (monster.x + step_x, monster.y + step_y),
            (monster.x + step_x, monster.y),
            (monster.x, monster.y + step_y),
        ):
            if (nx, ny) == (player.x, player.y):
                continue
            if game.level.walkable(nx, ny) and not game.level.monster_at(nx, ny):
                monster.x, monster.y = nx, ny
                break


def perform(game: Game, action: str) -> Game:
    """Apply one player action, then give every monster a turn."""
    if game.status != "playing":
        raise InvalidAction(f"This game is over ({game.status}).")

    if action in DIRECTIONS:
        _move_player(game, action)
    elif action == "wait":
        game.log("You wait.", "wait")
    elif action == "quaff":
        _quaff(game)
    elif action == "descend":
        _descend(game)
    else:
        raise InvalidAction(f"Unknown action: {action}")

    game.turn += 1
    if game.status == "playing":
        _monster_turns(game)
    update_fov(game)
    return game
