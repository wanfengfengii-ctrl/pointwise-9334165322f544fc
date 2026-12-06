import sqlite3
from typing import Protocol

from desk.receipts import read_receipt, receipt_from_start, save_receipt
from desk.requests import read_request, set_request_state
from slide.grid import BusinessError, identifier
from viewer.motion import StartDecision
from viewer.start_log import ActualStart


class LinkUnavailable(ConnectionError):
    pass


class StartLink(Protocol):
    def start(self, session: str, request_id: str, axis: str, target: int) -> StartDecision: ...

    def lookup(self, session: str, request_id: str) -> ActualStart | None: ...


def reconcile_start(db: sqlite3.Connection, session: str, request_id: str, *,
                    actual: ActualStart | None, attempt: int | None = None,
                    decision: str | None = None, lookup_available: bool = True) -> dict:
    with db:
        db.execute('BEGIN IMMEDIATE')
        receipt = read_receipt(db, session, request_id)
        if receipt is not None:
            return receipt.response()
        request = read_request(db, session, request_id)
        if request is None:
            raise BusinessError('not_found', 'Movement request does not exist')
        if actual is not None:
            facts = (actual.session, actual.request_id, actual.axis, actual.target)
            bound = (request.session, request.request_id, request.axis, request.target)
            if facts != bound:
                raise BusinessError('start_mismatch', 'Start evidence does not match the bound request')
            receipt = receipt_from_start(actual)
            save_receipt(db, receipt)
            set_request_state(db, request, 'started')
            return receipt.response()
        if attempt is None:
            return {'status': request.state if lookup_available else 'pending'}
        if decision == 'stopped':
            raise BusinessError('session_stopped', 'The lesson has already stopped')
        if attempt == request.attempt and decision == 'waiting':
            set_request_state(db, request, 'waiting')
            return {'status': 'waiting'}
        return {'status': 'pending'}


def move_status(db: sqlite3.Connection, link: StartLink, session: str, request_id: str) -> dict:
    identifier(session, 'session')
    identifier(request_id, 'request_id')
    if read_request(db, session, request_id) is None:
        raise BusinessError('not_found', 'Movement request does not exist')
    receipt = read_receipt(db, session, request_id)
    if receipt is not None:
        return receipt.response()
    try:
        actual = link.lookup(session, request_id)
    except LinkUnavailable:
        return reconcile_start(db, session, request_id, actual=None, lookup_available=False)
    return reconcile_start(db, session, request_id, actual=actual)
