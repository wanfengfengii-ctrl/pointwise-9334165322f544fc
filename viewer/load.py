import sqlite3

from lesson.loadsheet import parse_loadsheet
from lesson.releases import read_release
from slide.catalog import get_slide_version
from slide.grid import BusinessError
from slide.versions import SlideVersion
from viewer.sessions import LoadedSession, current_active_session, open_session, read_session


def load_lesson(db: sqlite3.Connection, manifest: object) -> LoadedSession:
    requested = parse_loadsheet(manifest)
    with db:
        db.execute('BEGIN IMMEDIATE')
        frozen = read_release(db, requested.session)
        if frozen is None:
            raise BusinessError('not_found', 'The lesson has no frozen manifest')
        if frozen != requested:
            raise BusinessError('manifest_conflict', 'The manifest differs from the frozen lesson')
        loaded = read_session(db, frozen.session)
        if loaded is not None:
            if loaded.stopped:
                raise BusinessError('session_stopped', 'The lesson has already stopped')
            return loaded
        if current_active_session(db) is not None:
            raise BusinessError('viewer_busy', 'Another lesson is loaded on the microscope')
        get_slide_version(db, frozen.slide_id, frozen.version)
        return open_session(db, frozen)


def read_loaded_slide(db: sqlite3.Connection, loaded: LoadedSession) -> SlideVersion:
    return get_slide_version(db, loaded.slide_id, loaded.version)
