"""Engine tests. Everything is seeded, so these are fully deterministic."""

import contextlib

import pytest

from app.game.dungeon import FLOOR, MAX_DEPTH, STAIRS, generate_level
from app.game.engine import InvalidAction, line_of_sight, new_game, perform
from app.game.entities import Item, Monster, Player


def test_same_seed_generates_identical_level():
    a = generate_level(1234, 3)
    b = generate_level(1234, 3)
    assert a.tiles == b.tiles
    assert [(m.kind, m.x, m.y) for m in a.monsters] == [(m.kind, m.x, m.y) for m in b.monsters]


def test_different_seeds_generate_different_levels():
    assert generate_level(1, 1).tiles != generate_level(2, 1).tiles


def test_level_has_walkable_entry_and_stairs():
    level = generate_level(99, 1)
    assert level.walkable(*level.entry)
    stairs = [
        (x, y) for y, row in enumerate(level.tiles) for x, tile in enumerate(row) if tile == STAIRS
    ]
    assert len(stairs) == 1


def test_final_depth_holds_the_shard_and_no_stairs():
    level = generate_level(7, MAX_DEPTH)
    assert any(item.kind == "shard" for item in level.items)
    assert all(STAIRS not in row for row in level.tiles)


def test_player_levels_up_and_gains_stats():
    player = Player()
    messages = player.grant_xp(player.xp_to_next)
    assert player.level == 2
    assert player.max_hp > 26
    assert messages


def test_move_into_wall_does_not_move_player():
    game = new_game("t", 42)
    # Box the player in so every direction is a wall.
    for y, row in enumerate(game.level.tiles):
        for x in range(len(row)):
            if (x, y) != (game.player.x, game.player.y):
                game.level.tiles[y][x] = "#"
    game.level.monsters.clear()
    before = (game.player.x, game.player.y)
    perform(game, "n")
    assert (game.player.x, game.player.y) == before
    assert "wall" in game.messages[-1].lower()


def test_moving_into_a_monster_attacks_it():
    game = new_game("t", 42)
    game.level.monsters.clear()
    target = (game.player.x + 1, game.player.y)
    game.level.tiles[target[1]][target[0]] = FLOOR
    game.level.monsters.append(Monster("rat", *target, hp=4))
    perform(game, "e")
    assert (game.player.x, game.player.y) != target
    assert any("rat" in m for m in game.messages)


def test_killing_a_monster_grants_xp_and_removes_it():
    game = new_game("t", 42)
    game.level.monsters.clear()
    target = (game.player.x + 1, game.player.y)
    game.level.tiles[target[1]][target[0]] = FLOOR
    game.level.monsters.append(Monster("rat", *target, hp=1))
    perform(game, "e")
    assert game.level.monsters == []
    assert game.player.kills == 1
    assert game.player.xp > 0


def test_walking_over_gold_collects_it():
    game = new_game("t", 42)
    game.level.monsters.clear()
    target = (game.player.x + 1, game.player.y)
    game.level.tiles[target[1]][target[0]] = FLOOR
    game.level.items.clear()
    game.level.items.append(Item("gold", *target, amount=25))
    perform(game, "e")
    assert game.player.gold == 25
    assert game.level.items == []


def test_quaff_heals_and_consumes_a_potion():
    game = new_game("t", 42)
    game.player.hp = 5
    potions = game.player.potions
    perform(game, "quaff")
    assert game.player.hp > 5
    assert game.player.potions == potions - 1


def test_quaff_without_potions_is_rejected():
    game = new_game("t", 42)
    game.player.potions = 0
    game.player.hp = 1
    with pytest.raises(InvalidAction):
        perform(game, "quaff")


def test_descend_requires_stairs():
    game = new_game("t", 42)
    with pytest.raises(InvalidAction):
        perform(game, "descend")


def test_descend_advances_depth_and_rebuilds_level():
    game = new_game("t", 42)
    game.player.x, game.player.y = next(
        (x, y)
        for y, row in enumerate(game.level.tiles)
        for x, tile in enumerate(row)
        if tile == STAIRS
    )
    perform(game, "descend")
    assert game.depth == 2
    assert game.level.walkable(game.player.x, game.player.y)


def test_picking_up_the_shard_wins_the_game():
    game = new_game("t", 42)
    game.level.monsters.clear()
    target = (game.player.x + 1, game.player.y)
    game.level.tiles[target[1]][target[0]] = FLOOR
    game.level.items.append(Item("shard", *target))
    perform(game, "e")
    assert game.status == "won"
    assert game.player.has_shard


def test_player_death_ends_the_game():
    game = new_game("t", 42)
    game.level.monsters.clear()
    game.player.hp = 1
    game.player.defense = 0
    spot = (game.player.x + 1, game.player.y)
    game.level.tiles[spot[1]][spot[0]] = FLOOR
    game.level.monsters.append(Monster("dragon", *spot, hp=99, awake=True))
    perform(game, "wait")
    assert game.status == "dead"
    assert game.player.hp == 0


def test_actions_rejected_after_game_over():
    game = new_game("t", 42)
    game.status = "dead"
    with pytest.raises(InvalidAction):
        perform(game, "n")


def test_unknown_action_is_rejected():
    game = new_game("t", 42)
    with pytest.raises(InvalidAction):
        perform(game, "fly")


def test_line_of_sight_is_blocked_by_walls():
    level = generate_level(5, 1)
    x, y = level.entry
    for row in level.tiles:
        for i in range(len(row)):
            row[i] = FLOOR
    assert line_of_sight(level, x, y, x + 4, y)
    level.tiles[y][x + 2] = "#"
    assert not line_of_sight(level, x, y, x + 4, y)


def test_fov_marks_tiles_explored():
    game = new_game("t", 42)
    assert game.level.explored[game.player.y][game.player.x]
    assert len(game.visible) > 1


def test_identical_seeds_replay_identically():
    def run(seed: int) -> tuple:
        game = new_game("t", seed)
        for action in ["e", "e", "s", "s", "w", "wait", "n", "e", "s", "w"]:
            with contextlib.suppress(InvalidAction):
                perform(game, action)
        player = game.player
        return (player.hp, player.x, player.y, player.gold, tuple(game.messages))

    assert run(2024) == run(2024)


@pytest.mark.parametrize("seed", range(1, 25))
def test_every_final_depth_is_winnable(seed):
    """The Shard must exist on the last depth for every seed."""
    level = generate_level(seed, MAX_DEPTH)
    shards = [item for item in level.items if item.kind == "shard"]
    assert len(shards) == 1
    assert level.walkable(shards[0].x, shards[0].y)
