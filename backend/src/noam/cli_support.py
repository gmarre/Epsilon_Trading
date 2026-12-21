"""Shared helpers for the Typer CLI: French help option, UTF-8 output, clean errors, lock of
the heavy commands."""

from __future__ import annotations

import functools
import io
import sys
from collections.abc import Callable, Generator
from contextlib import contextmanager
from typing import Any, NoReturn

import typer
from pydantic import ValidationError
from typer.core import TyperCommand, TyperGroup, TyperOption

HELP_OPTION_TEXT = "Affiche ce message et quitte."


def _translate_help_option(option: TyperOption | None) -> TyperOption | None:
    if option is not None:
        option.help = HELP_OPTION_TEXT
    return option


class FrenchGroup(TyperGroup):
    """Typer group whose --help option is described in French."""

    def get_help_option(self, ctx: Any) -> TyperOption | None:
        return _translate_help_option(super().get_help_option(ctx))


class FrenchCommand(TyperCommand):
    """Typer command whose --help option is described in French."""

    def get_help_option(self, ctx: Any) -> TyperOption | None:
        return _translate_help_option(super().get_help_option(ctx))


def new_app(help_text: str, **kwargs: Any) -> typer.Typer:
    """Typer (sub-)application using the French help option."""
    return typer.Typer(help=help_text, cls=FrenchGroup, no_args_is_help=True, **kwargs)


def use_utf8_output() -> None:
    """Force UTF-8 on redirected stdout/stderr (Windows defaults to cp1252 and fails on '→')."""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper) and not stream.isatty():
            stream.reconfigure(encoding="utf-8", errors="replace")


def fail(message: str, code: int = 1) -> NoReturn:
    """Print a clean error (no traceback) and exit."""
    typer.echo(f"[ERREUR] {message}", err=True)
    raise typer.Exit(code=code)


def settings_error_message(error: ValidationError) -> str:
    fields = ", ".join(str(e["loc"][0]).upper() for e in error.errors() if e["loc"])
    return (
        f"configuration invalide ou incomplète ({fields}). "
        "Vérifie le fichier .env (voir .env.example)."
    )


@contextmanager
def heavy_command(what: str) -> Generator[None]:
    """Run the block as the only heavy command of the machine (`noam.core.heavy_lock`): a second
    one waits, with a message naming the command that runs. Without valid settings or without
    the DATA_ROOT folder, the block runs unlocked and reports the error itself: the lock never
    creates a missing DATA_ROOT."""
    from noam.core.heavy_lock import heavy_lock
    from noam.settings import get_settings

    try:
        data_root = get_settings().data_root
    except ValidationError:
        yield
        return
    if not data_root.is_dir():
        yield
        return
    with heavy_lock(data_root, what, on_wait=lambda m: typer.echo(m, err=True)):
        yield


def heavy[**P, R](what: str) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Decorator of a heavy Typer command (placed under `@app.command`): `heavy_command`
    around the whole body. `functools.wraps` keeps the signature Typer reads."""

    def decorate(command: Callable[P, R]) -> Callable[P, R]:
        @functools.wraps(command)
        def run(*args: P.args, **kwargs: P.kwargs) -> R:
            with heavy_command(what):
                return command(*args, **kwargs)

        return run

    return decorate
