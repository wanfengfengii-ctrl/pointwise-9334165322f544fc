import sqlite3
from dataclasses import dataclass

from slide.grid import Cell


@dataclass(frozen=True, slots=True)
class ActualStart:
    session: str
    request_id: str
    axis: str
    target: int
    center: Cell
    start_sequence: int


def init_actual_starts(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS actual_starts (
            session TEXT NOT NULL REFERENCES viewer_sessions(session),
            request_id TEXT NOT NULL,
            axis TEXT NOT NULL CHECK (axis IN ('x', 'y')),
            target INTEGER NOT NULL,
            x INTEGER NOT NULL,
            y INTEGER NOT NULL,
            start_sequence INTEGER NOT NULL,
            PRIMARY KEY (session, request_id),
            UNIQUE (session, start_sequence)
        )
    ''')


def save_actual_start(db: sqlite3.Connection, session: str, request_id: str,
                      axis: str, target: int, center: Cell) -> ActualStart:
    sequence = db.execute('''
        SELECT COALESCE(MAX(start_sequence), 0) + 1 FROM actual_starts WHERE session = ?
    ''', (session,)).fetchone()[0]
    db.execute('''
        INSERT INTO actual_starts (session, request_id, axis, target, x, y, start_sequence)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    ''', (session, request_id, axis, target, *center, sequence))
    return ActualStart(session, request_id, axis, target, center, sequence)


def lookup_actual_start(db: sqlite3.Connection, session: str, request_id: str) -> ActualStart | None:
    row = db.execute('''
        SELECT axis, target, x, y, start_sequence FROM actual_starts
        WHERE session = ? AND request_id = ?
    ''', (session, request_id)).fetchone()
    if row is None:
        return None
    return ActualStart(session, request_id, row['axis'], row['target'],
                       (row['x'], row['y']), row['start_sequence'])
