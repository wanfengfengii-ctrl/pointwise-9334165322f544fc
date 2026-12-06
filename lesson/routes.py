from dataclasses import dataclass

from slide.grid import Cell, validate_cell


@dataclass(frozen=True, slots=True)
class RouteSegment:
    number: int
    axis: str
    start: Cell
    end: Cell


def normalize_route(raw: object) -> tuple[RouteSegment, ...]:
    if not isinstance(raw, (list, tuple)):
        raise ValueError('route must be an array of segments')
    segments = []
    for number, item in enumerate(raw, 1):
        if not isinstance(item, dict) or set(item) != {'axis', 'start', 'end'}:
            raise ValueError(f'route segment {number} must specify axis, start and end')
        if not isinstance(item['axis'], str):
            raise ValueError(f'route segment {number} axis must be a string')
        segments.append(RouteSegment(
            number, item['axis'],
            validate_cell(item['start'], f'route segment {number} start'),
            validate_cell(item['end'], f'route segment {number} end'),
        ))
    return tuple(segments)
