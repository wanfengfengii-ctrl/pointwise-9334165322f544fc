from dataclasses import dataclass

Cell = tuple[int, int]


class BusinessError(Exception):
    def __init__(self, code: str, message: str, **details: object):
        super().__init__(message)
        self.code = code
        self.details = details


def identifier(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{field} must be a nonempty string')
    return value


def integer(value: object, field: str) -> int:
    if type(value) is not int or not -(2**63) <= value < 2**63:
        raise ValueError(f'{field} must be a signed 64-bit integer')
    return value


@dataclass(frozen=True, slots=True)
class GridBounds:
    min_x: int
    max_x: int
    min_y: int
    max_y: int

    def __post_init__(self) -> None:
        for field in ('min_x', 'max_x', 'min_y', 'max_y'):
            integer(getattr(self, field), field)
        if self.min_x > self.max_x or self.min_y > self.max_y:
            raise ValueError('bounds minima must not exceed maxima')

    def contains(self, cell: Cell) -> bool:
        x, y = cell
        return self.min_x <= x <= self.max_x and self.min_y <= y <= self.max_y

    def contains_target(self, axis: str, target: int) -> bool:
        if axis == 'x':
            return self.min_x <= target <= self.max_x
        return self.min_y <= target <= self.max_y


def validate_cell(raw: object, field: str = 'cell') -> Cell:
    if not isinstance(raw, (list, tuple)) or len(raw) != 2:
        raise ValueError(f'{field} must contain two coordinates')
    return integer(raw[0], f'{field}.x'), integer(raw[1], f'{field}.y')


def axis_index(axis: object) -> int:
    if axis == 'x':
        return 0
    if axis == 'y':
        return 1
    raise ValueError('axis must be x or y')


def axis_cells(start: int, target: int) -> range:
    direction = 1 if target >= start else -1
    return range(start, target + direction, direction)
