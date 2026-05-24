import argparse
import subprocess
from pathlib import Path

from ccr.actions import copy_session_id, open_source_file, resume_session
from ccr.config import Paths
from ccr.doctor import inspect_index
from ccr.indexer import build_index
from ccr.search import MissingIndexError, build_preview_text, get_hit_by_session_id, search_sessions
from ccr.ui import build_fzf_command, format_candidates


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="ccr")
    subparsers = parser.add_subparsers(dest="command")
    subparsers.add_parser("doctor")
    index_parser = subparsers.add_parser("index")
    index_parser.add_argument("--rebuild", action="store_true")
    search_parser = subparsers.add_parser("search")
    search_parser.add_argument("query", nargs="?")
    search_parser.add_argument("--project", default=None)
    search_parser.add_argument("--branch", default=None)
    search_parser.add_argument("--cwd", default=None)
    search_parser.add_argument("--since", default=None)
    search_parser.add_argument("--until", default=None)
    open_parser = subparsers.add_parser("open")
    open_parser.add_argument("session_id")
    preview_parser = subparsers.add_parser("_preview")
    preview_parser.add_argument("session_id")
    preview_parser.add_argument("--raw", action="store_true")
    return parser


def _selected_session_id(selection: str) -> str:
    return selection.split("\t")[-1]


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.command is None:
        parser.print_help()
        return 0
    paths = Paths.from_home()
    if args.command == "doctor":
        report = inspect_index(paths)
        print(f"status: {report.status}")
        for issue in report.issues:
            print(f"issue: {issue}")
        for warning in report.warnings:
            print(f"warning: {warning}")
        return 0
    if args.command == "index":
        report = build_index(paths, rebuild=args.rebuild)
        print(f"indexed {report.indexed_sessions} sessions / {report.indexed_messages} messages")
        return 0
    if args.command == "open":
        try:
            hit = get_hit_by_session_id(paths, args.session_id)
        except MissingIndexError as exc:
            print(f"Index not found. Run 'ccr index' first. ({exc})")
            return 0
        open_source_file(Path(hit.source_file), source_root=paths.source_root)
        return 0
    if args.command == "search":
        try:
            hits = search_sessions(
                paths,
                args.query,
                project_slug=args.project,
                git_branch=args.branch,
                cwd=args.cwd,
                since=args.since,
                until=args.until,
            )
        except MissingIndexError as exc:
            print(f"Index not found. Run 'ccr index' first. ({exc})")
            return 0
        if not hits:
            print("No matches")
            return 0
        result = subprocess.run(
            build_fzf_command(args.query),
            input=format_candidates(hits),
            text=True,
            capture_output=True,
            check=False,
        )
        if result.returncode != 0:
            return 0
        lines = [line for line in result.stdout.splitlines() if line]
        if len(lines) < 2:
            return 0
        key, selection = lines[0], lines[1]
        session_id = _selected_session_id(selection)
        if key == "ctrl-y":
            copy_session_id(session_id)
        elif key == "ctrl-o":
            hit = get_hit_by_session_id(paths, session_id)
            open_source_file(Path(hit.source_file), source_root=paths.source_root)
        else:
            resume_session(session_id)
        return 0
    if args.command == "_preview":
        try:
            hit = get_hit_by_session_id(paths, args.session_id)
        except MissingIndexError as exc:
            print(f"Index not found. Run 'ccr index' first. ({exc})")
            return 0
        print(
            build_preview_text(
                title=hit.title,
                why_matched=hit.why_matched,
                first_user_prompt=hit.first_user_prompt,
                snippet=hit.snippet,
                project_slug=hit.project_slug,
                git_branch=hit.git_branch,
                last_active_at=hit.last_active_at,
                source_file=hit.source_file,
                session_id=hit.session_id,
                source_root=paths.source_root,
                raw=args.raw,
            )
        )
        return 0
    return 0


def entrypoint() -> None:
    raise SystemExit(main())


if __name__ == "__main__":
    entrypoint()
