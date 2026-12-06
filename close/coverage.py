from slide.grid import Cell
from viewer.observations import Observation


def build_coverage(walk: tuple[Observation, ...]) -> tuple[Cell, ...]:
    return tuple(sorted({observation.center for observation in walk}))
