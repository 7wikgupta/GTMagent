"""Starts an embedded Postgres for the dashboard's database tests, with every migration applied.

    uv run --project ../pipeline python tests/db/pg.py start   → prints {"dir", "socket", "db"}
    uv run --project ../pipeline python tests/db/pg.py stop DIR
"""
import json
import sys
import tempfile

import pgserver

from pipeline.db.store import connect, migrate

if sys.argv[1] == "start":
    d = tempfile.mkdtemp()
    srv = pgserver.get_server(d, cleanup_mode=None)
    uri = srv.get_uri()
    admin = connect(uri)
    admin.execute("create database dash")
    migrate(connect(uri.replace("/postgres?", "/dash?")))
    print(json.dumps({"dir": d, "socket": uri.split("host=")[1].split("&")[0], "db": "dash"}))
else:
    pgserver.get_server(sys.argv[2], cleanup_mode="stop").cleanup()
