# BACKROOMS.ZONE — Door Registry

> *Best viewed in Netscape Navigator 3.0 at 640×480*

---

## What is this?

We found it on an old backup tape. A ZIP file inside a ZIP file inside a folder called `FINAL_FINAL_v3_USE_THIS`. The timestamp said 1996. Nobody remembers writing it.

**Backrooms Zone** is a door registry for games set in the Backrooms. Developers register their game's exit URLs here. When a player steps through a door, the registry assigns them a destination they haven't visited yet — and remembers it forever. The same door always goes the same place. There's no going back.

At least, that's what the original README.TXT said. We're still piecing things together.

---

## Getting it running again

The original ran on something called "CGI-BIN". We've ported it to Python/FastAPI because the server it ran on is in a landfill somewhere in New Jersey.

### Requirements

- Python 3.11+
- [uv](https://github.com/astral-sh/uv) (recommended) or pip

### Install & run

```bash
# Install dependencies
uv sync

# Start the server
uv run uvicorn main:app --reload
```

Open `http://localhost:8000` in your browser. Try not to use Netscape Navigator.

### Run the tests

```bash
uv run pytest
```

### Environment variables

| Variable | Default | Description |
|---|---|---|
| `DB_PATH` | `backrooms.db` | Path to the SQLite database |

---

## How it works

Each participating game gets a **URL** registered in the registry. When a player walks through a door in-game, the game calls `/door/resolve` with the player's unique token and their current room's URL. The registry returns a destination URL the player hasn't visited yet — and from that point on, that door always leads to the same place.

Players get a **token** stored in `localStorage` — unique to their machine, persistent across sessions. Their entire path through the backrooms is recorded.

### Reality depth

Not every room is equally real. In **Edit > Preferences** a player picks how far down their doors may lead. Each depth includes the ones above it:

| Depth | Name | What's there |
|---|---|---|
| 1 | Solid (default) | The core Backrooms: levels on the VR-capable engine |
| 2 | Flickering | Retro rooms, and levels that pass for Solid ones and are not safe |
| 3 | Unmapped | Any room we don't recognize, including new submissions |
| 4 | Dissolved | Text |

A room's depth comes from its URL: see `ROOM_DEPTHS` in `main.py`. If no room exists within a player's depth, doors open to the next depth that has one.

Doors already opened keep their destination. To start over, reset the level seed on the same page. It forgets the player's path but keeps their token, since that token also owns their registered rooms.

Each path has a **seed**, a random name that is replaced when it's reset. The levels receive it, Solid or sinister, when a player arrives, as `#bz_seed=` on the URL, and chalk the doors that player has used. When the seed changes, or `/seeds/{seed}` says it is no longer current, they wipe the chalk off.

### API overview

| Endpoint | Method | Description |
|---|---|---|
| `/door` | GET | Browser entry point — redirects to the door resolution page |
| `/door/resolve` | POST | Resolve a door transition for a player token |
| `/settings` | GET | Read a player's settings |
| `/settings` | PUT | Set a player's depth (1–4) |
| `/settings/reset` | POST | Forget every door a player has opened |
| `/seeds/{seed}` | GET | Whether a seed is still current |
| `/rooms` | POST | Register a new room (public, token-authenticated) |
| `/register` | DELETE | Deactivate a room (owner token) |
| `/doors` | GET | List active rooms owned by a token |
| `/api/docs` | GET | Auto-generated API docs (FastAPI/Swagger) |

---

## Registering a room

Any game can register its exit door via the public endpoint:

```bash
curl -X POST https://backrooms.zone/rooms \
  -H "Content-Type: application/json" \
  -d '{
    "token": "your-player-token",
    "url": "https://your-game.example.com/",
    "name": "The Yellow Room",
    "description": "Humid. Fluorescent. The hum never stops.",
    "classification": "liminal"
  }'
```

Valid `classification` values: `exploration`, `puzzle`, `horror`, `ambient`, `liminal`, `other`

URLs must be `http://` or `https://`. Solid and Flickering URLs are reserved, so they can't be registered this way. A removed room can only be restored by its owner. An administrator can do both.

---

## Administration

There are no admin endpoints and no admin key. Anyone who can reach the database over SSH is an administrator. On the server, from the project directory and as the user the service runs as:

```bash
python3 admin.py register https://your-game.example.com/ --name "The Yellow Room"
python3 admin.py remove https://your-game.example.com/
python3 admin.py feature https://your-game.example.com/
python3 admin.py unfeature https://your-game.example.com/
```

These change the database at `DB_PATH`, or `backrooms.db` if that isn't set; use `--db` before the command to pick another. To give a room an owner, add `--owner-of` with the URL of a room they already own.

To reach production from your machine, put its SSH alias (a `Host` from `~/.ssh/config`) in `.production-host`, which git ignores:

```bash
echo your-alias > .production-host
ssh "$(cat .production-host)"
```

Doors have their own script, which only shows what it would do until you add `--apply`:

```bash
python3 eratta/patch_doors.py --db backrooms.db
```

---

## Deployment

It runs on a Linux server as a systemd service, behind nginx. Clone the project, install its dependencies as [the user it runs as](#deploying-a-new-version), and describe the service in `/etc/systemd/system/backrooms.service`:

```ini
[Unit]
Description=Backrooms Zone
After=network.target

[Service]
User=backrooms
WorkingDirectory=/path/to/backrooms.zone
ExecStart=/path/to/backrooms.zone/.venv/bin/uvicorn main:app --host 127.0.0.1 --port 8000
Restart=always

[Install]
WantedBy=multi-user.target
```

The `backrooms` user must own the project directory, because the database and its backups are written there. nginx should pass requests to `http://127.0.0.1:8000`.

### Deploying a new version

Pull and sync as `backrooms`, not as root. Then restart the service as root:

```bash
cd /path/to/backrooms.zone
sudo -u backrooms git pull
sudo -u backrooms env UV_PYTHON_INSTALL_DIR=/path/to/python UV_CACHE_DIR=/path/to/uv-cache \
  uv sync --frozen --no-dev
systemctl restart backrooms
```

If root runs `uv sync`, `.venv` can end up pointing at a Python inside `/root`. The service can't open that, and stops with `Permission denied`. To recover, delete `.venv`, give the project back to `backrooms` with `chown -hR`, and run the steps above. If systemd has given up by then, run `systemctl reset-failed backrooms` before the restart.

The two `UV_` variables are for a `backrooms` user with no home directory. Point them at directories it can write to, outside the project, and use the same ones every time.

---

## Project structure

```
backrooms.zone/
├── main.py          # FastAPI app — all routes and DB logic
├── admin.py         # Room administration, run on the server
├── eratta/          # Keeps the levels' doors in sync
├── pyproject.toml   # Dependencies
├── backrooms.db     # SQLite database (created on first run)
└── static/
    ├── retro.css         # The shared window: menus, buttons, dialogs
    ├── retro.js          # The shared token, registry calls and menu bar
    ├── index.html        # The registry homepage (circa 1996)
    ├── go.html           # Door transition page
    ├── settings.html     # Reality depth and level seed
    ├── manage-doors.html # Doors of the rooms you own
    └── found-a-room.html # Room submission form
```

---

## Contributing

If you find a door that doesn't lead anywhere, open an issue. If you find a door that leads somewhere it shouldn't, close it quietly and don't tell anyone.

---

*&copy; 1996&ndash;present Backrooms Zone. All doors reserved.*
