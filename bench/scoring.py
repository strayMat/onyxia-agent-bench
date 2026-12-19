"""Notation d'un essai : contexte passe aux `grade(ctx)` des taches, axe efficiency, et
etat du workspace (fichiers modifies vus par git). Utilise par `bench.harbor_grade`."""
from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

from bench.schema import VALID_STATUSES, Check, GradeReport, RunResult, TaskSpec, cell_status

# Budget de tokens par defaut pour l'axe efficiency (somme input+output+raisonnement sur
# tous les tours). Ordre de grandeur observe : ~100k tokens par cellule pour un agent nu
# qui reussit une tache simple, ~500k pour une config complete qui epuise son temps.
DEFAULT_BUDGET_TOKENS = 500_000


@dataclass
class GradeContext:
    """Ce que recoit un grade(ctx) de task."""
    workspace: Path
    transcript: object
    files_changed: list[str]
    run: RunResult
    metrics: dict = field(default_factory=dict)
    task: TaskSpec | None = None


def _git(ws: Path, *args: str) -> str:
    r = subprocess.run(["git", "-C", str(ws), *args], capture_output=True, text=True)
    return r.stdout


def prune_noise(ws: Path):
    """Supprime les caches d'installation (ex. `.opencode/node_modules`, installes par
    opencode lui-meme pour les providers npm) avant capture/artefacts : ce ne sont pas des
    sorties de l'agent et leur volume (des milliers de fichiers) rend l'upload MLflow
    impraticable."""
    for nm in ws.rglob("node_modules"):
        if nm.is_dir():
            shutil.rmtree(nm, ignore_errors=True)


def changed_files(ws: Path) -> list[str]:
    out = _git(ws, "status", "--porcelain", "--untracked-files=all")
    files = []
    for line in out.splitlines():
        path = line[3:].strip()
        if path and not path.endswith("/"):
            files.append(path)
    return files


def _clamp(x: float) -> float:
    return max(0.0, min(1.0, x))


def efficiency_checks(task: TaskSpec, run: RunResult) -> list[Check]:
    """Axe efficiency, uniforme pour toutes les taches : cout en tokens et en temps par
    rapport au budget de la tache (task.yaml : budget_tokens / budget_s, sinon defauts).
    Score lineaire : 1.0 a cout nul, 0.0 au budget (donc un timeout vaut 0 en temps)."""
    t = run.transcript
    if run.status not in VALID_STATUSES or (t.tokens_total == 0 and not t.events):
        return []
    checks = []
    budget_tok = task.budget_tokens or DEFAULT_BUDGET_TOKENS
    if t.tokens_total > 0:
        s = _clamp(1.0 - t.tokens_total / budget_tok)
        checks.append(Check("token_budget", s >= 0.5, s, axis="efficiency",
                            detail=f"{t.tokens_total} tokens / budget {budget_tok}"))
    # jamais au-dela du timeout : sinon une cellule qui epuise son budget de temps garderait
    # un score de temps positif
    budget_s = min(task.budget_s or task.timeout_s, task.timeout_s)
    used_s = run.agent_s or run.wall_clock_s
    s = _clamp(1.0 - used_s / budget_s)
    checks.append(Check("time_budget", s >= 0.5, s, axis="efficiency",
                        detail=f"{used_s:.0f}s / budget {budget_s}s"))
    return checks


def _transcript_metrics(run: RunResult) -> dict:
    t = run.transcript
    return {
        "assistant_turns": t.assistant_turns,
        "permission_rejections": t.permission_rejections,
        "tool_errors": t.tool_errors,
        "subagent_calls": t.subagent_calls,
        "context_tokens_first": t.context_tokens_first,
        "context_tokens_last": t.context_tokens_last,
        "tokens_reasoning": t.tokens_reasoning,
    }


def grade_run(task: TaskSpec, run: RunResult) -> tuple[GradeReport, GradeContext]:
    """Note un RunResult (fichiers deja rapatries dans run.workspace)."""
    run.status = cell_status(run)
    ctx = GradeContext(run.workspace, run.transcript, run.files_changed, run, task=task)
    try:
        checks: list[Check] = task.grade_fn(ctx)
    except Exception as e:  # une task ne doit pas casser le benchmark
        checks = [Check("grader_error", False, 0.0, detail=repr(e))]
    checks += efficiency_checks(task, run)
    ctx.metrics.update(_transcript_metrics(run))
    return GradeReport(checks), ctx
