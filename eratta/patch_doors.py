#!/usr/bin/env python3
"""Sync maze-3d's level doors into the backrooms database.

Refresh the door list whenever the mazes change (needs node and maze-3d):

    node eratta/list_level_doors.mjs ../maze-3d https://jasonsperske.github.io \
        > eratta/level_doors.json

Then patch a database (needs only python3, so this also runs on the server):

    python3 eratta/patch_doors.py --db backrooms.db                  # dry run
    python3 eratta/patch_doors.py --db backrooms.db --prune --apply

Adds missing rooms and doors, and corrects doors whose URL or label changed.
--prune also deletes doors the mazes no longer have, along with the player
collisions that point at them (those players get a new random pairing).
Rooms not listed in level_doors.json are never touched.
"""
import argparse
import json
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

# Shown to players; only used when the room isn't in the database yet.
# path suffix: (name, description, classification)
NEW_ROOMS = {
    "/level/3/plaster/": ("Peeling Plaster", None, "horror"),
    "/level/4/pt/": ("A Hallway", None, "horror"),
    "/level/5/staufs-house/": ("Stauf's House", None, "horror"),
    "/level/6/house/": ("More Floors Than It Should Have", None, "horror"),
    "/level/7/poolrooms/": ("Somebody Left the Water Running", None, "liminal"),
    "/level/8/level-c/": ("No Cars", None, "liminal"),
    "/level/9/cistern/": ("No Light but Yours", None, "horror"),
    "/level/10/ward-6/": ("A Light On Behind Every Door", None, "horror"),
    "/level/11/archive/": ("You Can See All of It", None, "liminal"),
    "/level/12/hotel/": ("The Numbers Are Not in Order", None, "liminal"),
    "/level/13/atrium/": ("Everything Is Shut", None, "liminal"),
    "/level/14/second-bell/": ("After the Bell", None, "horror"),
    "/level/15/outside/": ("Don't Look at the Stars", None, "liminal"),
    "/level/16/office/": ("Not Where You Left Them", None, "horror"),
    "/level/17/page/": ("Some of the Walls Have Been Crossed Out", None, "liminal"),
    "/level/18/gate-14/": ("Every Gate Is the Same Gate", None, "liminal"),
    "/level/19/stairwell-b/": ("There Is No Lobby", None, "liminal"),
    "/level/20/crawlspace/": ("Mind Your Head", None, "horror"),
    "/level/21/gallery/": ("Please Do Not Touch", None, "liminal"),
    "/level/22/flooded-stacks/": ("Overdue", None, "liminal"),
    "/level/23/hedge/": ("The Hedges Were Trimmed Today", None, "horror"),
    "/level/24/changing-rooms/": ("You Can Hear the Pool", None, "liminal"),
    "/level/25/motel/": ("Vacancy", None, "horror"),
    "/level/26/laundromat/": ("One of Them Is Still Turning", None, "liminal"),
    "/level/27/server-room/": ("They Go Out as You Pass", None, "ambient"),
    "/level/28/waiting-room/": ("Now Serving", None, "liminal"),
    "/level/29/showroom/": ("Nobody Lives in Any of These", None, "liminal"),
    "/level/30/snow-day/": ("Your Footprints Go On Ahead", None, "liminal"),
    "/level/31/sleeper/": ("The Next Stop", None, "liminal"),
    "/level/32/platform/": ("Stand Behind the Line", None, "liminal"),
    "/level/33/theatre/": ("Somebody Out There Coughed", None, "horror"),
    "/level/34/elevator/": ("Going Down", None, "puzzle"),
    "/level/35/model-home/": ("There Is a Light on Where You Are", None, "horror"),
    "/level/36/negative/": ("Leave the Light Off", None, "horror"),
    "/level/37/same-room/": ("One Thing Is Different", None, "puzzle"),
    "/level/38/relativity/": ("Escher", None, "liminal"),
    "/sinister/38/relativity/": ("Escher", None, "horror"),
    "/sinister/21/gallery/": ("Please Do Not Touch", None, "horror"),
    "/sinister/14/second-bell/": ("After the Bell", None, "horror"),
}
# New rooms get the same owner as this one, so they show up in manage-doors.
OWNER_FROM = "/level/0/house/"


def find_owner(conn, rooms):
    url = next(r["url"] for r in rooms if r["url"].endswith(OWNER_FROM))
    row = conn.execute("SELECT owner_token FROM rooms WHERE url = ?", (url,)).fetchone()
    if not row or not row[0]:
        sys.exit(f"No owner found on {url}; is this the right database?")
    return row[0]


def sync_room(conn, room, owner, prune):
    row = conn.execute("SELECT id FROM rooms WHERE url = ?", (room["url"],)).fetchone()
    created = row is None
    if row:
        room_id = row[0]
    else:
        suffix = next((s for s in NEW_ROOMS if room["url"].endswith(s)), None)
        if suffix is None:
            sys.exit(f"{room['url']} is new: add a name for it to NEW_ROOMS")
        room_id = conn.execute(
            "INSERT INTO rooms (url, name, description, classification, owner_token) VALUES (?, ?, ?, ?, ?)",
            (room["url"], *NEW_ROOMS[suffix], owner),
        ).lastrowid

    existing = {
        r[1]: r
        for r in conn.execute(
            "SELECT id, game_door_id, url, label, dest_url FROM doors WHERE room_id = ?", (room_id,)
        )
    }
    wanted = {d["game_door_id"] for d in room["doors"]}
    stale = [r[0] for gid, r in existing.items() if gid not in wanted]
    collisions = 0
    for door_id in stale:
        if prune:
            collisions += conn.execute(
                "DELETE FROM collisions WHERE exit_door_id = ? OR entrance_door_id = ?", (door_id, door_id)
            ).rowcount
            conn.execute("DELETE FROM doors WHERE id = ?", (door_id,))

    added = updated = 0
    for d in room["doors"]:
        old = existing.get(d["game_door_id"])
        values = (d["dest_url"], d["label"], d["dest_url"])
        if old is None:
            conn.execute(
                "INSERT INTO doors (url, label, dest_url, room_id, game_door_id) VALUES (?, ?, ?, ?, ?)",
                (*values, room_id, d["game_door_id"]),
            )
            added += 1
        elif tuple(old[2:]) != values:
            conn.execute("UPDATE doors SET url = ?, label = ?, dest_url = ? WHERE id = ?", (*values, old[0]))
            updated += 1

    print(f"{room['url']}{'  (new room)' if created else ''}")
    print(f"    {added} added, {updated} updated, {len(wanted) - added - updated} unchanged")
    if stale:
        print(f"    {len(stale)} stale " + (
            f"deleted, with {collisions} collisions" if prune else "kept (use --prune to delete)"))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--db", required=True, type=Path)
    p.add_argument("--doors", type=Path, default=Path(__file__).with_name("level_doors.json"))
    p.add_argument("--prune", action="store_true", help="delete doors that no longer exist")
    p.add_argument("--apply", action="store_true", help="save the changes (default is a dry run)")
    args = p.parse_args()

    if not args.db.is_file():
        sys.exit(f"No database at {args.db}")
    rooms = json.loads(args.doors.read_text())

    conn = sqlite3.connect(args.db, timeout=30, isolation_level=None)
    conn.execute("PRAGMA foreign_keys = ON")

    if args.apply:
        backup = args.db.with_name(f"{args.db.stem}-{datetime.now():%Y%m%d-%H%M%S-%f}.bak.db")
        dst = sqlite3.connect(backup)
        conn.backup(dst)
        dst.close()
        print(f"Backup: {backup}\n")

    conn.execute("BEGIN IMMEDIATE")
    try:
        owner = find_owner(conn, rooms)
        for room in rooms:
            sync_room(conn, room, owner, args.prune)
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT" if args.apply else "ROLLBACK")
    print("\nSaved." if args.apply else "\nDry run, nothing saved. Add --apply to save.")


if __name__ == "__main__":
    main()
