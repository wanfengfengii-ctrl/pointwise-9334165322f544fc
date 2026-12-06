import json
import sqlite3
from dataclasses import dataclass

from close.coverage import build_coverage
from close.cut import prepare_cut
from projection.stage import ProjectionContext, read_hold, read_projection_session, read_verified
from slide.grid import BusinessError, Cell, identifier
from viewer.motion import read_active_tracks
from viewer.observations import Observation, last_sequence, read_observations_through
from viewer.outcome import pending
from viewer.sessions import require_session


@dataclass(frozen=True, slots=True)
class ObservationRecord:
    receipt_id: str
    session: str
    through_sequence: int
    walk: tuple[Observation, ...]
    coverage: tuple[Cell, ...]
    projection: dict | None = None

    def payload(self) -> dict:
        data = {
            'receipt_id': self.receipt_id,
            'session': self.session,
            'through_sequence': self.through_sequence,
            'walk': [observation.payload() for observation in self.walk],
            'coverage': [list(cell) for cell in self.coverage],
            'coverage_count': len(self.coverage),
        }
        if self.projection is not None:
            data['projection'] = self.projection
        return data


def init_observation_records(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS observation_records (
            receipt_id TEXT PRIMARY KEY NOT NULL,
            session TEXT NOT NULL UNIQUE REFERENCES viewer_sessions(session),
            record TEXT NOT NULL
        )
    ''')


def read_signed_record(db: sqlite3.Connection, receipt_id: str) -> ObservationRecord | None:
    row = db.execute('SELECT record FROM observation_records WHERE receipt_id = ?', (receipt_id,)).fetchone()
    if row is None:
        return None
    data = json.loads(row['record'])
    walk = tuple(Observation(item['sequence'], tuple(item['center']), item['request_id'], item['axis'])
                 for item in data['walk'])
    coverage = tuple(tuple(cell) for cell in data['coverage'])
    return ObservationRecord(receipt_id, data['session'], data['through_sequence'], walk, coverage,
                             data.get('projection'))


def _projection_evidence(ctx: ProjectionContext | None, session: str, last: int,
                         hold_sequence: int | None, verified: list[int]) -> dict | None:
    """The signed projection object, or None when display evidence is still missing."""
    if last == 0:
        return {'hold_sequence': hold_sequence, 'receipts': []}
    receipts = ctx.screen_receipts(session) if ctx is not None else None
    if receipts is None:
        return None
    shown = [receipt['sequence'] for receipt in receipts]
    if last not in shown or any(sequence not in verified for sequence in shown):
        return None
    return {'hold_sequence': hold_sequence, 'receipts': receipts}


def close_run(db: sqlite3.Connection, projection: ProjectionContext | None,
              session: str, receipt_id: str) -> dict:
    identifier(session, 'session')
    identifier(receipt_id, 'receipt_id')
    with db:
        db.execute('BEGIN IMMEDIATE')
        existing = read_signed_record(db, receipt_id)
        if existing is not None:
            if existing.session != session:
                raise BusinessError('record_conflict', 'The record number binds a different lesson')
            return {'status': 'signed', 'record': existing.payload()}
        loaded = require_session(db, session)
        if loaded.stopped:
            raise BusinessError('session_stopped', 'The lesson already has a closing record')
        if read_active_tracks(db, session):
            return {'status': 'closing_pending', 'session': session}
        enabled = read_projection_session(db, session) is not None
        last = last_sequence(db, session)
        hold = read_hold(db, session) if enabled else None
        hold_sequence = hold['sequence'] if hold is not None and hold['status'] == 'accepted' else None
        verified = read_verified(db, session) if enabled else []
    projection_payload = None
    if enabled:
        # The screen lookup happens outside any desk transaction.
        projection_payload = _projection_evidence(projection, session, last, hold_sequence, verified)
        if projection_payload is None:
            return pending({'status': 'closing_pending', 'session': session})
    with db:
        db.execute('BEGIN IMMEDIATE')
        existing = read_signed_record(db, receipt_id)
        if existing is not None:
            if existing.session != session:
                raise BusinessError('record_conflict', 'The record number binds a different lesson')
            return {'status': 'signed', 'record': existing.payload()}
        cut = prepare_cut(db, session)
        if cut is None:
            return {'status': 'closing_pending', 'session': session}
        walk = read_observations_through(db, cut.session, cut.through_sequence)
        record = ObservationRecord(receipt_id, cut.session, cut.through_sequence, walk,
                                   build_coverage(walk), projection_payload)
        payload = record.payload()
        db.execute('INSERT INTO observation_records (receipt_id, session, record) VALUES (?, ?, ?)',
                   (receipt_id, session, json.dumps(payload, separators=(',', ':'))))
        return {'status': 'signed', 'record': payload}
