import sqlite3

from close.record import read_signed_record
from slide.grid import BusinessError, identifier


def read_record(db: sqlite3.Connection, receipt_id: str) -> dict:
    identifier(receipt_id, 'receipt_id')
    record = read_signed_record(db, receipt_id)
    if record is None:
        raise BusinessError('not_found', 'Observation record does not exist')
    return {'record': record.payload()}
