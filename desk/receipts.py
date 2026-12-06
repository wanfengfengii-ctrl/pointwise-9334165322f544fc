import json
import sqlite3
from dataclasses import dataclass

from slide.grid import Cell
from viewer.start_log import ActualStart


@dataclass(frozen=True, slots=True)
class StartReceipt:
    session: str
    request_id: str
    axis: str
    target: int
    center: Cell
    start_sequence: int

    def payload(self) -> dict:
        return {'session': self.session, 'request_id': self.request_id, 'axis': self.axis,
                'target': self.target, 'center': list(self.center),
                'start_sequence': self.start_sequence}

    def response(self) -> dict:
        return {'status': 'started', 'receipt': self.payload()}


def init_movement_receipts(db: sqlite3.Connection) -> None:
    db.execute('''
        CREATE TABLE IF NOT EXISTS movement_receipts (
            session TEXT NOT NULL,
            request_id TEXT NOT NULL,
            receipt TEXT NOT NULL,
            PRIMARY KEY (session, request_id),
            FOREIGN KEY (session, request_id) REFERENCES movement_requests(session, request_id),
            FOREIGN KEY (session, request_id) REFERENCES actual_starts(session, request_id)
        )
    ''')


def receipt_from_start(actual: ActualStart) -> StartReceipt:
    return StartReceipt(actual.session, actual.request_id, actual.axis, actual.target,
                        actual.center, actual.start_sequence)


def read_receipt(db: sqlite3.Connection, session: str, request_id: str) -> StartReceipt | None:
    row = db.execute('''
        SELECT receipt FROM movement_receipts WHERE session = ? AND request_id = ?
    ''', (session, request_id)).fetchone()
    if row is None:
        return None
    data = json.loads(row['receipt'])
    return StartReceipt(data['session'], data['request_id'], data['axis'], data['target'],
                        tuple(data['center']), data['start_sequence'])


def save_receipt(db: sqlite3.Connection, receipt: StartReceipt) -> None:
    db.execute('INSERT INTO movement_receipts (session, request_id, receipt) VALUES (?, ?, ?)',
               (receipt.session, receipt.request_id, json.dumps(receipt.payload(), separators=(',', ':'))))
