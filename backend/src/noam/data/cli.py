"""`noam data` commands: raw data download, integrity check, connection check."""

from __future__ import annotations

import os
from collections.abc import Callable
from datetime import date, timedelta
from enum import StrEnum

import typer
from pydantic import ValidationError

from noam.cli_support import FrenchCommand, fail, heavy, new_app, settings_error_message
from noam.core.calendar import NEW_YORK
from noam.core.clock import Clock, SystemClock
from noam.data.base.minute import build_minute
from noam.data.ingest.connections import run_checks
from noam.data.ingest.errors import ConfigurationError, IngestError
from noam.data.ingest.flatfiles import run_flatfiles
from noam.data.ingest.free_sources import (
    CBOE_USER_AGENT,
    SEC_USER_AGENT_HINT,
    run_free_sources,
)
from noam.data.ingest.http import HttpClient, RequestsHttp
from noam.data.ingest.integrity import run_integrity
from noam.data.ingest.layout import DATASETS, Dataset, RawLayout
from noam.data.ingest.objectstore import ObjectStore, S3ObjectStore
from noam.data.ingest.reference import run_reference
from noam.data.ingest.reference_api import run_reference_api
from noam.data.ingest.runlog import run_logger
from noam.data.memory import describe_peak_memory
from noam.settings import Settings, get_settings

MASSIVE_USER_AGENT = "NOAM/0.1"

data_app = new_app("Données : téléchargement, vérification, base Parquet (P1-01 à P1-05).")


class DatasetChoice(StrEnum):
    day = "day"
    minute = "minute"
    all = "all"


def _datasets(choice: DatasetChoice) -> tuple[Dataset, ...]:
    return DATASETS if choice is DatasetChoice.all else (choice.value,)  # type: ignore[return-value]


NOTE = "défaut : {d}, ou NOAM_WORKERS s'il est plus petit"


def _default_workers() -> int:
    return max(1, min(8, os.cpu_count() or 1))


def _workers(asked: int | None, default: int, settings: Settings) -> int:
    """`--workers` if given, else the command's default capped by NOAM_WORKERS (DEP-01)."""
    if asked is not None:
        return asked
    cap = settings.noam_workers
    return default if cap is None else min(default, cap)


def _settings() -> Settings:
    try:
        return get_settings()
    except ValidationError as e:
        fail(settings_error_message(e))


def _layout(settings: Settings) -> RawLayout:
    layout = RawLayout(settings.data_root)
    if not settings.data_root.is_dir():
        fail(f"DATA_ROOT introuvable : {settings.data_root}. Le disque de données est-il branché ?")
    return layout


@data_app.command("verify", cls=FrenchCommand)
@heavy("noam data verify")
def verify(
    full: bool = typer.Option(
        False, "--full", help="Décompresse aussi tous les fichiers minute (long : ~47 Go)."
    ),
    dataset: DatasetChoice = typer.Option(DatasetChoice.all, "--dataset", help="Jeu à vérifier."),
    workers: int | None = typer.Option(
        None,
        "--workers",
        min=1,
        help="Processus de contrôle en parallèle (défaut : cœurs, 8 au plus, ou NOAM_WORKERS).",
    ),
) -> None:
    """Vérifie l'archive brute : manquants, tailles, .part, gzip, séances NYSE (lecture seule)."""
    settings = _settings()
    workers = _workers(workers, _default_workers(), settings)
    layout = _layout(settings)
    clock = SystemClock()
    with run_logger("data_verify", layout.logs_dir, clock) as log:
        result = run_integrity(
            layout,
            start_date=settings.data_start_date,
            datasets=_datasets(dataset),
            full=full,
            workers=workers,
            clock=clock,
            log=log,
        )
    typer.echo("\n" + result.text + f"\n\nRapport enregistré : {result.report_path}")
    raise typer.Exit(code=0 if result.ok else 1)


class SourceChoice(StrEnum):
    flatfiles = "flatfiles"
    reference = "reference"
    reference_api = "reference-api"
    free = "free"
    sec_6k = "sec-6k"
    sec_6k_exhibits = "sec-6k-exhibits"
    all = "all"


def make_object_store(settings: Settings) -> ObjectStore:
    """S3 store of the Massive flat files; ConfigurationError if a key is missing."""
    missing = [
        name
        for name, value in (
            ("MASSIVE_S3_ACCESS_KEY", settings.massive_s3_access_key),
            ("MASSIVE_S3_SECRET_KEY", settings.massive_s3_secret_key),
        )
        if value is None
    ]
    if missing or settings.massive_s3_access_key is None or settings.massive_s3_secret_key is None:
        raise ConfigurationError("clés manquantes dans .env : " + ", ".join(missing))
    return S3ObjectStore(
        endpoint=settings.massive_s3_endpoint,
        bucket=settings.massive_s3_bucket,
        access_key=settings.massive_s3_access_key,
        secret_key=settings.massive_s3_secret_key,
    )


def make_massive_http(settings: Settings) -> HttpClient:
    """Massive REST client; ConfigurationError if the API key is missing."""
    if settings.massive_api_key is None:
        raise ConfigurationError("clé manquante dans .env : MASSIVE_API_KEY")
    return RequestsHttp(user_agent=MASSIVE_USER_AGENT, bearer=settings.massive_api_key)


def make_sec_http(settings: Settings) -> HttpClient:
    """SEC EDGAR client; ConfigurationError if the user agent has no e-mail."""
    agent = settings.sec_user_agent
    if agent is None or "@" not in agent.get_secret_value():
        raise ConfigurationError(SEC_USER_AGENT_HINT)
    return RequestsHttp(user_agent=agent)


def make_cboe_http(_settings: Settings) -> HttpClient:
    return RequestsHttp(user_agent=CBOE_USER_AGENT)


# Factories replaced in tests (no network).
object_store_factory: Callable[[Settings], ObjectStore] = make_object_store
massive_http_factory: Callable[[Settings], HttpClient] = make_massive_http
sec_http_factory: Callable[[Settings], HttpClient] = make_sec_http
cboe_http_factory: Callable[[Settings], HttpClient] = make_cboe_http
clock_factory: Callable[[], Clock] = SystemClock


def _parse_date(value: str | None, option: str) -> date | None:
    if value is None:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        fail(f"{option} doit être une date AAAA-MM-JJ, reçu {value!r}.")


@data_app.command("download", cls=FrenchCommand)
def download(
    source: SourceChoice = typer.Option(
        ...,
        "--source",
        help="Source à télécharger (obligatoire, pour éviter tout lancement par erreur).",
    ),
    dataset: DatasetChoice = typer.Option(
        DatasetChoice.all, "--dataset", help="Flat files : jeu day, minute ou les deux."
    ),
    start: str | None = typer.Option(
        None, "--start", help="AAAA-MM-JJ (défaut : DATA_START_DATE de .env)."
    ),
    end: str | None = typer.Option(None, "--end", help="AAAA-MM-JJ (défaut : aujourd'hui)."),
    workers: int = typer.Option(6, "--workers", min=1, help="Téléchargements en parallèle."),
    simulation: bool = typer.Option(
        False, "--simulation", help="Liste et estime sans rien télécharger ni écrire."
    ),
    repair: bool = typer.Option(
        False, "--repair", help="Remplace les fichiers dont la taille diffère de la source."
    ),
    no_snapshots: bool = typer.Option(
        False, "--no-snapshots", help="Référentiel : sans les instantanés mensuels."
    ),
    no_sec: bool = typer.Option(False, "--no-sec", help="Sources gratuites : sans la SEC."),
    rate: float = typer.Option(
        5.0, "--rate", min=0.1, max=5.0, help="6-K : requêtes par seconde (5 au plus)."
    ),
    sixk_window: int = typer.Option(
        100,
        "--sixk-window",
        min=0,
        help="6-K : jours autour d'une séance qui passe les filtres (0 : tous les 6-K).",
    ),
) -> None:
    """Télécharge les données brutes manquantes (idempotent, reprend là où il s'est arrêté)."""
    settings = _settings()
    layout = _layout(settings)
    clock = clock_factory()
    start_date = _parse_date(start, "--start") or settings.data_start_date
    end_date = _parse_date(end, "--end") or clock.now().astimezone(NEW_YORK).date()
    if end_date < start_date:
        fail("--end est avant --start.")
    logs_dir = None if simulation else layout.logs_dir
    ok = True
    try:
        with run_logger("data_download", logs_dir, clock) as log:
            if simulation:
                log.info("SIMULATION : lecture seule, rien ne sera téléchargé ni écrit.")
            today = clock.now().astimezone(NEW_YORK).date()
            if source in (SourceChoice.flatfiles, SourceChoice.all):
                store = object_store_factory(settings)
                ok &= run_flatfiles(
                    layout,
                    store,
                    _datasets(dataset),
                    start=start_date,
                    end=end_date,
                    workers=workers,
                    simulation=simulation,
                    repair=repair,
                    clock=clock,
                    log=log,
                    bucket_label=settings.massive_s3_bucket,
                )
            if source in (SourceChoice.reference, SourceChoice.all):
                ok &= run_reference(
                    layout,
                    None if simulation else massive_http_factory(settings),
                    api_base=settings.massive_api_base,
                    today=today,
                    start=start_date,
                    snapshots=not no_snapshots,
                    simulation=simulation,
                    log=log,
                )
            if source is SourceChoice.reference_api:  # not in "all": one-off, ~25,000 calls
                ok &= run_reference_api(
                    layout,
                    None if simulation else (lambda: massive_http_factory(settings)),
                    api_base=settings.massive_api_base,
                    today=today,
                    start=start_date,
                    workers=min(workers, 4),
                    simulation=simulation,
                    log=log,
                )
            if source in (SourceChoice.free, SourceChoice.all):
                ok &= run_free_sources(
                    layout,
                    cboe_http=None if simulation else cboe_http_factory(settings),
                    sec_http=None if simulation or no_sec else sec_http_factory(settings),
                    today=today,
                    include_sec=not no_sec,
                    simulation=simulation,
                    log=log,
                )
            if source is SourceChoice.sec_6k:  # not in "all": needs base/ (filters, universe)
                from noam.data.events.sixk import sixk_plan
                from noam.data.ingest.sec_6k import run_sec_6k

                years = list(range(start_date.year, end_date.year + 1))
                ok &= run_sec_6k(
                    layout,
                    None if simulation else sec_http_factory(settings),
                    sixk_plan(
                        settings.data_root,
                        years,
                        log=log,
                        window=timedelta(days=sixk_window) if sixk_window else None,
                    ),
                    rate=rate,
                    simulation=simulation,
                    log=log,
                )
            if source is SourceChoice.sec_6k_exhibits:  # after sec-6k: untitled covers only
                from noam.data.events.earnings import sixk_flags_path
                from noam.data.events.sixk import classify_documents, exhibit_plan
                from noam.data.ingest.sec_6k import run_sec_6k_exhibits

                flags, _ = classify_documents(
                    layout, sixk_flags_path(settings.data_root), write=not simulation
                )
                ok &= run_sec_6k_exhibits(
                    layout,
                    None if simulation else sec_http_factory(settings),
                    exhibit_plan(flags),
                    rate=rate,
                    simulation=simulation,
                    log=log,
                )
            log.info(
                "TERMINÉ %s.%s",
                "sans erreur" if ok else "AVEC ERREURS",
                "" if simulation else " Lance ensuite noam data verify.",
            )
    except IngestError as e:
        fail(str(e))
    except KeyboardInterrupt:
        fail("interrompu. Relance la même commande pour reprendre.", code=130)
    except Exception as e:  # network or unexpected: clean message, no traceback
        fail(f"erreur inattendue ({type(e).__name__}) : {e}")
    raise typer.Exit(code=0 if ok else 1)


@data_app.command("check", cls=FrenchCommand)
def check() -> None:
    """Teste la configuration, le disque et l'accès à Massive, CBOE et SEC (sans téléchargement)."""
    settings = _settings()
    layout = _layout(settings)
    try:
        report = run_checks(
            layout,
            start=settings.data_start_date,
            api_base=settings.massive_api_base,
            store_factory=lambda: object_store_factory(settings),
            massive_http_factory=lambda: massive_http_factory(settings),
            cboe_http_factory=lambda: cboe_http_factory(settings),
            sec_http_factory=lambda: sec_http_factory(settings),
            clock=clock_factory(),
            echo=typer.echo,
        )
    except Exception as e:  # last resort: never a traceback
        fail(f"erreur inattendue ({type(e).__name__}) : {e}")
    raise typer.Exit(code=0 if not report.failures else 1)


def _sessions_between(start: date, end: date) -> list[date]:
    import exchange_calendars as xcals

    margin = timedelta(days=14)
    cal = xcals.get_calendar(
        "XNYS", start=(start - margin).isoformat(), end=(end + margin).isoformat()
    )
    return [ts.date() for ts in cal.sessions_in_range(start.isoformat(), end.isoformat())]


@data_app.command("build-minute", cls=FrenchCommand)
@heavy("noam data build-minute")
def build_minute_cmd(
    start: str = typer.Option(..., "--from", help="Première séance AAAA-MM-JJ."),
    end: str = typer.Option(..., "--to", help="Dernière séance AAAA-MM-JJ."),
    workers: int | None = typer.Option(
        None, "--workers", min=1, help=f"Processus en parallèle (RAM !), {NOTE.format(d=3)}."
    ),
    force: bool = typer.Option(False, "--force", help="Refait aussi les partitions valides."),
) -> None:
    """Construit base/minute (séance normale, ouverture → clôture incluse) depuis raw/."""
    settings = _settings()
    workers = _workers(workers, 3, settings)
    layout = _layout(settings)
    start_date = _parse_date(start, "--from")
    end_date = _parse_date(end, "--to")
    assert start_date is not None and end_date is not None
    if end_date < start_date:
        fail("--to est avant --from.")
    clock = clock_factory()
    try:
        with run_logger("data_build_minute", layout.logs_dir, clock) as log:
            summary = build_minute(
                settings.data_root,
                _sessions_between(start_date, end_date),
                workers=workers,
                force=force,
                log=log,
            )
    except KeyboardInterrupt:
        fail("interrompu. Relance la même commande : les partitions valides seront sautées.", 130)
    raise typer.Exit(code=0 if summary.ok else 1)


@data_app.command("compare-daily", cls=FrenchCommand)
@heavy("noam data compare-daily")
def compare_daily_cmd(
    months: list[str] = typer.Option(
        ..., "--month", help="Mois AAAA-MM à comparer (répétable). base/minute doit exister."
    ),
) -> None:
    """Compare day_aggs Massive aux agrégats de la minute (séance, séance + 16:00, journée)."""
    import calendar

    import polars as pl

    from noam.data.base.daily_compare import build_comparison, render_report, xnys_sessions

    settings = _settings()
    layout = _layout(settings)
    periods: dict[str, list[date]] = {}
    for month in months:
        try:
            year, mon = (int(x) for x in month.split("-"))
        except ValueError:
            fail(f"--month doit être AAAA-MM, reçu {month!r}.")
        last = calendar.monthrange(year, mon)[1]
        periods[month] = xnys_sessions(date(year, mon, 1), date(year, mon, last))
    sessions = [s for ss in periods.values() for s in ss]
    clock = clock_factory()
    with run_logger("data_compare_daily", layout.logs_dir, clock) as log:
        log.info("Comparaison sur %d séances…", len(sessions))
        df = build_comparison(settings.data_root, sessions)
        text = render_report(df, periods)
    stamp = clock.now().astimezone().strftime("%Y%m%d_%H%M%S")
    path = layout.logs_dir / f"comparaison_daily_{stamp}.txt"
    path.write_text(text, encoding="utf-8")
    with pl.Config(tbl_width_chars=200):
        typer.echo("\n" + text + f"\n\nRapport enregistré : {path}")


@data_app.command("build-daily", cls=FrenchCommand)
@heavy("noam data build-daily")
def build_daily_cmd(
    from_year: int | None = typer.Option(
        None, "--from-year", help="Première année (défaut : année de data_start_date)."
    ),
    to_year: int | None = typer.Option(
        None, "--to-year", help="Dernière année (défaut : année en cours)."
    ),
    workers: int | None = typer.Option(
        None,
        "--workers",
        min=1,
        help=f"Processus en parallèle, une année chacun (RAM !), {NOTE.format(d=2)}.",
    ),
    force: bool = typer.Option(False, "--force", help="Refait aussi les années à jour."),
) -> None:
    """Construit base/daily_raw (une partition par année) depuis day_aggs et base/minute."""
    from noam.data.base.daily_raw import build_daily_raw
    from noam.data.base.report import render_base_report

    settings = _settings()
    workers = _workers(workers, 2, settings)
    layout = _layout(settings)
    clock = clock_factory()
    first = from_year if from_year is not None else settings.data_start_date.year
    last = to_year if to_year is not None else clock.now().year
    if last < first:
        fail("--to-year est avant --from-year.")
    try:
        with run_logger("data_build_daily", layout.logs_dir, clock) as log:
            results = build_daily_raw(
                settings.data_root,
                list(range(first, last + 1)),
                workers=workers,
                force=force,
                log=log,
            )
            report = render_base_report(settings.data_root)
            for line in report.splitlines():
                log.info("%s", line)
            log.info("Processus principal, %s", describe_peak_memory())
    except KeyboardInterrupt:
        fail("interrompu. Relance la même commande : les années à jour seront sautées.", 130)
    failed = any(r.status == "error" or r.missing for r in results)
    raise typer.Exit(code=1 if failed else 0)


@data_app.command("build-quality", cls=FrenchCommand)
@heavy("noam data build-quality")
def build_quality_cmd(
    from_year: int | None = typer.Option(
        None, "--from-year", help="Première année (défaut : année de data_start_date)."
    ),
    to_year: int | None = typer.Option(
        None, "--to-year", help="Dernière année (défaut : année en cours)."
    ),
    workers: int | None = typer.Option(
        None,
        "--workers",
        min=1,
        help=f"Processus en parallèle, une année chacun, {NOTE.format(d=3)}.",
    ),
    force: bool = typer.Option(False, "--force", help="Refait aussi les années à jour."),
) -> None:
    """Construit la table des corrections minute (bad ticks, incidents ; D63)."""
    from noam.data.base.quality import build_quality

    settings = _settings()
    workers = _workers(workers, 3, settings)
    layout = _layout(settings)
    clock = clock_factory()
    first = from_year if from_year is not None else settings.data_start_date.year
    last = to_year if to_year is not None else clock.now().year
    if last < first:
        fail("--to-year est avant --from-year.")
    try:
        with run_logger("data_build_quality", layout.logs_dir, clock) as log:
            results = build_quality(
                settings.data_root,
                list(range(first, last + 1)),
                workers=workers,
                force=force,
                log=log,
            )
            log.info("Processus principal, %s", describe_peak_memory())
    except KeyboardInterrupt:
        fail("interrompu. Relance la même commande : les années à jour seront sautées.", 130)
    raise typer.Exit(code=1 if any(r.status == "error" for r in results) else 0)


@data_app.command("build-reference", cls=FrenchCommand)
@heavy("noam data build-reference")
def build_reference_cmd(
    from_year: int | None = typer.Option(
        None, "--from-year", help="Première année (défaut : année de data_start_date)."
    ),
    to_year: int | None = typer.Option(
        None, "--to-year", help="Dernière année (défaut : année en cours)."
    ),
    exchanges: str = typer.Option(
        "XNYS,XNAS", "--exchanges", help="Places de l'univers (MAR-001), séparées par des virgules."
    ),
    include_when_issued: bool = typer.Option(
        False, "--include-when-issued", help="Garde les cotations when-issued (suffixe w)."
    ),
    split_jump_sessions: int = typer.Option(
        252,
        "--split-jump-sessions",
        help="Séances d'exclusion après une hausse de type split sans split validé.",
    ),
    force: bool = typer.Option(False, "--force", help="Refait tout même si rien n'a changé."),
) -> None:
    """Construit base/reference (instruments, cotations, splits, SIC, univers) et daily_adj."""
    from noam.data.reference.build import build_reference
    from noam.data.reference.report import (
        adjustment_consistency,
        manual_checks,
        render_build_report,
        render_checks,
        split_continuity,
    )

    settings = _settings()
    layout = _layout(settings)
    clock = clock_factory()
    first = from_year if from_year is not None else settings.data_start_date.year
    last = to_year if to_year is not None else clock.now().year
    if last < first:
        fail("--to-year est avant --from-year.")
    venues = tuple(v.strip().upper() for v in exchanges.split(",") if v.strip())
    try:
        with run_logger("data_build_reference", layout.logs_dir, clock) as log:
            result = build_reference(
                settings.data_root,
                list(range(first, last + 1)),
                exchanges=venues,
                include_when_issued=include_when_issued,
                split_jump_sessions=split_jump_sessions,
                force=force,
                log=log,
            )
            checks = manual_checks(settings.data_root) + split_continuity(settings.data_root)
            ratio_check, faults = adjustment_consistency(
                settings.data_root, list(range(first, last + 1))
            )
            checks.append(ratio_check)
            for row in faults.head(20).iter_rows(named=True):
                log.warning(
                    "Rapport ajusté/brut : %s %s %s (%s → %s)",
                    row["instrument_id"],
                    row["session"],
                    row["kind"],
                    row["prev_ratio"],
                    row["ratio"],
                )
            text = "" if result.skipped else render_build_report(result) + "\n\n"
            text += "Contrôles manuels et splits :\n" + render_checks(checks)
            for line in text.splitlines():
                log.info("%s", line)
            log.info("%s", describe_peak_memory())
    except KeyboardInterrupt:
        fail("interrompu. Relance la même commande.", 130)
    raise typer.Exit(code=0 if all(c.ok for c in checks) else 1)


@data_app.command("build-market", cls=FrenchCommand)
def build_market_cmd(
    from_year: int | None = typer.Option(
        None, "--from-year", help="Première année (défaut : année de data_start_date)."
    ),
    to_year: int | None = typer.Option(
        None, "--to-year", help="Dernière année (défaut : année en cours)."
    ),
) -> None:
    """Construit base/market (VIX CBOE, SPY, QQQ, IWM, ETF sectoriels) et contrôle les trous."""
    from noam.data.market.build import build_market, render_market_report

    settings = _settings()
    layout = _layout(settings)
    clock = clock_factory()
    first = from_year if from_year is not None else settings.data_start_date.year
    last = to_year if to_year is not None else clock.now().year
    if last < first:
        fail("--to-year est avant --from-year.")
    with run_logger("data_build_market", layout.logs_dir, clock) as log:
        try:
            result = build_market(settings.data_root, list(range(first, last + 1)), log=log)
        except FileNotFoundError as exc:
            fail(str(exc))
        for line in render_market_report(result).splitlines():
            log.info("%s", line)
    raise typer.Exit(code=0 if result.ok else 1)


@data_app.command("build-links", cls=FrenchCommand)
@heavy("noam data build-links")
def build_links_cmd() -> None:
    """Construit base/reference/instrument_ciks_v2.parquet : liens titre -> société corrigés
    par config/cik_links.yaml et bornés dans le temps (D85)."""
    from noam.data.reference.links import build_links, render_links_report

    settings = _settings()
    layout = _layout(settings)
    with run_logger("data_build_links", layout.logs_dir, clock_factory()) as log:
        try:
            result = build_links(settings.data_root)
        except (FileNotFoundError, ValueError) as exc:
            fail(str(exc))
        for line in render_links_report(result).splitlines():
            log.info("%s", line)


@data_app.command("build-earnings", cls=FrenchCommand)
@heavy("noam data build-earnings")
def build_earnings_cmd(
    from_year: int | None = typer.Option(
        None, "--from-year", help="Première année (défaut : année de data_start_date)."
    ),
    to_year: int | None = typer.Option(
        None, "--to-year", help="Dernière année (défaut : année en cours)."
    ),
) -> None:
    """Construit events/earnings_v2.parquet depuis les 8-K item 2.02 de SEC submissions (D31),
    avec les liens corrigés de D85."""
    from noam.data.events.earnings import build_earnings, render_earnings_report

    settings = _settings()
    layout = _layout(settings)
    clock = clock_factory()
    first = from_year if from_year is not None else settings.data_start_date.year
    last = to_year if to_year is not None else clock.now().year
    if last < first:
        fail("--to-year est avant --from-year.")
    with run_logger("data_build_earnings", layout.logs_dir, clock) as log:
        try:
            result = build_earnings(settings.data_root, list(range(first, last + 1)), log=log)
        except FileNotFoundError as exc:
            fail(str(exc))
        for line in render_earnings_report(result).splitlines():
            log.info("%s", line)
        log.info("%s", describe_peak_memory())


@data_app.command("build-shares", cls=FrenchCommand)
@heavy("noam data build-shares")
def build_shares_cmd() -> None:
    """Construit base/fundamentals/shares_outstanding_v2.parquet depuis SEC companyfacts
    (D69), avec le contrôle d'échelle et les liens corrigés de D85."""
    from noam.data.fundamentals.shares import build_shares, render_shares_report

    settings = _settings()
    layout = _layout(settings)
    with run_logger("data_build_shares", layout.logs_dir, clock_factory()) as log:
        try:
            result = build_shares(settings.data_root, log=log)
        except FileNotFoundError as exc:
            fail(str(exc))
        for line in render_shares_report(result).splitlines():
            log.info("%s", line)
        log.info("%s", describe_peak_memory())


@data_app.command("build-macro", cls=FrenchCommand)
def build_macro_cmd() -> None:
    """Valide config/macro_calendar.csv (FOMC, CPI, PCE, Jackson Hole) et le copie dans events/."""
    from noam.data.events.macro import MacroCalendarError, build_macro, render_macro_report

    settings = _settings()
    layout = _layout(settings)
    with run_logger("data_build_macro", layout.logs_dir, clock_factory()) as log:
        try:
            result = build_macro(settings.data_root, log=log)
        except (FileNotFoundError, MacroCalendarError) as exc:
            fail(str(exc))
        for line in render_macro_report(result).splitlines():
            log.info("%s", line)


@data_app.command("base-report", cls=FrenchCommand)
def base_report_cmd() -> None:
    """Rapport par année de base/minute et base/daily_raw (lecture seule)."""
    from noam.data.base.report import render_base_report

    settings = _settings()
    typer.echo(render_base_report(settings.data_root))
