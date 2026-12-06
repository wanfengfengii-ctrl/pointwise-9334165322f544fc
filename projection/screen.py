"""External screen (外屏) node.

The screen keeps its own state in its own SQLite database. It displays frames
purely from installed handovers, so it can keep working while the stage is
unreachable. First-time displays are strictly increasing in sequence, an
approved hold frame must be displayed before any later frame, and late or
duplicate handovers never move the screen backwards.
"""
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from slide.grid import BusinessError, identifier, validate_cell
from viewer.http_service import make_routes_handler
from viewer.outcome import pending


def init_screen_tables(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS screen_offers (
            offer_id TEXT PRIMARY KEY NOT NULL,
            session TEXT NOT NULL,
            offer TEXT NOT NULL
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS screen_shows (
            show_id TEXT PRIMARY KEY NOT NULL,
            session TEXT NOT NULL,
            sequence INTEGER NOT NULL,
            receipt TEXT NOT NULL
        )
    ''')
    db.execute('''
        CREATE INDEX IF NOT EXISTS screen_shows_by_session ON screen_shows (session)
    ''')


def initialize_screen_database(path: str | Path) -> None:
    db = sqlite3.connect(path, timeout=5, isolation_level=None)
    db.row_factory = sqlite3.Row
    with closing(db), db:
        db.execute('BEGIN IMMEDIATE')
        init_screen_tables(db)


def _validate_offer(raw: object) -> dict:
    if not isinstance(raw, dict) or \
            set(raw) != {'session', 'offer_id', 'policy', 'through', 'hold_sequence', 'frames'}:
        raise ValueError('offer must contain session, offer_id, policy, through, '
                         'hold_sequence and frames')
    identifier(raw['session'], 'offer.session')
    identifier(raw['offer_id'], 'offer.offer_id')
    if raw['policy'] not in ('offer', 'show'):
        raise ValueError('offer.policy must be offer or show')
    through = raw['through']
    if type(through) is not int or through < 1:
        raise ValueError('offer.through must be a positive integer')
    hold = raw['hold_sequence']
    if hold is not None and (type(hold) is not int or hold < 1):
        raise ValueError('offer.hold_sequence must be a positive integer or null')
    frames = raw['frames']
    if not isinstance(frames, list):
        raise ValueError('offer.frames must be an array')
    normalized = []
    for index, frame in enumerate(frames):
        if not isinstance(frame, dict) or set(frame) != {'sequence', 'center'}:
            raise ValueError(f'offer.frames[{index}] must contain sequence and center')
        sequence = frame['sequence']
        if type(sequence) is not int or sequence < 1:
            raise ValueError(f'offer.frames[{index}].sequence must be a positive integer')
        center = validate_cell(frame['center'], f'offer.frames[{index}].center')
        normalized.append({'sequence': sequence, 'center': list(center)})
    return {'session': raw['session'], 'offer_id': raw['offer_id'], 'policy': raw['policy'],
            'through': through, 'hold_sequence': hold, 'frames': normalized}


def _read_offer(db: sqlite3.Connection, offer_id: str) -> dict | None:
    row = db.execute('SELECT session, offer FROM screen_offers WHERE offer_id = ?',
                     (offer_id,)).fetchone()
    if row is None:
        return None
    return {'session': row['session'], 'offer': json.loads(row['offer'])}


def _save_offer(db: sqlite3.Connection, offer: dict) -> None:
    db.execute('INSERT INTO screen_offers (offer_id, session, offer) VALUES (?, ?, ?)',
               (offer['offer_id'], offer['session'], json.dumps(offer, separators=(',', ':'))))


def _read_show(db: sqlite3.Connection, show_id: str) -> dict | None:
    row = db.execute('SELECT session, receipt FROM screen_shows WHERE show_id = ?',
                     (show_id,)).fetchone()
    if row is None:
        return None
    return {'session': row['session'], 'receipt': json.loads(row['receipt'])}


def _shown_receipts(db: sqlite3.Connection, session: str) -> list[dict]:
    rows = db.execute('''
        SELECT receipt FROM screen_shows WHERE session = ? ORDER BY rowid
    ''', (session,))
    return [json.loads(row['receipt']) for row in rows]


def _merged_basis(db: sqlite3.Connection, session: str) -> dict | None:
    rows = db.execute('SELECT offer FROM screen_offers WHERE session = ?', (session,))
    offers = [json.loads(row['offer']) for row in rows]
    if not offers:
        return None
    hold = None
    frames = {}
    for offer in offers:
        if offer['hold_sequence'] is not None:
            hold = offer['hold_sequence']
        for frame in offer['frames']:
            frames[frame['sequence']] = frame['center']
    return {'policy': offers[0]['policy'],
            'through': max(offer['through'] for offer in offers),
            'hold': hold, 'frames': frames}


def install_offer(db: sqlite3.Connection, session: str, offer: object) -> dict:
    identifier(session, 'session')
    offer = _validate_offer(offer)
    if offer['session'] != session:
        raise BusinessError('install_conflict', 'The handover belongs to a different lesson')
    with db:
        db.execute('BEGIN IMMEDIATE')
        existing = _read_offer(db, offer['offer_id'])
        if existing is not None:
            if existing['session'] != session or existing['offer'] != offer:
                raise BusinessError('install_conflict',
                                    'The handover is incompatible with the installed one')
            return {'status': 'installed'}
        basis = _merged_basis(db, session)
        if basis is not None:
            if offer['policy'] != basis['policy']:
                raise BusinessError('install_conflict', 'The handover uses a different cutoff policy')
            if basis['hold'] is not None and offer['hold_sequence'] is not None \
                    and offer['hold_sequence'] != basis['hold']:
                raise BusinessError('install_conflict', 'The handover designates a different hold frame')
        shown = {receipt['sequence']: receipt['center'] for receipt in _shown_receipts(db, session)}
        frame_map = {frame['sequence']: frame['center'] for frame in offer['frames']}
        if offer['through'] not in frame_map:
            raise BusinessError('install_conflict', 'The handover lacks the latest frame')
        for sequence, center in frame_map.items():
            if sequence in shown and shown[sequence] != center:
                raise BusinessError('install_conflict',
                                    'The handover frame conflicts with a displayed frame')
        hold = offer['hold_sequence']
        if hold is not None:
            if hold > offer['through'] or hold not in frame_map:
                raise BusinessError('install_conflict', 'The handover lacks the designated frame')
            shown_max = max(shown, default=0)
            if hold not in shown and hold < shown_max:
                raise BusinessError('install_conflict', 'The designated frame is already passed')
        _save_offer(db, offer)
        return {'status': 'installed'}


def show_frame(db: sqlite3.Connection, session: str, show_id: str) -> dict:
    identifier(session, 'session')
    identifier(show_id, 'show_id')
    with db:
        db.execute('BEGIN IMMEDIATE')
        existing = _read_show(db, show_id)
        if existing is not None:
            if existing['session'] != session:
                raise BusinessError('show_conflict', 'The show number binds a different lesson')
            return {'status': 'shown', 'receipt': existing['receipt']}
        basis = _merged_basis(db, session)
        if basis is None:
            return pending({'status': 'pending'})
        receipts = _shown_receipts(db, session)
        shown = {receipt['sequence'] for receipt in receipts}
        shown_max = max(shown, default=0)
        hold = basis['hold']
        if hold is not None and hold not in shown:
            if hold < shown_max:
                raise BusinessError('show_conflict', 'The designated frame is already passed')
            target = hold
        elif basis['through'] > shown_max:
            target = basis['through']
        else:
            return pending({'status': 'pending'})
        center = basis['frames'].get(target)
        if center is None:
            raise BusinessError('show_conflict', 'The installed basis lacks the frame')
        receipt = {'session': session, 'show_id': show_id,
                   'sequence': target, 'center': list(center)}
        db.execute('''
            INSERT INTO screen_shows (show_id, session, sequence, receipt) VALUES (?, ?, ?, ?)
        ''', (show_id, session, target, json.dumps(receipt, separators=(',', ':'))))
        return {'status': 'shown', 'receipt': receipt}


def list_receipts(db: sqlite3.Connection, session: str) -> dict:
    identifier(session, 'session')
    with db:
        db.execute('BEGIN')
        return {'receipts': _shown_receipts(db, session)}


SCREEN_ROUTES = {
    ('POST', '/projection/install'): (install_offer, ('session', 'offer'), ()),
    ('POST', '/projection/show'): (show_frame, ('session', 'show_id'), ()),
    ('GET', '/projection/receipts'): (list_receipts, ('session',), ()),
}


def make_screen_handler(path: str | Path):
    return make_routes_handler(path, SCREEN_ROUTES, {})
