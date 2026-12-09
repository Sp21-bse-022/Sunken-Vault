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
