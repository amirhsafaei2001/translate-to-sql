"""Compare a real answer with the reference rows. The same rule applies to every model."""

from itertools import permutations

from .questions import Question


def matches(question: Question, expected: list[tuple], actual: list[tuple]) -> bool:
    """True if some choice of the answer's columns reproduces the expected rows.

    Extra columns and another column order are fine; missing, extra or repeated rows are not.
    """
    if len(expected) != len(actual):
        return False
    if not expected:
        return True
    wanted = question.required or range(len(expected[0]))
    target = [tuple(row[i] for i in wanted) for row in expected]
    if not question.ordered:
        target.sort(key=_sort_key)
    for choice in permutations(range(len(actual[0])), len(wanted)):
        rows = [tuple(row[i] for i in choice) for row in actual]
        if not question.ordered:
            rows.sort(key=_sort_key)
        if all(
            _same(a, b, question.tolerance)
            for left, right in zip(target, rows, strict=True)
            for a, b in zip(left, right, strict=True)
        ):
            return True
    return False


def _sort_key(row: tuple) -> tuple:
    """Text first, so that a small numeric difference cannot change the pairing of rows."""
    return (
        tuple(str(v) for v in row if not isinstance(v, int | float)),
        tuple(v for v in row if isinstance(v, int | float)),
    )


def _same(expected, actual, tolerance: float) -> bool:
    if isinstance(expected, int | float) and isinstance(actual, int | float):
        return abs(expected - actual) <= tolerance + 1e-9
    return expected == actual
