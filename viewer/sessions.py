import sqlite3
from dataclasses import dataclass

from lesson.loadsheet import LoadSheet
from slide.grid import BusinessError, Cell


@dataclass(frozen=True, slots=True)
class LoadedSession:
    session: str
    slide_id: str
    version: str
    center: Cell
    stopped: bool


def init_viewer_sessions(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS viewer_sessions (
            session TEXT PRIMARY KEY NOT NULL REFERENCES lesson_releases(session),
            slide_id TEXT NOT NULL,
            version TEXT NOT NULL,
            x INTEGER NOT NULL,
            y INTEGER NOT NULL,
            stopped INTEGER NOT NULL DEFAULT 0 CHECK (stopped IN (0, 1)),
            FOREIGN KEY (slide_id, version) REFERENCES slide_versions(slide_id, version)
        )
    ''')
    db.execute('''
        CREATE UNIQUE INDEX IF NOT EXISTS one_running_microscope
        ON viewer_sessions (stopped) WHERE stopped = 0
    ''')


def read_session(db: sqlite3.Connection, session: str) -> LoadedSession | None:
    row = db.execute('''
        SELECT slide_id, version, x, y, stopped FROM viewer_sessions WHERE session = ?
    ''', (session,)).fetchone()
    if row is None:
        return None
    return LoadedSession(session, row['slide_id'], row['version'],
                         (row['x'], row['y']), bool(row['stopped']))


def require_session(db: sqlite3.Connection, session: str) -> LoadedSession:
    loaded = read_session(db, session)
    if loaded is None:
        raise BusinessError('not_found', 'Lesson is not loaded')
    return loaded


def current_active_session(db: sqlite3.Connection) -> str | None:
    row = db.execute('SELECT session FROM viewer_sessions WHERE stopped = 0').fetchone()
    return row['session'] if row is not None else None


def open_session(db: sqlite3.Connection, sheet: LoadSheet) -> LoadedSession:
    db.execute('''
        INSERT INTO viewer_sessions (session, slide_id, version, x, y) VALUES (?, ?, ?, ?, ?)
    ''', (sheet.session, sheet.slide_id, sheet.version, *sheet.origin))
    return LoadedSession(sheet.session, sheet.slide_id, sheet.version, sheet.origin, False)


def set_center(db: sqlite3.Connection, session: str, center: Cell) -> None:
    db.execute('UPDATE viewer_sessions SET x = ?, y = ? WHERE session = ?', (*center, session))


def stop_session(db: sqlite3.Connection, session: str) -> None:
    db.execute('UPDATE viewer_sessions SET stopped = 1 WHERE session = ?', (session,))


def view_payload(loaded: LoadedSession, active: list[dict]) -> dict:
    return {
        'session': loaded.session,
        'slide_id': loaded.slide_id,
        'version': loaded.version,
        'center': list(loaded.center),
        'stopped': loaded.stopped,
        'active': active,
    }
