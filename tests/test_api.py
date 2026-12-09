import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.store import store

client = TestClient(app)


@pytest.fixture(autouse=True)
def _clean_store():
    store.clear()
    yield
    store.clear()


def new_game(seed: int = 42) -> dict:
    response = client.post("/games", json={"seed": seed})
    assert response.status_code == 201
    return response.json()


def test_health():
    body = client.get("/health").json()
    assert body["status"] == "ok"


def test_index_serves_the_ui():
    response = client.get("/")
    assert response.status_code == 200
    assert "Sunken Vault" in response.text


def test_index_carries_a_base_href_for_relative_api_calls():
    # The client resolves every fetch against <base href>; without it the
    # calls go to the site root and 404 behind a reverse-proxy prefix.
    response = client.get("/")
    assert '<base href="/" />' in response.text


def test_index_rewrites_base_href_from_proxy_header():
    # nginx strips its prefix before forwarding, so the request alone cannot
    # reveal the mount point — the proxy announces it with this header.
    body = client.get("/", headers={"X-Forwarded-Prefix": "/game"}).text
    assert '<base href="/game/" />' in body


def test_index_tolerates_a_trailing_slash_on_the_prefix():
    body = client.get("/", headers={"X-Forwarded-Prefix": "/game/"}).text
    assert '<base href="/game/" />' in body


@pytest.mark.parametrize(
    "hostile",
    [
        '/game" onload="alert(1)',  # breaks out of the href attribute
        "/game><script>x</script>",  # closes the tag entirely
        "game",  # no leading slash
        "//evil.example.com",  # protocol-relative, would retarget the API
    ],
)
def test_index_drops_an_unsafe_forwarded_prefix(hostile):
    # The value lands inside an HTML attribute, so anything unexpected is
    # discarded and the app falls back to serving at the root.
    body = client.get("/", headers={"X-Forwarded-Prefix": hostile}).text
    assert '<base href="/" />' in body
    assert "onload" not in body
    assert "evil.example.com" not in body


def test_create_game_returns_a_rendered_dungeon():
    state = new_game()
    assert state["status"] == "playing"
    assert state["depth"] == 1
    assert len(state["tiles"]) == state["height"]
    assert all(len(row) == state["width"] for row in state["tiles"])
    assert any("@" in row for row in state["tiles"])


def test_same_seed_returns_the_same_map():
    assert new_game(777)["tiles"] == new_game(777)["tiles"]


def test_fog_of_war_hides_most_of_the_map():
    state = new_game()
    unknown = sum(row.count(" ") for row in state["tiles"])
    assert unknown > state["width"] * state["height"] * 0.5


def test_action_advances_the_turn():
    state = new_game()
    after = client.post(f"/games/{state['id']}/actions", json={"action": "wait"}).json()
    assert after["turn"] == state["turn"] + 1


def test_get_game_round_trips():
    state = new_game()
    assert client.get(f"/games/{state['id']}").json()["id"] == state["id"]


def test_invalid_action_returns_409():
    state = new_game()
    response = client.post(f"/games/{state['id']}/actions", json={"action": "teleport"})
    assert response.status_code == 409


def test_descend_without_stairs_returns_409():
    state = new_game()
    response = client.post(f"/games/{state['id']}/actions", json={"action": "descend"})
    assert response.status_code == 409


def test_unknown_game_returns_404():
    assert client.get("/games/nope").status_code == 404
    assert client.post("/games/nope/actions", json={"action": "wait"}).status_code == 404


def test_delete_game():
    state = new_game()
    assert client.delete(f"/games/{state['id']}").status_code == 204
    assert client.get(f"/games/{state['id']}").status_code == 404


def test_seedless_request_still_creates_a_game():
    response = client.post("/games", json={})
    assert response.status_code == 201
    assert isinstance(response.json()["seed"], int)


def test_negative_seed_is_rejected():
    assert client.post("/games", json={"seed": -5}).status_code == 422


def test_actions_endpoint_lists_every_verb():
    actions = client.get("/actions").json()["actions"]
    assert {"n", "s", "e", "w", "wait", "quaff", "descend"} <= set(actions)


# --------------------------------------------------------------- phase 0 API
# The UX overhaul reads these fields; they are additive, so nothing above
# changes, but each needs a test or it can regress silently.


def test_bestiary_lists_every_monster_and_item_glyph():
    body = client.get("/bestiary").json()
    glyphs = {m["glyph"] for m in body["monsters"]}
    assert glyphs == {"r", "g", "s", "O", "W", "D"}
    assert body["items"] == {"potion": "!", "gold": "$", "shard": "*"}
    assert body["max_depth"] == 8


def test_bestiary_is_not_level_specific():
    # It must describe the game, never a particular dungeon — two different
    # seeds cannot produce different bestiaries, or it would leak level content.
    client.post("/games", json={"seed": 1})
    first = client.get("/bestiary").json()
    client.post("/games", json={"seed": 999})
    assert client.get("/bestiary").json() == first


def test_state_exposes_sight_radius_so_help_text_cannot_drift():
    from app.game.engine import SIGHT_RADIUS

    state = new_game()
    assert state["sight_radius"] == SIGHT_RADIUS


def _sighting(seeds=range(1, 40), steps=60):
    """First (payload, monster) where a monster is genuinely in view.

    Drives the engine directly rather than the HTTP client: the routes return
    render() verbatim, so the payload is identical, and the seed hunt costs
    milliseconds instead of hundreds of round trips. Scans rather than skips,
    so the assertions below always run.
    """
    from app.game.engine import InvalidAction, perform
    from app.game.engine import new_game as engine_new_game
    from app.game.view import render

    for seed in seeds:
        game = engine_new_game(f"probe{seed}", seed)
        for _ in range(steps):
            payload = render(game)
            if payload["visible_monsters"]:
                return game, payload, payload["visible_monsters"][0]
            if game.status != "playing":
                break
            try:
                perform(game, "e")
            except InvalidAction:
                break
    raise AssertionError("no monster sighted across any seed — spawn tables broken?")


def test_visible_monsters_carry_position_and_stats():
    _, payload, mob = _sighting()
    assert set(mob) >= {
        "key",
        "name",
        "glyph",
        "hp",
        "max_hp",
        "attack",
        "defense",
        "xp",
        "x",
        "y",
        "awake",
    }
    # The coordinates must point at that monster's own glyph on the map, which
    # is also the proof they reveal nothing the player cannot already see.
    assert payload["tiles"][mob["y"]][mob["x"]] == mob["glyph"]
    assert payload["light"][mob["y"]][mob["x"]] == "v"


def test_visible_monsters_stay_inside_the_field_of_view():
    from app.game.engine import perform
    from app.game.view import render

    game, payload, _ = _sighting()
    for _ in range(40):
        for mob in payload["visible_monsters"]:
            assert payload["light"][mob["y"]][mob["x"]] == "v", "leaked an unseen monster"
        if game.status != "playing":
            break
        perform(game, "e")
        payload = render(game)


def test_the_route_returns_the_enriched_monster_payload():
    # Guards the wiring: the engine-level tests above would still pass if a
    # route stopped returning render() unchanged.
    state = client.post("/games", json={"seed": 42}).json()
    assert "visible_monsters" in state
    assert "events" in state
    assert "sight_radius" in state


def test_events_mirror_messages_without_replacing_them():
    state = client.post("/games", json={"seed": 42}).json()
    assert isinstance(state["messages"][0], str), "messages must stay plain strings"
    assert state["events"][0]["kind"] == "start"
    assert state["events"][0]["text"] == state["messages"][0]


def test_events_classify_a_wall_bump():
    for seed in range(1, 20):
        state = client.post("/games", json={"seed": seed}).json()
        for _ in range(60):
            state = client.post(f"/games/{state['id']}/actions", json={"action": "n"}).json()
            if "blocked" in [e["kind"] for e in state["events"]]:
                return
            if state["status"] != "playing":
                break
    raise AssertionError("never bumped a wall — the map has no walls?")


def test_static_assets_are_served():
    # index.html links these relatively; without the StaticFiles mount they
    # 404 and the page renders unstyled with no behaviour at all.
    for path, kind in [("/static/style.css", "text/css"), ("/static/app.js", "javascript")]:
        response = client.get(path)
        assert response.status_code == 200, path
        assert kind in response.headers["content-type"]


def test_index_links_assets_relatively_so_a_prefix_applies():
    body = client.get("/", headers={"X-Forwarded-Prefix": "/game"}).text
    assert '<base href="/game/" />' in body
    # Absolute "/static/..." would escape the prefix and 404 behind nginx.
    assert 'href="static/style.css"' in body
    assert 'src="static/app.js"' in body
    assert '"/static/' not in body
