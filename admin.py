#!/usr/bin/env python3
"""Administer the rooms in a registry database.

Run it where the database is; for production, that means over SSH. It needs
only python3. Doors are handled by eratta/patch_doors.py.

    python3 admin.py register https://your-game.example.com/ --name "The Yellow Room"
    python3 admin.py --db backrooms.db feature https://your-game.example.com/
"""
import argparse
import os
import re
import sqlite3
import sys
from pathlib import Path


def register(conn, args):
    # Same rule as require_web_url in main.py: players' browsers navigate to these.
    if not re.match(r"https?://[^/?#\\\s]", args.room, re.IGNORECASE):
        sys.exit("URL must start with http:// or https://")
    owner = None
    if args.owner_of:
        row = conn.execute("SELECT owner_token FROM rooms WHERE url = ?", (args.owner_of,)).fetchone()
        if not row or not row[0]:
            sys.exit(f"No owner found on {args.owner_of}")
        owner = row[0]

    row = conn.execute("SELECT is_active FROM rooms WHERE url = ?", (args.room,)).fetchone()
    if row is None:
        conn.execute(
            "INSERT INTO rooms (url, name, description, owner_token) VALUES (?, ?, ?, ?)",
            (args.room, args.name, args.description, owner),
        )
        return "registered"
    if row[0]:
        sys.exit("URL already registered and active.")
    # Anything not given stays as it was before the room was removed.
    conn.execute(
        """UPDATE rooms SET is_active = 1, name = COALESCE(?, name), description = COALESCE(?, description),
                            owner_token = COALESCE(?, owner_token)
           WHERE url = ?""",
        (args.name, args.description, owner, args.room),
    )
    return "restored"


def setter(column, value, done):
    def run(conn, args):
        changed = conn.execute(
            f"UPDATE rooms SET {column} = ? WHERE url = ? AND is_active = 1", (value, args.room)
        ).rowcount
        if not changed:
            sys.exit("Room not found.")
        return done
    return run


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--db", type=Path, default=os.environ.get("DB_PATH", "backrooms.db"),
                   help="database file (default: $DB_PATH, or backrooms.db)")
    commands = p.add_subparsers(dest="command", required=True)
    for name, run, text in (
        ("register", register, "register a room, or restore a removed one"),
        ("remove", setter("is_active", 0, "removed"), "deactivate a room"),
        ("feature", setter("is_featured", 1, "featured"), "mark a room as featured"),
        ("unfeature", setter("is_featured", 0, "unfeatured"), "remove a room's featured mark"),
    ):
        command = commands.add_parser(name, help=text)
        command.add_argument("room", help="the room's URL, exactly as registered")
        command.set_defaults(run=run)
        if name == "register":
            command.add_argument("--name")
            command.add_argument("--description")
            command.add_argument("--owner-of", metavar="URL", help="give the room the same owner as this one")
    args = p.parse_args()

    if not args.db.is_file():  # sqlite3 would create an empty one
        sys.exit(f"No database at {args.db}")
    conn = sqlite3.connect(args.db, timeout=30)
    try:
        with conn:
            done = args.run(conn, args)
    finally:
        conn.close()
    print(f"{done}: {args.room}")


if __name__ == "__main__":
    main()
