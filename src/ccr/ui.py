import shlex
import sys

from ccr.models import SearchHit


def _cell(value: str | None) -> str:
    return (value or "").replace("\t", " ").replace("\n", " ")


def format_candidates(hits: list[SearchHit]) -> str:
    return "\n".join(
        "\t".join(
            [
                _cell(hit.last_active_at),
                _cell(hit.project_slug),
                _cell(hit.git_branch or "-"),
                _cell(hit.title),
                _cell(hit.session_id),
            ]
        )
        for hit in hits
    )


def build_fzf_command(query: str | None) -> list[str]:
    python = shlex.quote(sys.executable)
    state_file = '${TMPDIR:-/tmp}/ccr-fzf-preview-$PPID.raw'
    preview = f"{python} -m ccr.cli _preview {{5}} $(cat {state_file} 2>/dev/null)"
    command = [
        "fzf",
        "--ansi",
        "--delimiter=\t",
        "--with-nth=1,2,3,4",
        "--preview-window=right:50%:wrap",
        f"--preview={preview}",
        "--expect=enter,ctrl-y,ctrl-o",
        (
            "--bind=ctrl-t:execute-silent("
            f"if test -f {state_file}; then rm -f {state_file}; "
            f"else printf -- '--raw' > {state_file}; fi"
            ")+refresh-preview"
        ),
        "--bind=ctrl-r:refresh-preview",
    ]
    if query:
        command.append(f"--query={query}")
    return command
