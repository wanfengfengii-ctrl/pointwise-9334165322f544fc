import json
import sqlite3
from dataclasses import dataclass

from slide.grid import GridBounds
from slide.mask import ObservationMask, build_mask


@dataclass(frozen=True, slots=True)
class SlideVersion:
    slide_id: str
    version: str
    bounds: GridBounds
    mask: ObservationMask


def init_slide_versions(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS slide_versions (
            slide_id TEXT NOT NULL,
            version TEXT NOT NULL,
            min_x INTEGER NOT NULL,
            max_x INTEGER NOT NULL,
            min_y INTEGER NOT NULL,
            max_y INTEGER NOT NULL,
            observable TEXT NOT NULL,
            PRIMARY KEY (slide_id, version)
        )
    ''')


def read_version(db: sqlite3.Connection, slide_id: str, version: str) -> SlideVersion | None:
    row = db.execute('''
        SELECT min_x, max_x, min_y, max_y, observable FROM slide_versions
        WHERE slide_id = ? AND version = ?
    ''', (slide_id, version)).fetchone()
    if row is None:
        return None
    bounds = GridBounds(row['min_x'], row['max_x'], row['min_y'], row['max_y'])
    return SlideVersion(slide_id, version, bounds, build_mask(bounds, json.loads(row['observable'])))


def insert_version(db: sqlite3.Connection, slide: SlideVersion) -> None:
    bounds = slide.bounds
    db.execute('''
        INSERT INTO slide_versions
        (slide_id, version, min_x, max_x, min_y, max_y, observable)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    ''', (slide.slide_id, slide.version, bounds.min_x, bounds.max_x, bounds.min_y,
          bounds.max_y, json.dumps(sorted(slide.mask.cells), separators=(',', ':'))))


def same_version_content(existing: SlideVersion, proposed: SlideVersion) -> bool:
    return existing.bounds == proposed.bounds and existing.mask == proposed.mask
