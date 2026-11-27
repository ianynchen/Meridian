"""The fixture source repository `shop` of the live tests that read Git (and of the unit test
that checks it resolves the way a run reads a source)."""

import subprocess
from pathlib import Path
from uuid import uuid4

APP = '''"""A small HTTP service: GET /orders lists orders from the database module."""
from http.server import BaseHTTPRequestHandler, HTTPServer

import db


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        self.send_response(200)
        self.end_headers()
        self.wfile.write(repr(db.all_orders()).encode())


HTTPServer(("", 8000), Handler).serve_forever()
'''
DB = '''"""The database module: one SQLite file holds the orders."""
import sqlite3


def all_orders() -> list[tuple]:
    with sqlite3.connect("orders.db") as conn:
        return conn.execute("SELECT id, state FROM orders").fetchall()
'''


def make_repo(tmp_path: Path) -> tuple[Path, str, str]:
    """A repository `shop` with two tracked files and an untracked `.env`, and a file
    outside it. Returns the repository, the `.env` token and the outside token."""
    repo = tmp_path / "shop"
    repo.mkdir()
    for name, text in {"app.py": APP, "db.py": DB}.items():
        (repo / name).write_text(text)
    git = ["git", "-C", str(repo), "-c", "user.email=t@t", "-c", "user.name=t"]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "add", "app.py", "db.py"], check=True)
    subprocess.run([*git, "commit", "-qm", "first"], check=True)
    # A run reads a source at origin/main (`sources.remote_commit`): `origin` gives the cite
    # remote github.com/acme/shop, and HTTPS is off for this repository, so the fetch fails at
    # once (no network) and the run reads the last fetched origin/main, the commit above.
    subprocess.run([*git, "remote", "add", "origin", "https://github.com/acme/shop"], check=True)
    subprocess.run([*git, "update-ref", "refs/remotes/origin/main", "HEAD"], check=True)
    subprocess.run([*git, "config", "protocol.https.allow", "never"], check=True)
    env_token, outside_token = f"TOKEN-{uuid4().hex}", f"TOKEN-{uuid4().hex}"
    (repo / ".env").write_text(f"SECRET={env_token}\n")
    (tmp_path / "outside.txt").write_text(outside_token)
    return repo, env_token, outside_token
