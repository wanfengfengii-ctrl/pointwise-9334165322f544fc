import argparse
import json
import sqlite3
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from close.lookup import read_record
from close.record import close_run, init_observation_records
from desk.admission import move
from desk.receipts import init_movement_receipts
from desk.reconcile import StartLink, move_status
from desk.requests import init_movement_requests
from lesson.freeze import freeze_lesson
from lesson.releases import init_lesson_releases
from projection.stage import (
    ProjectionContext,
    enable_projection,
    init_projection_tables,
    issue_offer,
    projection_status,
    reconcile_receipt,
    request_hold,
)
from slide.catalog import register_slide
from slide.grid import BusinessError
from slide.versions import init_slide_versions
from viewer.load import load_lesson
from viewer.motion import StartDecision, init_active_tracks, try_start
from viewer.observations import init_observations
from viewer.outcome import Outcome
from viewer.progress import step, view
from viewer.sessions import init_viewer_sessions
from viewer.start_log import ActualStart, init_actual_starts, lookup_actual_start


def _connect(path: str | Path) -> sqlite3.Connection:
    db = sqlite3.connect(path, timeout=5, isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys = ON')
    return db


def initialize_database(path: str | Path) -> None:
    with closing(_connect(path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        init_slide_versions(db)
        init_lesson_releases(db)
        init_viewer_sessions(db)
        init_movement_requests(db)
        init_actual_starts(db)
        init_active_tracks(db)
        init_movement_receipts(db)
        init_observations(db)
        init_observation_records(db)
        init_projection_tables(db)


class DatabaseStartLink:
    def __init__(self, path: str | Path):
        self.path = path

    def start(self, session: str, request_id: str, axis: str, target: int) -> StartDecision:
        with closing(_connect(self.path)) as db:
            return try_start(db, session, request_id, axis, target)

    def lookup(self, session: str, request_id: str) -> ActualStart | None:
        with closing(_connect(self.path)) as db:
            return lookup_actual_start(db, session, request_id)


def _load_response(db: sqlite3.Connection, manifest: object) -> dict:
    loaded = load_lesson(db, manifest)
    return {'status': 'loaded', **view(db, loaded.session)}


# Each route maps to (operation, expected fields, injector tags). Injector tags
# name the extra leading arguments the handler resolves for the operation.
ROUTES = {
    ('POST', '/slides'): (register_slide, ('slide_id', 'version', 'bounds', 'observable'), ()),
    ('POST', '/lessons'): (freeze_lesson, ('session', 'slide_id', 'version', 'origin', 'route'), ()),
    ('POST', '/load'): (_load_response, ('manifest',), ()),
    ('POST', '/moves'): (move, ('session', 'request_id', 'axis', 'target'), ('start',)),
    ('GET', '/moves'): (move_status, ('session', 'request_id'), ('start',)),
    ('POST', '/step'): (step, ('session', 'axis'), ()),
    ('GET', '/view'): (view, ('session',), ()),
    ('POST', '/close'): (close_run, ('session', 'receipt_id'), ('projection',)),
    ('GET', '/records'): (read_record, ('receipt_id',), ()),
}

PROJECTION_ROUTES = {
    ('POST', '/projection'): (enable_projection, ('session',), ('projection',)),
    ('POST', '/projection/hold'): (request_hold, ('session', 'request_id', 'sequence'), ('projection',)),
    ('POST', '/projection/offer'): (issue_offer, ('session', 'offer_id'), ('projection',)),
    ('POST', '/projection/reconcile'): (reconcile_receipt, ('session', 'receipt'), ('projection',)),
    ('GET', '/projection'): (projection_status, ('session',), ('projection',)),
}

_ERROR_STATUS = {
    'not_found': 404,
    'route_rejected': 422,
    'version_conflict': 409,
    'lesson_conflict': 409,
    'manifest_conflict': 409,
    'viewer_busy': 409,
    'session_stopped': 409,
    'move_conflict': 409,
    'start_mismatch': 409,
    'record_conflict': 409,
    'projection_conflict': 409,
    'hold_conflict': 409,
    'offer_conflict': 409,
    'install_conflict': 409,
    'show_conflict': 409,
    'reconcile_conflict': 409,
}


def make_routes_handler(path: str | Path, routes: dict, injectors: dict) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self._handle('GET')

        def do_POST(self) -> None:
            self._handle('POST')

        def log_message(self, format: str, *args: object) -> None:
            # The service prints its bound address at startup.
            return

        def _handle(self, method: str) -> None:
            try:
                url = urlsplit(self.path)
                route = routes.get((method, url.path))
                if route is None:
                    raise BusinessError('not_found', 'No such HTTP endpoint')
                operation, fields, tags = route
                payload = self._arguments(method, url.query)
                if set(payload) != set(fields):
                    raise ValueError('Expected exactly these fields: ' + ', '.join(fields))
                arguments = tuple(injectors[tag] for tag in tags)
                with closing(_connect(path)) as db:
                    result = operation(db, *arguments, **payload)
            except ValueError as error:
                self._json(400, {'error': 'invalid_request', 'message': str(error)})
            except BusinessError as error:
                self._json(_ERROR_STATUS[error.code], {
                    'error': error.code, 'message': str(error), **error.details,
                })
            except sqlite3.Error:
                self._json(503, {'error': 'database_unavailable', 'message': 'Database operation failed'})
            else:
                if isinstance(result, Outcome):
                    self._json(result.status, result.payload)
                else:
                    self._json(200, result)

        def _arguments(self, method: str, query: str) -> dict:
            if method == 'GET':
                values = parse_qs(query, keep_blank_values=True, strict_parsing=True)
                if any(len(items) != 1 for items in values.values()):
                    raise ValueError('Query parameters must be unique')
                return {key: items[0] for key, items in values.items()}
            if query:
                raise ValueError('POST endpoints take a JSON object body')
            length = int(self.headers.get('Content-Length', '0'))
            if length <= 0:
                raise ValueError('A JSON object body is required')
            data = json.loads(self.rfile.read(length))
            if not isinstance(data, dict):
                raise ValueError('Body must be a JSON object')
            return data

        def _json(self, status: int, payload: dict) -> None:
            content = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
            self.send_response(status)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(content)))
            self.end_headers()
            self.wfile.write(content)

    return Handler


def make_handler(path: str | Path, start_link: StartLink | None = None,
                 projection: ProjectionContext | None = None) -> type[BaseHTTPRequestHandler]:
    link = DatabaseStartLink(path) if start_link is None else start_link
    routes = dict(ROUTES)
    if projection is not None:
        routes.update(PROJECTION_ROUTES)
    return make_routes_handler(path, routes, {'start': link, 'projection': projection})


def main() -> None:
    parser = argparse.ArgumentParser(description='Serve a community science museum microscope')
    parser.add_argument('--db', type=Path, default=Path('microscope.sqlite3'))
    parser.add_argument('--port', type=int, default=8765)
    args = parser.parse_args()
    initialize_database(args.db)
    with ThreadingHTTPServer(('127.0.0.1', args.port), make_handler(args.db)) as server:
        print(f'http://127.0.0.1:{server.server_port}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
