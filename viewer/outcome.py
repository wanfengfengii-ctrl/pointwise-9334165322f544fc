"""Transport-level result wrapper so business operations can request a non-200 status."""


class Outcome:
    __slots__ = ('status', 'payload')

    def __init__(self, status: int, payload: dict):
        self.status = status
        self.payload = payload


def pending(payload: dict) -> Outcome:
    return Outcome(202, payload)
