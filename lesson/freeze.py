import sqlite3

from lesson.loadsheet import loadsheet_payload, parse_loadsheet
from lesson.proof import prove_route
from lesson.releases import insert_release, read_release
from slide.catalog import get_slide_version
from slide.grid import BusinessError


def freeze_lesson(db: sqlite3.Connection, session: str, slide_id: str,
                  version: str, origin: object, route: object) -> dict:
    proposed = parse_loadsheet({
        'session': session, 'slide_id': slide_id, 'version': version,
        'origin': origin, 'route': route,
    })
    with db:
        db.execute('BEGIN IMMEDIATE')
        existing = read_release(db, session)
        if existing is not None:
            if existing != proposed:
                raise BusinessError('lesson_conflict', 'The frozen lesson has different content')
            return {'status': 'frozen', 'manifest': loadsheet_payload(existing)}
        slide = get_slide_version(db, slide_id, version)
        issue = prove_route(proposed.origin, proposed.route, slide.bounds, slide.mask)
        if issue is not None:
            raise BusinessError('route_rejected', 'Lesson route failed proofing', issue=issue.payload())
        insert_release(db, proposed)
        return {'status': 'frozen', 'manifest': loadsheet_payload(proposed)}
