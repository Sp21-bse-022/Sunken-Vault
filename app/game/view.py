"""Turns a Game into the fog-of-war-filtered payload the client renders."""

from app.game.dungeon import MAX_DEPTH
from app.game.engine import SIGHT_RADIUS, Game
from app.game.entities import ITEM_GLYPHS

UNKNOWN = " "
VISIBLE = "v"
REMEMBERED = "m"


def render(game: Game) -> dict:
    level = game.level
    height, width = len(level.tiles), len(level.tiles[0])

    glyphs = [
        [level.tiles[y][x] if level.explored[y][x] else UNKNOWN for x in range(width)]
        for y in range(height)
    ]
    light = [
        [
            VISIBLE if (x, y) in game.visible else REMEMBERED if level.explored[y][x] else UNKNOWN
            for x in range(width)
        ]
        for y in range(height)
    ]

    # Items are remembered once seen; monsters only show while in view.
    for item in level.items:
        if level.explored[item.y][item.x]:
            glyphs[item.y][item.x] = ITEM_GLYPHS[item.kind]
    for monster in level.monsters:
        if (monster.x, monster.y) in game.visible:
            glyphs[monster.y][monster.x] = monster.spec.glyph
    glyphs[game.player.y][game.player.x] = "@"

    player = game.player
    return {
        "id": game.id,
        "seed": game.seed,
        "status": game.status,
        "depth": game.depth,
        "max_depth": MAX_DEPTH,
        "turn": game.turn,
        "width": width,
        "height": height,
        "tiles": ["".join(row) for row in glyphs],
        "light": ["".join(row) for row in light],
        "on_stairs": level.tiles[player.y][player.x] == ">",
        "player": {
            "x": player.x,
            "y": player.y,
            "hp": player.hp,
            "max_hp": player.max_hp,
            "attack": player.attack,
            "defense": player.defense,
            "level": player.level,
            "xp": player.xp,
            "xp_to_next": player.xp_to_next,
            "gold": player.gold,
            "potions": player.potions,
            "kills": player.kills,
            "has_shard": player.has_shard,
        },
        # Coordinates and stats leak nothing: these monsters are already
        # painted at exactly these cells in `tiles`, so a client could recover
        # the position by scanning for the glyph. The FOV filter below is what
        # enforces fog of war, and it is unchanged.
        "visible_monsters": sorted(
            (
                {
                    "key": m.spec.key,
                    "name": m.spec.name,
                    "glyph": m.spec.glyph,
                    "hp": m.hp,
                    "max_hp": m.spec.hp,
                    "attack": m.spec.attack,
                    "defense": m.spec.defense,
                    "xp": m.spec.xp,
                    "x": m.x,
                    "y": m.y,
                    # Asleep monsters have not noticed the player yet and will
                    # not move or attack until they do.
                    "awake": m.awake,
                }
                for m in level.monsters
                if (m.x, m.y) in game.visible
            ),
            key=lambda m: (m["name"], m["x"], m["y"]),
        ),
        # The engine retains MAX_MESSAGES; shipping only 12 of them was
        # throwing away scrollback the client never got the chance to show.
        "messages": game.messages[-60:],
        "events": game.events[-60:],
        "killed_by": game.killed_by,
        # So the fog-of-war help text cannot drift from the engine constant.
        "sight_radius": SIGHT_RADIUS,
        "score": player.gold
        + player.kills * 10
        + (game.depth - 1) * 50
        + (500 if player.has_shard else 0),
    }
