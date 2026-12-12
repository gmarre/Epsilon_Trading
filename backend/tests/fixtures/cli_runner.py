"""Invoke the `noam` CLI with an output that does not depend on the terminal.

In CI (GITHUB_ACTIONS, FORCE_COLOR) Typer forces a Rich terminal: the output carries ANSI
codes and the panels are wrapped or truncated to the terminal width, so a plain substring
such as "--source" may be missing from it. The `cli` fixture (tests/conftest.py) removes
both effects.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass

from typer.testing import CliRunner

from noam.cli import app

# CSI sequences (colors, styles, cursor) and OSC sequences (hyperlinks)
ANSI_ESCAPE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")

TERMINAL_WIDTH = 200
# Environment of each invocation; None removes the variable while the command runs.
CLI_ENV: Mapping[str, str | None] = {
    "COLUMNS": str(TERMINAL_WIDTH),
    "NO_COLOR": "1",
    "TERM": "dumb",
    "FORCE_COLOR": None,
    "PY_COLORS": None,
    "TERMINAL_WIDTH": None,
}

# Click / Typer exit code for a usage error (missing option, bad value, unknown command)
USAGE_ERROR = 2


def strip_ansi(text: str) -> str:
    return ANSI_ESCAPE.sub("", text)


@dataclass(frozen=True)
class CliResult:
    exit_code: int
    output: str  # stdout and stderr, interleaved as written, without ANSI codes
    exception: BaseException | None


Cli = Callable[[Sequence[str]], CliResult]


def invoke(args: Sequence[str]) -> CliResult:
    result = CliRunner(env=CLI_ENV).invoke(app, list(args), color=False)
    # Result.output mixes stdout and stderr in the order they were written
    return CliResult(result.exit_code, strip_ansi(result.output), result.exception)
