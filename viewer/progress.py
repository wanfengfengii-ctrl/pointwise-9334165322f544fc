import sqlite3

from slide.grid import BusinessError, axis_index, identifier
from viewer.motion import finish_track, read_active_tracks
from viewer.observations import append_observation
from viewer.sessions import require_session, set_center, view_payload


def step(db: sqlite3.Connection, session: str, axis: str) -> dict:
    identifier(session, 'session')
    moving = axis_index(axis)
    with db:
        db.execute('BEGIN IMMEDIATE')
        loaded = require_session(db, session)
        if loaded.stopped:
            raise BusinessError('session_stopped', 'The lesson has already stopped')
        track = read_active_tracks(db, session).get(axis)
        if track is None:
            return {'status': 'idle', 'center': list(loaded.center)}
        coordinates = list(loaded.center)
        coordinates[moving] += 1 if track.target > coordinates[moving] else -1
        center = (coordinates[0], coordinates[1])
        set_center(db, session, center)
        observation = append_observation(db, session, center, track.request_id, axis)
        if center[moving] == track.target:
            finish_track(db, session, axis)
        return {'status': 'stepped', 'observation': observation.payload()}


def view(db: sqlite3.Connection, session: str) -> dict:
    identifier(session, 'session')
    with db:
        db.execute('BEGIN')
        loaded = require_session(db, session)
        active = [track.payload() for track in read_active_tracks(db, session).values()]
        return view_payload(loaded, active)
