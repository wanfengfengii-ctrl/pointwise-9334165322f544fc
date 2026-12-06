import json
import sqlite3

from lesson.loadsheet import LoadSheet, loadsheet_payload, parse_loadsheet


def init_lesson_releases(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS lesson_releases (
            session TEXT PRIMARY KEY NOT NULL,
            slide_id TEXT NOT NULL,
            version TEXT NOT NULL,
            manifest TEXT NOT NULL,
            FOREIGN KEY (slide_id, version) REFERENCES slide_versions(slide_id, version)
        )
    ''')


def read_release(db: sqlite3.Connection, session: str) -> LoadSheet | None:
    row = db.execute('SELECT manifest FROM lesson_releases WHERE session = ?', (session,)).fetchone()
    if row is None:
        return None
    return parse_loadsheet(json.loads(row['manifest']))


def insert_release(db: sqlite3.Connection, sheet: LoadSheet) -> None:
    db.execute('''
        INSERT INTO lesson_releases (session, slide_id, version, manifest) VALUES (?, ?, ?, ?)
    ''', (sheet.session, sheet.slide_id, sheet.version,
          json.dumps(loadsheet_payload(sheet), separators=(',', ':'))))
