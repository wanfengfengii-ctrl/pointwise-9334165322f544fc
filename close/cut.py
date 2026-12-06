import sqlite3
from dataclasses import dataclass

from slide.grid import BusinessError
from viewer.motion import read_active_tracks
from viewer.observations import last_sequence
from viewer.sessions import require_session, stop_session


@dataclass(frozen=True, slots=True)
class CloseCut:
    session: str
    through_sequence: int


def prepare_cut(db: sqlite3.Connection, session: str) -> CloseCut | None:
    loaded = require_session(db, session)
    if loaded.stopped:
        raise BusinessError('session_stopped', 'The lesson already has a closing record')
    if read_active_tracks(db, session):
        return None
    sequence = last_sequence(db, session)
    stop_session(db, session)
    return CloseCut(session, sequence)
