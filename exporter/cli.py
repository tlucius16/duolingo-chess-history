"""Duolingo Chess bulk export.

    python exporter/cli.py update   # all of the below plus the analysis: run this after playing

    python exporter/cli.py export   # fetch every finished match into data/raw/
    python exporter/cli.py survey   # check the schema assumptions against the raw data
    python exporter/cli.py pgn      # write data/games.pgn
    python exporter/cli.py puzzles  # write data/puzzles/*.pgn (after the analysis)
    python exporter/cli.py page     # write data/chess.html, to practise and review (after the analysis)

Exit codes: 0 ok, 1 configuration/other error, 2 API rejected auth,
3 response schema differs from assumptions, 4 PGN conversion failed,
5 the analysis failed.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path

from duochess.client import ApiError, AuthError, DuolingoClient, RateLimiter
from duochess.export import run_export
from duochess.pgn import PgnBuildError, export_pgn
from duochess.page import write_page
from duochess.puzzles import LICHESS_THEMES, TITLES, PuzzleReport, collect_puzzles, write_puzzles
from duochess.schema import SchemaError
from duochess.settings import (
    DEFAULT_DATA_DIR,
    DEFAULT_DOTENV_PATH,
    DEFAULT_MAPPING_PATH,
    ConfigError,
    credentials_from_env,
    load_dotenv,
    load_mapping,
)
from duochess.store import RawStore, atomic_write_json
from duochess.survey import format_report, survey
from duochess.update import AnalysisError, analysed_games, analysis_is_current, run_analysis, summary

EXIT_OK, EXIT_ERROR, EXIT_AUTH, EXIT_SCHEMA, EXIT_PGN, EXIT_ANALYSIS = 0, 1, 2, 3, 4, 5


def cmd_export(args: argparse.Namespace) -> int:
    creds = credentials_from_env(user_id_override=args.user_id)
    print(f"User id from {creds.user_id_source}. Credentials are read from the environment only.")
    client = DuolingoClient(creds, rate_limiter=RateLimiter(args.min_interval))
    store = RawStore(args.data_dir)
    report = run_export(client, store, load_mapping(args.mapping), limit=args.limit, max_new=args.max_new)
    print(report.summary())
    print(f"Requests sent: {client.requests_sent}")
    return EXIT_OK


def cmd_survey(args: argparse.Namespace) -> int:
    report = survey(RawStore(args.data_dir), load_mapping(args.mapping))
    out = Path(args.data_dir) / "schema_report.json"
    atomic_write_json(out, report)
    print(format_report(report))
    print(f"\nFull report: {out}")
    return EXIT_OK


def cmd_pgn(args: argparse.Namespace) -> int:
    mapping = load_mapping(args.mapping)
    out = Path(args.out) if args.out else Path(args.data_dir) / "games.pgn"
    username = args.username or os.environ.get("DUOLINGO_USERNAME") or None
    report = export_pgn(RawStore(args.data_dir), mapping, out, username=username, allow_errors=args.allow_errors)
    print(f"Wrote {report.written} games to {out}")
    print("outcome values: " + ", ".join(f"{v} ({c})" for v, c in report.outcome_values.items()))
    if report.timestamp_fields:
        print("dates from: " + ", ".join(f"{f} ({c})" for f, c in report.timestamp_fields.items()))
    if report.without_date:
        print(f"{report.without_date} game(s) have no recognised timestamp (Date \"????.??.??\").")
    if not username:
        print("Your side is named \"?\": set DUOLINGO_USERNAME or pass --username.")
    if report.errors:
        print(f"Skipped {len(report.errors)} game(s) because of --allow-errors:")
        for mid, msg in report.errors[:25]:
            print(f"  - {mid}: {msg}")
    if not mapping.outcome_verified:
        print(
            "NOTE: the outcome->result mapping is not marked verified. Run `survey` and check it "
            "before trusting the Result tags."
        )
    return EXIT_OK


def find_engine(args: argparse.Namespace) -> str | None:
    if args.no_engine:
        return None
    engine = args.stockfish or os.environ.get("STOCKFISH_PATH") or shutil.which("stockfish")
    if not engine:
        raise ConfigError("Stockfish not found: set STOCKFISH_PATH, or use --no-engine to skip the puzzles that need it.")
    return engine


def print_puzzle_counts(report: PuzzleReport) -> None:
    print(f"Wrote {sum(report.counts.values())} puzzles:")
    for theme, count in report.counts.items():
        print(f"  {TITLES[theme]}: {count}")
    if "missed-capture" in report.counts:
        print(f"{report.captures_clear} of {report.captures_found} missed captures have one clear answer; "
              "the others are left out.")
    else:
        print(f"Skipped {report.captures_found} missed captures and any other puzzles that need Stockfish (--no-engine).")


def cmd_puzzles(args: argparse.Namespace) -> int:
    report = collect_puzzles(args.data_dir, engine=find_engine(args), per_game=args.per_game, themes=LICHESS_THEMES)
    write_puzzles(args.data_dir, report)
    print_puzzle_counts(report)
    for path in report.files:
        print(f"  {path}")
    return EXIT_OK


def cmd_page(args: argparse.Namespace) -> int:
    engine = find_engine(args)
    report = collect_puzzles(args.data_dir, engine=engine, per_game=args.per_game)
    path = write_page(args.data_dir, report, engine)
    print_puzzle_counts(report)
    print(f"Open this file in your browser: {path}")
    return EXIT_OK


def cmd_update(args: argparse.Namespace) -> int:
    engine = find_engine(args)              # fail before downloading, not after
    before = analysed_games(args.data_dir)
    if args.offline:
        print("== Download: skipped (--offline)")
    else:
        print("== Download")
        cmd_export(args)
    print("\n== PGN")
    cmd_pgn(args)
    print("\n== Analysis")
    if analysis_is_current(args.data_dir) and not args.force:
        print("Every game is analysed already (--force runs it anyway).")
    else:
        run_analysis(args.data_dir, stockfish=args.stockfish)
    print("\n== Puzzles and page")
    report = collect_puzzles(args.data_dir, engine=engine, per_game=args.per_game)
    write_puzzles(args.data_dir, report)
    path = write_page(args.data_dir, report, engine)
    print_puzzle_counts(report)
    print("\n== Since last time")
    print(summary(before, analysed_games(args.data_dir), report))
    print(f"\nPractise and review: {path}")
    return EXIT_OK


def positive_int(text: str) -> int:
    value = int(text)
    if value < 1:
        raise argparse.ArgumentTypeError("must be at least 1")
    return value


def add_puzzle_options(p: argparse.ArgumentParser) -> None:
    p.add_argument("--per-game", type=positive_int, default=1, help="most puzzles per game and theme (default: %(default)s)")
    p.add_argument("--stockfish", help="engine executable (default: STOCKFISH_PATH, else `stockfish` on PATH)")
    p.add_argument("--no-engine", action="store_true", help="skip the themes that need Stockfish (missed captures, blunders)")


def add_export_options(p: argparse.ArgumentParser) -> None:
    p.add_argument("--user-id", help="numeric user id (default: DUOLINGO_USER_ID or the JWT's sub claim)")
    p.add_argument("--limit", type=int, default=10000, help="matchesLimit for the list request (default: %(default)s)")
    p.add_argument("--max-new", type=int, default=None, help="fetch at most this many new matches (for a trial run)")
    p.add_argument("--min-interval", type=float, default=1.0, help="seconds between requests (default: %(default)s)")


def add_pgn_options(p: argparse.ArgumentParser) -> None:
    p.add_argument("--out", help="output file (default: <data-dir>/games.pgn)")
    p.add_argument("--username", help="your username for the White/Black tags (default: DUOLINGO_USERNAME)")
    p.add_argument("--allow-errors", action="store_true", help="skip games that fail instead of writing nothing")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="cli.py", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR, help="default: %(default)s")
    parser.add_argument("--mapping", type=Path, default=DEFAULT_MAPPING_PATH, help="default: %(default)s")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("update", help="download new games, analyse them and rebuild the PGN, puzzles and page")
    p.add_argument("--offline", action="store_true", help="skip the download and use the games on disk")
    p.add_argument("--force", action="store_true", help="run the analysis even when no game is new")
    p.add_argument("--stockfish", help="engine executable (default: STOCKFISH_PATH, else `stockfish` on PATH)")
    p.set_defaults(func=cmd_update, user_id=None, limit=10000, max_new=None, min_interval=1.0,
                   out=None, username=None, allow_errors=False, per_game=1, no_engine=False)

    p = sub.add_parser("export", help="fetch matches into data/raw/ (skips ones already saved)")
    add_export_options(p)
    p.set_defaults(func=cmd_export)

    p = sub.add_parser("survey", help="report keys/values in data/raw/ and check the outcome mapping")
    p.set_defaults(func=cmd_survey)

    p = sub.add_parser("pgn", help="write all saved matches to one PGN file")
    add_pgn_options(p)
    p.set_defaults(func=cmd_pgn)

    p = sub.add_parser("puzzles", help="write puzzles from your own missed chances (needs the analysis tables)")
    add_puzzle_options(p)
    p.set_defaults(func=cmd_puzzles)

    p = sub.add_parser("page", help="write data/chess.html, a local page to practise your puzzles and review your games")
    add_puzzle_options(p)
    p.set_defaults(func=cmd_page)
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        # Opponent names can contain characters the Windows console code page lacks.
        stream.reconfigure(errors="backslashreplace")
    args = build_parser().parse_args(argv)
    load_dotenv(DEFAULT_DOTENV_PATH)
    if getattr(args, "min_interval", 1.0) < 1.0:
        print("Refusing --min-interval below 1.0s (stay at ~1 request/s).", file=sys.stderr)
        return EXIT_ERROR
    try:
        return args.func(args)
    except AuthError as exc:
        print(f"STOP: {exc}\nRefresh DUOLINGO_JWT / DUOLINGO_COOKIE and check the user id.", file=sys.stderr)
        return EXIT_AUTH
    except SchemaError as exc:
        print(f"STOP: {exc}\nThe API response differs from what this exporter assumes; nothing was guessed.", file=sys.stderr)
        return EXIT_SCHEMA
    except PgnBuildError as exc:
        print(f"STOP: {exc}\nNo PGN written. Run `survey` to inspect the data, or use --allow-errors.", file=sys.stderr)
        return EXIT_PGN
    except AnalysisError as exc:
        print(f"STOP: {exc}. The puzzles and the page were not rebuilt.", file=sys.stderr)
        return EXIT_ANALYSIS
    except (ConfigError, ApiError, OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:
        print("\nInterrupted. Everything saved so far stays; rerun to resume.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
