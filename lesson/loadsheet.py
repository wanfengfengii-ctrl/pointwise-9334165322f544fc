from dataclasses import dataclass

from lesson.routes import RouteSegment, normalize_route
from slide.grid import Cell, identifier, validate_cell


@dataclass(frozen=True, slots=True)
class LoadSheet:
    session: str
    slide_id: str
    version: str
    origin: Cell
    route: tuple[RouteSegment, ...]


def build_loadsheet(session: str, slide_id: str, version: str, origin: Cell,
                    route: tuple[RouteSegment, ...]) -> LoadSheet:
    return LoadSheet(session, slide_id, version, origin, route)


def loadsheet_payload(sheet: LoadSheet) -> dict:
    return {
        'session': sheet.session,
        'slide_id': sheet.slide_id,
        'version': sheet.version,
        'origin': list(sheet.origin),
        'route': [
            {'axis': segment.axis, 'start': list(segment.start), 'end': list(segment.end)}
            for segment in sheet.route
        ],
    }


def parse_loadsheet(raw: object) -> LoadSheet:
    if not isinstance(raw, dict) or set(raw) != {'session', 'slide_id', 'version', 'origin', 'route'}:
        raise ValueError('manifest must contain session, slide_id, version, origin and route')
    return build_loadsheet(
        identifier(raw['session'], 'session'), identifier(raw['slide_id'], 'slide_id'),
        identifier(raw['version'], 'version'), validate_cell(raw['origin'], 'origin'),
        normalize_route(raw['route']),
    )
