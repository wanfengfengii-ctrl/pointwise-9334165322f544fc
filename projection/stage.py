"""Stage-side projection state and operations.

The stage (镜台) keeps its own projection state in its SQLite database and only
learns about the external screen over HTTP: display receipts arrive through
``POST /projection/reconcile`` and the screen's actual display order is read
back through the peer's ``GET /projection/receipts``.
"""
import http.client
import json
import sqlite3
from dataclasses import dataclass
from typing import Protocol
from urllib.parse import urlencode, urlsplit

from slide.grid import BusinessError, identifier
from viewer.observations import last_sequence, read_observation, read_observations_through
from viewer.outcome import pending
from viewer.sessions import require_session

POLICIES = ('offer', 'show')


def init_projection_tables(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS projection_sessions (
            session TEXT PRIMARY KEY NOT NULL REFERENCES viewer_sessions(session),
            policy TEXT NOT NULL CHECK (policy IN ('offer', 'show'))
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS projection_holds (
            session TEXT PRIMARY KEY NOT NULL REFERENCES viewer_sessions(session),
            request_id TEXT NOT NULL UNIQUE,
            sequence INTEGER NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('pending', 'accepted'))
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS projection_offers (
            offer_id TEXT PRIMARY KEY NOT NULL,
            session TEXT NOT NULL REFERENCES viewer_sessions(session),
            offer TEXT NOT NULL
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS projection_receipts (
            session TEXT NOT NULL,
            show_id TEXT NOT NULL,
            sequence INTEGER NOT NULL,
            receipt TEXT NOT NULL,
            PRIMARY KEY (session, show_id),
            UNIQUE (session, sequence)
        )
    ''')


class ScreenLink(Protocol):
    def receipts(self, session: str) -> list[dict] | None:
        """The screen's receipts in actual display order, or None when unreachable."""
        ...


class HttpScreenLink:
    def __init__(self, origin: str | None):
        self.origin = origin

    def receipts(self, session: str) -> list[dict] | None:
        if not self.origin:
            return None
        address = urlsplit(self.origin)
        path = '/projection/receipts?' + urlencode({'session': session})
        connection = http.client.HTTPConnection(address.hostname, address.port, timeout=5)
        try:
            connection.request('GET', path)
            with connection.getresponse() as response:
                if response.status != 200:
                    return None
                data = json.loads(response.read())
        except (OSError, http.client.HTTPException, ValueError):
            return None
        finally:
            connection.close()
        receipts = data.get('receipts') if isinstance(data, dict) else None
        if not isinstance(receipts, list):
            return None
        for receipt in receipts:
            if not isinstance(receipt, dict) or type(receipt.get('sequence')) is not int:
                return None
        return receipts


@dataclass(frozen=True, slots=True)
class ProjectionContext:
    policy: str
    screen: ScreenLink | None

    def screen_receipts(self, session: str) -> list[dict] | None:
        if self.screen is None:
            return None
        return self.screen.receipts(session)


def _positive_integer(value: object, field: str) -> int:
    if type(value) is not int or value < 1:
        raise ValueError(f'{field} must be a positive integer')
    return value


def read_projection_session(db: sqlite3.Connection, session: str) -> str | None:
    row = db.execute('SELECT policy FROM projection_sessions WHERE session = ?', (session,)).fetchone()
    return row['policy'] if row is not None else None


def require_projection_session(db: sqlite3.Connection, session: str) -> str:
    policy = read_projection_session(db, session)
    if policy is None:
        raise BusinessError('not_found', 'The lesson has no external screen enabled')
    return policy


def save_projection_session(db: sqlite3.Connection, session: str, policy: str) -> None:
    db.execute('INSERT INTO projection_sessions (session, policy) VALUES (?, ?)', (session, policy))


def read_hold(db: sqlite3.Connection, session: str) -> dict | None:
    row = db.execute('''
        SELECT request_id, sequence, status FROM projection_holds WHERE session = ?
    ''', (session,)).fetchone()
    if row is None:
        return None
    return {'request_id': row['request_id'], 'sequence': row['sequence'], 'status': row['status']}


def read_hold_by_request(db: sqlite3.Connection, request_id: str) -> dict | None:
    row = db.execute('''
        SELECT session, sequence, status FROM projection_holds WHERE request_id = ?
    ''', (request_id,)).fetchone()
    if row is None:
        return None
    return {'session': row['session'], 'request_id': request_id,
            'sequence': row['sequence'], 'status': row['status']}


def upsert_hold(db: sqlite3.Connection, session: str, request_id: str,
                sequence: int, status: str) -> None:
    db.execute('''
        INSERT INTO projection_holds (session, request_id, sequence, status)
        VALUES (?, ?, ?, ?)
        ON CONFLICT (session) DO UPDATE SET status = excluded.status
    ''', (session, request_id, sequence, status))


def delete_hold(db: sqlite3.Connection, session: str) -> None:
    db.execute('DELETE FROM projection_holds WHERE session = ?', (session,))


def read_offer(db: sqlite3.Connection, offer_id: str) -> dict | None:
    row = db.execute('SELECT session, offer FROM projection_offers WHERE offer_id = ?',
                     (offer_id,)).fetchone()
    if row is None:
        return None
    return {'session': row['session'], 'offer': json.loads(row['offer'])}


def list_offer_throughs(db: sqlite3.Connection, session: str) -> list[int]:
    rows = db.execute('SELECT offer FROM projection_offers WHERE session = ?', (session,))
    return sorted(json.loads(row['offer'])['through'] for row in rows)


def save_offer(db: sqlite3.Connection, session: str, offer_id: str, offer: dict) -> None:
    db.execute('INSERT INTO projection_offers (offer_id, session, offer) VALUES (?, ?, ?)',
               (offer_id, session, json.dumps(offer, separators=(',', ':'))))


def read_verified(db: sqlite3.Connection, session: str) -> list[int]:
    rows = db.execute('''
        SELECT sequence FROM projection_receipts WHERE session = ? ORDER BY sequence
    ''', (session,))
    return [row['sequence'] for row in rows]


def read_receipt_by_show_id(db: sqlite3.Connection, session: str, show_id: str) -> dict | None:
    row = db.execute('''
        SELECT receipt FROM projection_receipts WHERE session = ? AND show_id = ?
    ''', (session, show_id)).fetchone()
    return json.loads(row['receipt']) if row is not None else None


def save_receipt(db: sqlite3.Connection, session: str, receipt: dict) -> None:
    db.execute('''
        INSERT INTO projection_receipts (session, show_id, sequence, receipt)
        VALUES (?, ?, ?, ?)
    ''', (session, receipt['show_id'], receipt['sequence'],
          json.dumps(receipt, separators=(',', ':'))))


def enable_projection(db: sqlite3.Connection, ctx: ProjectionContext, session: str) -> dict:
    identifier(session, 'session')
    with db:
        db.execute('BEGIN IMMEDIATE')
        existing = read_projection_session(db, session)
        if existing is not None:
            return {'status': 'enabled', 'session': session, 'policy': existing}
        loaded = require_session(db, session)
        if loaded.stopped:
            raise BusinessError('session_stopped', 'The lesson has already stopped')
        if last_sequence(db, session) > 0:
            raise BusinessError('projection_conflict',
                                  'The external screen must be enabled before the first step')
        save_projection_session(db, session, ctx.policy)
        return {'status': 'enabled', 'session': session, 'policy': ctx.policy}


def _decide_hold(ctx: ProjectionContext, policy: str, session: str, sequence: int,
                 throughs: list[int], verified: list[int]) -> tuple:
    if policy == 'offer':
        passed = [through for through in throughs if through > sequence]
        if passed:
            return ('conflict', 'An issued catch-up permit already passes the designated frame',
                    {'through': max(passed)})
        return ('accept',)
    if verified and max(verified) > sequence:
        return ('conflict', 'The screen already displayed past the designated frame',
                {'verified_sequences': verified})
    receipts = ctx.screen_receipts(session)
    if receipts is None:
        if any(through > sequence for through in throughs):
            return ('pending',)
        return ('accept',)
    shown_max = max((receipt['sequence'] for receipt in receipts), default=0)
    if shown_max > sequence:
        return ('conflict', 'The screen already displayed past the designated frame',
                {'shown_sequence': shown_max})
    return ('accept',)


def request_hold(db: sqlite3.Connection, ctx: ProjectionContext, session: str,
                 request_id: str, sequence: int) -> dict:
    identifier(session, 'session')
    identifier(request_id, 'request_id')
    sequence = _positive_integer(sequence, 'sequence')
    with db:
        db.execute('BEGIN IMMEDIATE')
        policy = require_projection_session(db, session)
        bound = read_hold_by_request(db, request_id)
        if bound is not None:
            if bound['session'] != session:
                raise BusinessError('hold_conflict', 'The request number binds a different lesson')
            if bound['sequence'] != sequence:
                raise BusinessError('hold_conflict', 'The request number binds a different sequence')
            if bound['status'] == 'accepted':
                return {'status': 'accepted', 'request_id': request_id, 'sequence': sequence}
        else:
            existing = read_hold(db, session)
            if existing is not None:
                raise BusinessError('hold_conflict', 'The lesson already has a hold designation',
                                    hold=existing)
            if sequence > last_sequence(db, session):
                raise BusinessError('hold_conflict', 'The designated sequence has not been walked')
        throughs = list_offer_throughs(db, session)
        verified = read_verified(db, session)
    # The screen lookup happens outside any desk transaction.
    decision = _decide_hold(ctx, policy, session, sequence, throughs, verified)
    with db:
        db.execute('BEGIN IMMEDIATE')
        current = read_hold(db, session)
        if current is not None and current['request_id'] != request_id:
            raise BusinessError('hold_conflict', 'The lesson already has a hold designation',
                                hold=current)
        bound = read_hold_by_request(db, request_id)
        if bound is not None and bound['status'] == 'accepted':
            return {'status': 'accepted', 'request_id': request_id, 'sequence': sequence}
        if decision[0] == 'conflict':
            if bound is not None:
                delete_hold(db, session)
            raise BusinessError('hold_conflict', decision[1], **decision[2])
        if decision[0] == 'pending':
            upsert_hold(db, session, request_id, sequence, 'pending')
            return pending({'status': 'pending'})
        upsert_hold(db, session, request_id, sequence, 'accepted')
        return {'status': 'accepted', 'request_id': request_id, 'sequence': sequence}


def issue_offer(db: sqlite3.Connection, ctx: ProjectionContext, session: str,
                offer_id: str) -> dict:
    identifier(session, 'session')
    identifier(offer_id, 'offer_id')
    with db:
        db.execute('BEGIN IMMEDIATE')
        policy = require_projection_session(db, session)
        bound = read_offer(db, offer_id)
        if bound is not None:
            if bound['session'] != session:
                raise BusinessError('offer_conflict', 'The offer number binds a different lesson')
            return {'status': 'offered', 'offer': bound['offer']}
        last = last_sequence(db, session)
        if last == 0:
            return pending({'status': 'pending'})
        hold = read_hold(db, session)
        hold_sequence = hold['sequence'] if hold is not None and hold['status'] == 'accepted' else None
        frames = [{'sequence': observation.sequence, 'center': list(observation.center)}
                  for observation in read_observations_through(db, session, last)]
        offer = {'session': session, 'offer_id': offer_id, 'policy': policy,
                 'through': last, 'hold_sequence': hold_sequence, 'frames': frames}
        save_offer(db, session, offer_id, offer)
        return {'status': 'offered', 'offer': offer}


def validate_receipt(raw: object) -> dict:
    if not isinstance(raw, dict) or set(raw) != {'session', 'show_id', 'sequence', 'center'}:
        raise ValueError('receipt must contain session, show_id, sequence and center')
    identifier(raw['session'], 'receipt.session')
    identifier(raw['show_id'], 'receipt.show_id')
    sequence = _positive_integer(raw['sequence'], 'receipt.sequence')
    center = raw['center']
    if not isinstance(center, list) or len(center) != 2 or \
            any(type(component) is not int for component in center):
        raise ValueError('receipt.center must contain two coordinates')
    return {'session': raw['session'], 'show_id': raw['show_id'],
            'sequence': sequence, 'center': list(center)}


def reconcile_receipt(db: sqlite3.Connection, ctx: ProjectionContext, session: str,
                      receipt: object) -> dict:
    identifier(session, 'session')
    receipt = validate_receipt(receipt)
    with db:
        db.execute('BEGIN IMMEDIATE')
        require_projection_session(db, session)
        if receipt['session'] != session:
            raise BusinessError('reconcile_conflict', 'The receipt belongs to a different lesson')
        observation = read_observation(db, session, receipt['sequence'])
        if observation is None:
            raise BusinessError('not_found', 'The receipt references an unwalked sequence')
        if list(observation.center) != receipt['center']:
            raise BusinessError('reconcile_conflict',
                                'The receipt center does not match the walked frame')
        existing = read_receipt_by_show_id(db, session, receipt['show_id'])
        if existing is not None:
            if existing != receipt:
                raise BusinessError('reconcile_conflict', 'The show number binds a different receipt')
            return {'status': 'recorded'}
        if receipt['sequence'] in read_verified(db, session):
            raise BusinessError('reconcile_conflict',
                                'The sequence is already verified by another receipt')
        save_receipt(db, session, receipt)
        return {'status': 'recorded'}


def projection_status(db: sqlite3.Connection, ctx: ProjectionContext, session: str) -> dict:
    identifier(session, 'session')
    with db:
        db.execute('BEGIN')
        policy = require_projection_session(db, session)
        loaded = require_session(db, session)
        hold = read_hold(db, session)
        verified = read_verified(db, session)
        last = last_sequence(db, session)
    is_pending = hold is not None and hold['status'] == 'pending'
    if not loaded.stopped and last > 0:
        receipts = ctx.screen_receipts(session)
        if receipts is None:
            is_pending = True
        else:
            shown = [receipt['sequence'] for receipt in receipts]
            if last not in shown or any(sequence not in verified for sequence in shown):
                is_pending = True
    return {
        'session': session,
        'center': list(loaded.center),
        'policy': policy,
        'hold': hold,
        'verified_sequences': verified,
        'pending': is_pending,
    }
