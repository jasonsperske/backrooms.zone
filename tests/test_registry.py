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
