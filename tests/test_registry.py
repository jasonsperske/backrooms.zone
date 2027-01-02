import importlib
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
LEVEL = "https://jasonsperske.github.io/level/"
ROOM = "https://example.com/room/"
OTHER = "https://example.com/other/"


@pytest.fixture
def client(monkeypatch, tmp_path):
    """Import main against an empty database; it reads its config on import."""
    monkeypatch.chdir(ROOT)
    monkeypatch.syspath_prepend(str(ROOT))
    monkeypatch.setenv("DB_PATH", str(tmp_path / "test.db"))
    sys.modules.pop("main", None)
    return TestClient(importlib.import_module("main").app)


def admin(*args):
    """Run admin.py on the test database, which it finds through DB_PATH."""
    return subprocess.run([sys.executable, ROOT / "admin.py", *args], capture_output=True, text=True)


def add_room(client, url=ROOM, token="owner"):
    return client.post("/rooms", json={"token": token, "url": url})


def owned_rooms(client, token="owner"):
    return {r["url"]: r for r in client.get("/doors", params={"token": token}).json()}


def add_door(client, door="a", room=ROOM, token="owner", **fields):
    return client.post("/rooms/doors", json={"token": token, "room_url": room, "game_door_id": door, **fields})


def edit_door(client, door_id, token="owner", **fields):
    return client.put(f"/rooms/doors/{door_id}", json={"token": token, **fields})


def walk(client, door="a", room=ROOM):
    return client.post("/door/resolve", json={"token": "player", "source": room, "game_door_id": door})


BAD_URLS = ["javascript:alert(1)", "JavaScript:alert(1)", " javascript:alert(1)", "java\tscript:alert(1)",
            "data:text/html,hi", "//example.com/", "https://", ""]


@pytest.mark.parametrize("url", BAD_URLS)
def test_only_web_urls_are_accepted(client, url):
    assert add_room(client, url).status_code == 422
    assert admin("register", url).returncode != 0
    add_room(client)
    assert add_door(client, dest_url=url).status_code == 422
    door = add_door(client).json()
    assert edit_door(client, door["id"], dest_url=url).status_code == 422


def test_urls_are_stored_untouched(client):
    url = "HTTPS://Example.com/a/?x=1&y=%20#z"
    assert add_room(client, url).status_code == 201
    assert client.get("/doors", params={"token": "owner"}).json()[0]["url"] == url


@pytest.mark.parametrize("url", [LEVEL + "fake/", "https://jasonsperske.github.io/doom/fake/"])
def test_trusted_urls_need_an_administrator(client, url):
    assert add_room(client, url).status_code == 403
    add_room(client)
    assert admin("register", url, "--name", "Real", "--owner-of", ROOM).returncode == 0
    assert owned_rooms(client)[url]["name"] == "Real"


def test_removed_room_cannot_be_taken_over(client):
    add_room(client)
    assert client.delete("/register", params={"url": ROOM, "token": "thief"}).status_code == 403
    assert client.delete("/register", params={"url": ROOM}).status_code == 422
    assert client.delete("/register", params={"url": ROOM, "token": "owner"}).status_code == 200
    assert add_room(client, token="thief").status_code == 403
    assert add_room(client, token="owner").json()["status"] == "reactivated"


def test_ownerless_room_needs_an_administrator(client):
    assert admin("register", ROOM).returncode == 0
    assert client.delete("/register", params={"url": ROOM, "token": ""}).status_code == 403
    assert admin("remove", ROOM).returncode == 0
    assert add_room(client, token="thief").status_code == 403
    assert admin("register", ROOM).stdout == f"restored: {ROOM}\n"


def test_restoring_a_room_keeps_its_details(client):
    client.post("/rooms", json={"token": "owner", "url": ROOM, "name": "Mine"})
    assert admin("register", ROOM).returncode != 0  # still active
    admin("remove", ROOM)
    assert owned_rooms(client) == {}
    assert admin("register", ROOM, "--description", "New").returncode == 0
    assert (owned_rooms(client)[ROOM]["name"], owned_rooms(client)[ROOM]["is_featured"]) == ("Mine", 0)


def test_featuring(client):
    add_room(client)
    assert admin("feature", ROOM).returncode == 0
    assert owned_rooms(client)[ROOM]["is_featured"] == 1
    assert admin("unfeature", ROOM).returncode == 0
    assert owned_rooms(client)[ROOM]["is_featured"] == 0
    assert admin("feature", OTHER).returncode != 0


def test_admin_needs_an_existing_database(tmp_path):
    missing = tmp_path / "missing.db"
    assert admin("--db", str(missing), "register", ROOM).returncode != 0
    assert not missing.exists()


def test_admin_is_not_available_over_http(client):
    add_room(client)
    assert client.post("/register", json={"url": OTHER}).status_code == 405
    assert client.post("/rooms/featured", params={"url": ROOM}).status_code in (404, 405)


def test_door_is_permanent_and_leads_back(client):
    add_room(client)
    add_room(client, OTHER)
    add_door(client, "a", dest_url=ROOM + "#a")
    add_door(client, "b", OTHER, dest_url=OTHER + "#b")
    assert walk(client).json() == {"destination": OTHER + "#b"}
    assert walk(client).json() == {"destination": OTHER + "#b"}
    assert walk(client, "b", OTHER).json() == {"destination": ROOM + "#a"}


def test_deleting_a_used_door_forgets_its_pairings(client):
    add_room(client)
    add_room(client, OTHER)
    door = add_door(client, "a").json()
    add_door(client, "b", OTHER)
    walk(client)
    assert len(client.get("/stats/player").json()) == 2
    url = f"/rooms/doors/{door['id']}"
    assert client.delete(url, params={"token": "thief"}).status_code == 403
    assert client.delete(url, params={"token": "owner"}).status_code == 200
    assert client.get("/stats/player").json() == []
    assert walk(client, "b", OTHER).status_code == 200


def test_renaming_a_door(client):
    add_room(client)
    add_door(client, "a")
    b = add_door(client, "b").json()
    assert edit_door(client, b["id"], game_door_id="a").status_code == 409
    assert edit_door(client, b["id"], game_door_id=None).status_code == 422
    assert edit_door(client, b["id"], game_door_id="c").status_code == 200
    assert add_door(client, "b").status_code == 201  # the old name is free again


def test_clearing_door_fields(client):
    add_room(client)
    door = add_door(client, label="Exit", dest_url=OTHER).json()
    assert edit_door(client, door["id"], label=None).json()["dest_url"] == OTHER
    assert edit_door(client, door["id"], dest_url=None).status_code == 200
    saved = client.get("/rooms/doors", params={"room_url": ROOM}).json()[0]
    assert (saved["game_door_id"], saved["label"], saved["dest_url"]) == ("a", None, None)


def test_doors_can_share_a_destination(client):
    add_room(client)
    assert add_door(client, "a", dest_url=OTHER).status_code == 201
    assert add_door(client, "b", dest_url=OTHER).status_code == 201
    assert add_door(client, "b").status_code == 409


def is_current(client, seed):
    return client.get(f"/seeds/{seed}").json()["current"]


def test_a_seed_lasts_until_it_is_reset(client):
    for room in "xy":
        assert admin("register", f"{LEVEL}{room}/").returncode == 0
        assert add_door(client, room=f"{LEVEL}{room}/").status_code in (201, 403)
    enter = lambda token="player": client.post("/door/resolve", json={"token": token}).json()["seed"]
    first = enter()
    assert first and enter() == first and is_current(client, first)
    other = enter("somebody else")
    assert other != first
    assert client.post("/settings/reset", json={"token": "player"}).status_code == 200
    second = enter()
    assert second not in (first, other)
    assert [is_current(client, s) for s in (first, second, other, "player")] == [False, True, True, False]


def test_only_our_own_levels_are_told_the_seed(client):
    add_room(client)
    assert client.post("/door/resolve", json={"token": "player"}).json() == {"destination": ROOM}


SINISTER = "https://jasonsperske.github.io/sinister/38/relativity/"


def test_sinister_levels_wait_for_players_who_ask(client):
    assert add_room(client, SINISTER).status_code == 403
    for url in (f"{LEVEL}x/", SINISTER):
        assert admin("register", url).returncode == 0
    enter = lambda: client.post("/door/resolve", json={"token": "player"}).json()
    assert {enter()["destination"] for _ in range(40)} == {f"{LEVEL}x/"}
    assert client.put("/settings", json={"token": "player", "depth": 2}).status_code == 200
    seen = [enter() for _ in range(60)]
    assert {r["destination"] for r in seen} == {f"{LEVEL}x/", SINISTER}
    assert all(r["seed"] for r in seen)


def test_players_from_before_seeds_get_one(client, tmp_path):
    import sqlite3
    db = sqlite3.connect(tmp_path / "test.db")
    db.executescript("DROP INDEX uq_user_seed; ALTER TABLE users DROP COLUMN seed; INSERT INTO users (token) VALUES ('old'), ('older');")
    db.close()
    sys.modules["main"].init_db()
    sys.modules["main"].init_db()
    assert admin("register", f"{LEVEL}x/").returncode == 0
    seeds = {client.post("/door/resolve", json={"token": t}).json()["seed"] for t in ("old", "older")}
    assert len(seeds) == 2 and None not in seeds
