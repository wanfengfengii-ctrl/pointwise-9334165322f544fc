from dataclasses import dataclass

from lesson.routes import RouteSegment
from slide.grid import Cell, GridBounds, axis_cells, axis_index
from slide.mask import ObservationMask


@dataclass(frozen=True, slots=True)
class ProofIssue:
    code: str
    segment: int | None
    cell: Cell

    def payload(self) -> dict:
        return {'code': self.code, 'segment': self.segment, 'cell': list(self.cell)}


def _cell_issue(cell: Cell, segment: int | None, bounds: GridBounds,
                mask: ObservationMask) -> ProofIssue | None:
    if not bounds.contains(cell):
        return ProofIssue('outside_bounds', segment, cell)
    if not mask.contains(cell):
        return ProofIssue('blank_cell', segment, cell)
    return None


def prove_route(origin: Cell, route: tuple[RouteSegment, ...], bounds: GridBounds,
                mask: ObservationMask) -> ProofIssue | None:
    issue = _cell_issue(origin, None, bounds, mask)
    if issue is not None:
        return issue
    previous = origin
    for segment in route:
        if segment.start != previous:
            return ProofIssue('discontinuous_route', segment.number, segment.start)
        if segment.axis not in ('x', 'y'):
            return ProofIssue('invalid_axis', segment.number, segment.start)
        moving = axis_index(segment.axis)
        fixed = 1 - moving
        if segment.start[fixed] != segment.end[fixed]:
            return ProofIssue('not_axis_aligned', segment.number, segment.end)
        fixed_coordinate = segment.start[fixed]
        for coordinate in axis_cells(segment.start[moving], segment.end[moving]):
            cell = (coordinate, fixed_coordinate) if moving == 0 else (fixed_coordinate, coordinate)
            issue = _cell_issue(cell, segment.number, bounds, mask)
            if issue is not None:
                return issue
        previous = segment.end
    return None
