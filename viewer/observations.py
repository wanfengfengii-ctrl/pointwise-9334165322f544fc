import sqlite3
from dataclasses import dataclass

from slide.grid import Cell


@dataclass(frozen=True, slots=True)
class Observation:
    sequence: int
    center: Cell
    request_id: str
    axis: str

    def payload(self) -> dict:
        return {'sequence': self.sequence, 'center': list(self.center),
                'request_id': self.request_id, 'axis': self.axis}


def init_observations(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS observations (
            session TEXT NOT NULL,
            sequence INTEGER NOT NULL,
            x INTEGER NOT NULL,
            y INTEGER NOT NULL,
            request_id TEXT NOT NULL,
            axis TEXT NOT NULL CHECK (axis IN ('x', 'y')),
            PRIMARY KEY (session, sequence),
            FOREIGN KEY (session, request_id) REFERENCES actual_starts(session, request_id)
        )
    ''')


def last_sequence(db: sqlite3.Connection, session: str) -> int:
    return db.execute('''
        SELECT COALESCE(MAX(sequence), 0) FROM observations WHERE session = ?
    ''', (session,)).fetchone()[0]


def append_observation(db: sqlite3.Connection, session: str, center: Cell,
                       request_id: str, axis: str) -> Observation:
    sequence = last_sequence(db, session) + 1
    db.execute('''
        INSERT INTO observations (session, sequence, x, y, request_id, axis)
        VALUES (?, ?, ?, ?, ?, ?)
    ''', (session, sequence, *center, request_id, axis))
    return Observation(sequence, center, request_id, axis)


def read_observation(db: sqlite3.Connection, session: str, sequence: int) -> Observation | None:
    row = db.execute('''
        SELECT sequence, x, y, request_id, axis FROM observations
        WHERE session = ? AND sequence = ?
    ''', (session, sequence)).fetchone()
    if row is None:
        return None
    return Observation(row['sequence'], (row['x'], row['y']), row['request_id'], row['axis'])


def read_observations_through(db: sqlite3.Connection, session: str,
                              sequence: int) -> tuple[Observation, ...]:
    rows = db.execute('''
        SELECT sequence, x, y, request_id, axis FROM observations
        WHERE session = ? AND sequence <= ? ORDER BY sequence
    ''', (session, sequence))
    return tuple(Observation(row['sequence'], (row['x'], row['y']), row['request_id'], row['axis'])
                 for row in rows)
