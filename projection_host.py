import argparse
import json
import sqlite3
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from viewer.http_service import initialize_database, make_handler


def send_json(handler, status, payload):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    handler.send_response(status)
    handler.send_header("Content-Type", "application/json; charset=utf-8")
    handler.send_header("Content-Length", str(len(body)))
    handler.end_headers()
    handler.wfile.write(body)


class ScreenHTTP(BaseHTTPRequestHandler):
    def missing(self):
        send_json(self, 404, {"error": "not_found", "message": "No such screen endpoint"})

    def do_GET(self):
        self.missing()

    def do_POST(self):
        self.missing()

    def log_message(self, format, *args):
        return


def make_node_handler(role, path, peer):
    base = make_handler(path) if role == "stage" else ScreenHTTP

    class Handler(base):
        database_path = path
        peer_origin = peer

        def do_GET(self):
            if self.path != "/health":
                return super().do_GET()
            try:
                with closing(sqlite3.connect(self.database_path)) as db:
                    db.execute("SELECT name FROM sqlite_master LIMIT 1").fetchone()
            except sqlite3.Error:
                send_json(self, 503, {"status": "unavailable", "role": role})
            else:
                send_json(self, 200, {"status": "ready", "role": role})

    return Handler


def main():
    parser = argparse.ArgumentParser(description="Run a microscope or external screen node")
    parser.add_argument("role", choices=("stage", "screen"))
    parser.add_argument("--db", type=Path)
    parser.add_argument("--host", choices=("127.0.0.1",), default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--peer")
    args = parser.parse_args()
    default_db = "microscope.sqlite3" if args.role == "stage" else "screen.sqlite3"
    path = args.db if args.db is not None else Path(default_db)
    if args.role == "stage":
        initialize_database(path)
    else:
        with closing(sqlite3.connect(path)) as db:
            db.execute("SELECT name FROM sqlite_master LIMIT 1").fetchone()
    handler = make_node_handler(args.role, path, args.peer)
    with ThreadingHTTPServer((args.host, args.port), handler) as server:
        print(f"http://{args.host}:{server.server_port}", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
