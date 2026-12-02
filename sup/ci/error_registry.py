"""Typed failure classes used by the CI test runner."""
from dataclasses import dataclass
from enum import Enum


@dataclass(frozen=True)
class FailureClass:
    label: str
    exit_code: int
    message: str


class GateFailure(Enum):
    SHARD_FORMAT = FailureClass(
        'shard-format', 2, 'PILOT_TEST_SHARD must be formatted as <i>/<n>')
    SHARD_RANGE = FailureClass(
        'shard-range', 2, 'PILOT_TEST_SHARD requires 1 <= i <= n <= 16')
    SHARD_COUNT = FailureClass(
        'shard-count', 2,
        'PILOT_TEST_SHARD cannot exceed the discovered module count')
    SELECTOR_UNKNOWN = FailureClass(
        'selector-unknown', 0, 'selector returned unknown test modules')
    TESTS_FAILED = FailureClass('tests-failed', 1, '')

    @property
    def exit_code(self):
        return self.value.exit_code

    @property
    def message(self):
        return self.value.message


class GateError(ValueError):
    def __init__(self, failure):
        self.failure = failure
        super().__init__(failure.message)


def selector_fallback_reason(error):
    return f'selector error, running all tests: {error}'


def stderr_line(error):
    return f'run_unittests: {error}\n'


def exit_code(error):
    if isinstance(error, GateError):
        return error.failure.exit_code
    return 2
