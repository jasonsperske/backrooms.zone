import importlib
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
LEVEL = "https://jasonsperske.github.io/level/"
ROOM = "https://example.com/room/"
OTHER = "https://example.com/other/"
ADMIN = {"X-API-Key": "secret"}


def load(monkeypatch, tmp_path, key):
    """Import main against an empty database; it reads its config on import."""
    monkeypatch.chdir(ROOT)
    monkeypatch.syspath_prepend(str(ROOT))
    monkeypatch.setenv("DB_PATH", str(tmp_path / "test.db"))
    if key is None:
        monkeypatch.delenv("REGISTER_KEY", raising=False)
    else:
        monkeypatch.setenv("REGISTER_KEY", key)
    sys.modules.pop("main", None)
    return TestClient(importlib.import_module("main").app)


@pytest.fixture
def client(monkeypatch, tmp_path):
    return load(monkeypatch, tmp_path, "secret")


def add_room(client, url=ROOM, token="owner", **kw):
    return client.post("/rooms", json={"token": token, "url": url}, **kw)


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
    assert client.post("/register", json={"url": url}, headers=ADMIN).status_code == 422
    add_room(client)
    assert add_door(client, dest_url=url).status_code == 422
    door = add_door(client).json()
    assert edit_door(client, door["id"], dest_url=url).status_code == 422


def test_urls_are_stored_untouched(client):
    url = "HTTPS://Example.com/a/?x=1&y=%20#z"
    assert add_room(client, url).status_code == 201
    assert client.get("/doors", params={"token": "owner"}).json()[0]["url"] == url


@pytest.mark.parametrize("url", [LEVEL + "fake/", "https://jasonsperske.github.io/doom/fake/"])
def test_trusted_urls_need_the_admin_key(client, url):
    assert add_room(client, url).status_code == 403
    assert add_room(client, url, headers=ADMIN).status_code == 201


def test_removed_room_cannot_be_taken_over(client):
    add_room(client)
    client.delete("/register", params={"url": ROOM}, headers=ADMIN)
    assert add_room(client, token="thief").status_code == 403
    assert add_room(client, token="owner").json()["status"] == "reactivated"


def test_ownerless_removed_room_needs_the_admin_key(client):
    client.post("/register", json={"url": ROOM}, headers=ADMIN)
    client.delete("/register", params={"url": ROOM}, headers=ADMIN)
    assert add_room(client, token="thief").status_code == 403
    assert client.post("/register", json={"url": ROOM}, headers=ADMIN).status_code == 201


@pytest.mark.parametrize("configured", [None, ""])
@pytest.mark.parametrize("sent", ["changeme", "", None])
def test_admin_is_locked_without_a_key(monkeypatch, tmp_path, configured, sent):
    client = load(monkeypatch, tmp_path, configured)
    headers = {} if sent is None else {"X-API-Key": sent}
    add_room(client)
    assert client.post("/register", json={"url": OTHER}, headers=headers).status_code == 403
    assert client.delete("/register", params={"url": ROOM}, headers=headers).status_code == 403
    assert client.post("/rooms/featured", params={"url": ROOM}, headers=headers).status_code == 403
    assert client.delete("/rooms/featured", params={"url": ROOM}, headers=headers).status_code == 403


def test_featuring_with_the_admin_key(client):
    add_room(client)
    assert client.post("/rooms/featured", params={"url": ROOM}, headers=ADMIN).status_code == 200
    assert client.delete("/rooms/featured", params={"url": ROOM}, headers=ADMIN).status_code == 200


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
