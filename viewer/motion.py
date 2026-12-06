import sqlite3
from dataclasses import dataclass
from typing import Literal

from slide.grid import BusinessError, Cell, axis_cells, axis_index, integer
from slide.mask import ObservationMask
from viewer.load import read_loaded_slide
from viewer.sessions import require_session
from viewer.start_log import ActualStart, lookup_actual_start, save_actual_start


@dataclass(frozen=True, slots=True)
class ActiveTrack:
    axis: str
    request_id: str
    target: int

    def payload(self) -> dict:
        return {'axis': self.axis, 'request_id': self.request_id, 'target': self.target}


@dataclass(frozen=True, slots=True)
class StartDecision:
    status: Literal['started', 'waiting', 'stopped']
    actual: ActualStart | None = None


def init_active_tracks(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS active_tracks (
            session TEXT NOT NULL,
            axis TEXT NOT NULL CHECK (axis IN ('x', 'y')),
            request_id TEXT NOT NULL,
            target INTEGER NOT NULL,
            PRIMARY KEY (session, axis),
            FOREIGN KEY (session, request_id) REFERENCES actual_starts(session, request_id)
        )
    ''')


def read_active_tracks(db: sqlite3.Connection, session: str) -> dict[str, ActiveTrack]:
    rows = db.execute('''
        SELECT axis, request_id, target FROM active_tracks WHERE session = ? ORDER BY axis
    ''', (session,))
    return {row['axis']: ActiveTrack(row['axis'], row['request_id'], row['target']) for row in rows}


def finish_track(db: sqlite3.Connection, session: str, axis: str) -> None:
    db.execute('DELETE FROM active_tracks WHERE session = ? AND axis = ?', (session, axis))


def _sweep_is_observable(mask: ObservationMask, center: Cell,
                         tracks: dict[str, ActiveTrack], axis: str, target: int) -> bool:
    destinations = list(center)
    for track in tracks.values():
        destinations[axis_index(track.axis)] = track.target
    destinations[axis_index(axis)] = target
    # Either axis can pause at any remaining coordinate while the other advances.
    return all(
        mask.contains((x, y))
        for x in axis_cells(center[0], destinations[0])
        for y in axis_cells(center[1], destinations[1])
    )


def try_start(db: sqlite3.Connection, session: str, request_id: str,
              axis: str, target: int) -> StartDecision:
    moving = axis_index(axis)
    integer(target, 'target')
    with db:
        db.execute('BEGIN IMMEDIATE')
        existing = lookup_actual_start(db, session, request_id)
        if existing is not None:
            if (existing.axis, existing.target) != (axis, target):
                raise BusinessError('move_conflict', 'The request already started with different parameters')
            return StartDecision('started', existing)
        loaded = require_session(db, session)
        if loaded.stopped:
            return StartDecision('stopped')
        slide = read_loaded_slide(db, loaded)
        if not slide.bounds.contains_target(axis, target):
            raise ValueError('target falls outside the bounds for its axis')
        tracks = read_active_tracks(db, session)
        if axis in tracks or not _sweep_is_observable(slide.mask, loaded.center, tracks, axis, target):
            return StartDecision('waiting')
        actual = save_actual_start(db, session, request_id, axis, target, loaded.center)
        if target != loaded.center[moving]:
            db.execute('''
                INSERT INTO active_tracks (session, axis, request_id, target) VALUES (?, ?, ?, ?)
            ''', (session, axis, request_id, target))
        return StartDecision('started', actual)
