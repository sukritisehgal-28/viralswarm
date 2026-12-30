"""Starts a throwaway Postgres, makes one database per name given, prints ready, and stops when its input closes."""

import shutil
import sys
import tempfile

import pgserver

folder = tempfile.mkdtemp(prefix="vs", dir="/tmp")     # short, because socket paths have a length limit
server = pgserver.get_server(folder, cleanup_mode="stop")
try:
    for name in sys.argv[1:]:
        server.psql(f"CREATE DATABASE {name};")
    print(f"host={folder}", flush=True)
    sys.stdin.read()
finally:
    server.cleanup()
    shutil.rmtree(folder, ignore_errors=True)
