import sqlite3

from slide.grid import BusinessError, GridBounds, identifier
from slide.mask import build_mask
from slide.versions import SlideVersion, insert_version, read_version, same_version_content


def register_slide(db: sqlite3.Connection, slide_id: str, version: str,
                   bounds: object, observable: object) -> dict:
    identifier(slide_id, 'slide_id')
    identifier(version, 'version')
    if not isinstance(bounds, dict) or set(bounds) != {'min_x', 'max_x', 'min_y', 'max_y'}:
        raise ValueError('bounds must specify min_x, max_x, min_y and max_y')
    grid = GridBounds(**bounds)
    proposed = SlideVersion(slide_id, version, grid, build_mask(grid, observable))
    with db:
        db.execute('BEGIN IMMEDIATE')
        existing = read_version(db, slide_id, version)
        if existing is None:
            insert_version(db, proposed)
            status = 'registered'
        elif same_version_content(existing, proposed):
            status = 'reused'
        else:
            raise BusinessError('version_conflict', 'This cutting is already registered with different content')
    return {'status': status, 'slide_id': slide_id, 'version': version}


def get_slide_version(db: sqlite3.Connection, slide_id: str, version: str) -> SlideVersion:
    slide = read_version(db, slide_id, version)
    if slide is None:
        raise BusinessError('not_found', 'Slide version does not exist')
    return slide
