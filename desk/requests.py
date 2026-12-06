import sqlite3
from dataclasses import dataclass

from slide.grid import BusinessError


@dataclass(frozen=True, slots=True)
class MoveRequest:
    session: str
    request_id: str
    axis: str
    target: int
    state: str
    attempt: int


def init_movement_requests(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS movement_requests (
            session TEXT NOT NULL REFERENCES viewer_sessions(session),
            request_id TEXT NOT NULL,
            axis TEXT NOT NULL CHECK (axis IN ('x', 'y')),
            target INTEGER NOT NULL,
            state TEXT NOT NULL CHECK (state IN ('pending', 'waiting', 'started')),
            attempt INTEGER NOT NULL,
            PRIMARY KEY (session, request_id)
        )
    ''')


def read_request(db: sqlite3.Connection, session: str, request_id: str) -> MoveRequest | None:
    row = db.execute('''
        SELECT axis, target, state, attempt FROM movement_requests
        WHERE session = ? AND request_id = ?
    ''', (session, request_id)).fetchone()
    if row is None:
        return None
    return MoveRequest(session, request_id, row['axis'], row['target'], row['state'], row['attempt'])


def bind_request(db: sqlite3.Connection, session: str, request_id: str,
                 axis: str, target: int) -> MoveRequest:
    existing = read_request(db, session, request_id)
    if existing is not None:
        if (existing.axis, existing.target) != (axis, target):
            raise BusinessError('move_conflict', 'This request number binds different parameters')
        return existing
    db.execute('''
        INSERT INTO movement_requests (session, request_id, axis, target, state, attempt)
        VALUES (?, ?, ?, ?, 'pending', 0)
    ''', (session, request_id, axis, target))
    return MoveRequest(session, request_id, axis, target, 'pending', 0)


def set_request_state(db: sqlite3.Connection, request: MoveRequest, state: str,
                      *, attempt: int | None = None) -> None:
    db.execute('''
        UPDATE movement_requests SET state = ?, attempt = ?
        WHERE session = ? AND request_id = ?
    ''', (state, request.attempt if attempt is None else attempt, request.session, request.request_id))
