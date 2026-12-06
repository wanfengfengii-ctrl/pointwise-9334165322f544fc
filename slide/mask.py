from dataclasses import dataclass

from slide.grid import Cell, GridBounds, validate_cell


@dataclass(frozen=True, slots=True)
class ObservationMask:
    cells: frozenset[Cell]

    def contains(self, cell: Cell) -> bool:
        return cell in self.cells


def build_mask(bounds: GridBounds, observable: object) -> ObservationMask:
    if not isinstance(observable, (list, tuple)):
        raise ValueError('observable must be an array of cells')
    cells: set[Cell] = set()
    for index, raw_cell in enumerate(observable):
        cell = validate_cell(raw_cell, f'observable[{index}]')
        if not bounds.contains(cell):
            raise ValueError(f'observable[{index}] falls outside the bounds')
        cells.add(cell)
    return ObservationMask(frozenset(cells))
