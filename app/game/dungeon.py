"""Room-and-corridor dungeon generation. Everything derives from a seeded RNG."""

from dataclasses import dataclass, field
from random import Random

from app.game.entities import MONSTER_KINDS, Item, Monster, spawn_table

WIDTH = 56
HEIGHT = 26
MAX_DEPTH = 8

WALL = "#"
FLOOR = "."
STAIRS = ">"


@dataclass
class Rect:
    x: int
    y: int
    w: int
    h: int

    @property
    def center(self) -> tuple[int, int]:
        return self.x + self.w // 2, self.y + self.h // 2

    def intersects(self, other: "Rect") -> bool:
        return (
            self.x - 1 <= other.x + other.w
            and self.x + self.w + 1 >= other.x
            and self.y - 1 <= other.y + other.h
            and self.y + self.h + 1 >= other.y
        )


@dataclass
class Level:
    depth: int
    tiles: list[list[str]]
    explored: list[list[bool]]
    monsters: list[Monster] = field(default_factory=list)
    items: list[Item] = field(default_factory=list)
    entry: tuple[int, int] = (0, 0)

    def walkable(self, x: int, y: int) -> bool:
        if not (0 <= x < WIDTH and 0 <= y < HEIGHT):
            return False
        return self.tiles[y][x] != WALL

    def monster_at(self, x: int, y: int) -> Monster | None:
        return next((m for m in self.monsters if m.x == x and m.y == y), None)


def _carve_room(tiles: list[list[str]], room: Rect) -> None:
    for y in range(room.y, room.y + room.h):
        for x in range(room.x, room.x + room.w):
            tiles[y][x] = FLOOR


def _carve_corridor(
    tiles: list[list[str]], a: tuple[int, int], b: tuple[int, int], rng: Random
) -> None:
    ax, ay = a
    bx, by = b
    if rng.random() < 0.5:
        legs = [((ax, bx), ay, True), ((ay, by), bx, False)]
    else:
        legs = [((ay, by), ax, False), ((ax, bx), by, True)]
    for (start, end), fixed, horizontal in legs:
        step = 1 if end >= start else -1
        for v in range(start, end + step, step):
            if horizontal:
                tiles[fixed][v] = FLOOR
            else:
                tiles[v][fixed] = FLOOR


def _room_tiles(room: Rect) -> list[tuple[int, int]]:
    return [(x, y) for y in range(room.y, room.y + room.h) for x in range(room.x, room.x + room.w)]


def generate_level(seed: int, depth: int) -> Level:
    """Deterministic: the same (seed, depth) always yields the same level."""
    rng = Random(seed * 1000 + depth)
    tiles = [[WALL] * WIDTH for _ in range(HEIGHT)]
    rooms: list[Rect] = []

    for _ in range(140):
        if len(rooms) >= 11:
            break
        w, h = rng.randint(5, 11), rng.randint(4, 6)
        room = Rect(rng.randint(1, WIDTH - w - 2), rng.randint(1, HEIGHT - h - 2), w, h)
        if any(room.intersects(other) for other in rooms):
            continue
        _carve_room(tiles, room)
        if rooms:
            _carve_corridor(tiles, rooms[-1].center, room.center, rng)
        rooms.append(room)

    level = Level(
        depth=depth,
        tiles=tiles,
        explored=[[False] * WIDTH for _ in range(HEIGHT)],
        entry=rooms[0].center,
    )

    occupied = {rooms[0].center}

    def free_spot(room: Rect) -> tuple[int, int] | None:
        for _ in range(30):
            spot = (
                rng.randint(room.x, room.x + room.w - 1),
                rng.randint(room.y, room.y + room.h - 1),
            )
            if spot not in occupied:
                occupied.add(spot)
                return spot
        return None

    if depth < MAX_DEPTH:
        sx, sy = rooms[-1].center
        tiles[sy][sx] = STAIRS
        occupied.add((sx, sy))
    else:
        # The run must always be winnable: fall back to a deterministic scan
        # if the random placement attempts all land on occupied tiles.
        spot = free_spot(rooms[-1]) or next(
            (p for p in _room_tiles(rooms[-1]) if p not in occupied),
            rooms[-1].center,
        )
        occupied.add(spot)
        level.items.append(Item("shard", *spot))

    table = spawn_table(depth)
    kinds = [k for k, _ in table]
    weights = [w for _, w in table]

    for room in rooms[1:]:
        for _ in range(rng.randint(0, 1 + depth * 2 // 3)):
            spot = free_spot(room)
            if not spot:
                continue
            kind = rng.choices(kinds, weights=weights)[0]
            level.monsters.append(Monster(kind, *spot, hp=MONSTER_KINDS[kind].hp))

    for room in rooms:
        if rng.random() < 0.55:
            spot = free_spot(room)
            if spot:
                level.items.append(Item("gold", *spot, amount=rng.randint(5, 18) * depth))
        if rng.random() < 0.38:
            spot = free_spot(room)
            if spot:
                level.items.append(Item("potion", *spot))

    return level
