import sqlite3

from desk.receipts import read_receipt
from desk.reconcile import LinkUnavailable, StartLink, reconcile_start
from desk.requests import bind_request, set_request_state
from slide.grid import BusinessError, axis_index, identifier, integer
from viewer.load import read_loaded_slide
from viewer.sessions import require_session


def move(db: sqlite3.Connection, link: StartLink, session: str, request_id: str,
         axis: str, target: int) -> dict:
    identifier(session, 'session')
    identifier(request_id, 'request_id')
    axis_index(axis)
    integer(target, 'target')
    with db:
        db.execute('BEGIN IMMEDIATE')
        loaded = require_session(db, session)
        request = bind_request(db, session, request_id, axis, target)
        receipt = read_receipt(db, session, request_id)
        if receipt is not None:
            return receipt.response()
        if request.attempt == 0:
            if loaded.stopped:
                raise BusinessError('session_stopped', 'The lesson has already stopped')
            if not read_loaded_slide(db, loaded).bounds.contains_target(axis, target):
                raise ValueError('target falls outside the bounds for its axis')
        attempt = request.attempt + 1
        set_request_state(db, request, 'pending', attempt=attempt)

    # Delivery occurs after the binding commits and outside any desk transaction.
    try:
        outcome = link.start(session, request_id, axis, target)
    except LinkUnavailable:
        try:
            actual = link.lookup(session, request_id)
        except LinkUnavailable:
            actual = None
        return reconcile_start(db, session, request_id, actual=actual, attempt=attempt)
    return reconcile_start(db, session, request_id, actual=outcome.actual,
                           attempt=attempt, decision=outcome.status)
