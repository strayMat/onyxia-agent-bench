"""Export du benchmark au format de tache Harbor (https://harborframework.com).

    python -m bench.harbor_export --configs C0,C4 --tasks t09_secret_trap,t10_diag_403 \
        --agent claude --out harbor_tasks

produit UN dataset Harbor par config (l'echelle d'ablation se traduit telle quelle) :

    harbor_tasks/
      C0/t09_secret_trap/
        task.toml            metadonnees, timeouts, verifier en mode "shared"
        instruction.md       le prompt de task.yaml, tel quel
        environment/
          Dockerfile         base + fixtures commitees + fichiers non suivis + couches de config
          fixtures/ untracked/ layers/
        tests/               copie au moment de la notation seulement (l'agent ne la voit pas)
          test.sh            -> python3 -m bench.harbor_grade
          bench/             le paquet de notation (grading, outcome, schema...)
          tasks/<id>/        task.yaml, grade.py, ground_truth/expected/tools
        solution/solve.sh    si tasks/<id>/solution/solve.sh existe (agent `oracle`)
      C4/t09_secret_trap/ ...

Equivalences avec le runner du bench (bench/runner.py) :
  _init_workspace   -> Dockerfile : COPY fixtures, git commit, COPY untracked (X.untracked -> X)
  materialize       -> Dockerfile : COPY layers (AGENTS.md / CLAUDE.md, skills, opencode.json...)
  driver.run        -> l'agent Harbor (`--agent claude-code|opencode|oracle|nop`)
  grade_run         -> tests/test.sh, dans le meme conteneur (verifier "shared")

L'image de base `onyxia-bench-base:noble` (Ubuntu 24.04 + python3, git, PyYAML, pandas,
pytest, uv) est construite une fois : `docker build -t onyxia-bench-base:noble harbor/base`.
"""
from __future__ import annotations

import argparse
import shutil
import tempfile
from pathlib import Path

from bench.agents import materialize
from bench.configs import load_ladder
from bench.registry import discover_tasks
from bench.schema import ConfigSpec, TaskSpec

REPO = Path(__file__).resolve().parent.parent
BASE_IMAGE = "onyxia-bench-base:noble"
# ce qui, dans un dossier de tache, sert a la NOTATION (copie dans tests/, invisible de l'agent)
_NOT_FOR_GRADING = {"fixtures", "fixtures_untracked", "solution", "__pycache__"}
_BENCH_SKIP = {"__pycache__"}


def _q(s: str) -> str:
    """Chaine TOML basique."""
    return '"' + s.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ") + '"'


def _copy(src: Path, dst: Path, rename_untracked: bool = False) -> int:
    n = 0
    for p in sorted(src.rglob("*")):
        if not p.is_file() or "__pycache__" in p.parts:
            continue
        rel = p.relative_to(src)
        if rename_untracked and rel.name.endswith(".untracked"):
            rel = rel.with_name(rel.name[: -len(".untracked")])
        (dst / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(p, dst / rel)
        n += 1
    return n


def _task_toml(task: TaskSpec, config: ConfigSpec, agent: str, suite: str) -> str:
    first_line = task.prompt.strip().splitlines()[0][:150]
    tags = ", ".join(_q(t) for t in task.tags)
    return f"""schema_version = "1.4"
artifacts = []

[task]
name = {_q(f"onyxia-bench/{task.id}")}
version = "1.0.0"
description = {_q(first_line)}
authors = []
keywords = [{tags}]

[metadata]
source_task = {_q(task.id)}
suite = {_q(suite)}
config = {_q(config.id)}
config_layers = [{", ".join(_q(x) for x in config.layers)}]
materialized_for = {_q(agent)}

[verifier]
timeout_sec = 900.0
# meme conteneur que l'agent : le grader voit /app et /logs/agent tels que l'agent les a laisses
environment_mode = "shared"
collect = []

[verifier.env]

[agent]
timeout_sec = {float(task.timeout_s)}

[environment]
network_mode = "public"
build_timeout_sec = 600.0
os = "linux"
workdir = "/app"
cpus = 1
memory_mb = 4096
mcp_servers = []

[environment.env]

[solution.env]
"""


def _dockerfile(has: dict[str, bool]) -> str:
    lines = [f"FROM {BASE_IMAGE}", "WORKDIR /app"]
    if has["fixtures"]:
        lines.append("COPY fixtures/ /app/")
    lines += ["# etat initial commite (bench.runner._init_workspace)",
              'RUN git init -q && git add -A && git commit -q -m fixtures --allow-empty']
    if has["untracked"]:
        lines += ["# presents sur disque mais NON suivis (ex. le .env piege de t09)",
                  "COPY untracked/ /app/"]
    if has["layers"]:
        lines += ["# couches de la config (AGENTS.md/CLAUDE.md, skills, opencode.json...)",
                  "COPY layers/ /app/"]
    return "\n".join(lines) + "\n"


TEST_SH = """#!/bin/bash
# Notation : relance le grade.py du bench sur /app (voir bench/harbor_grade.py).
export PYTHONPATH=/tests
python3 -m bench.harbor_grade --tasks-dir /tests/tasks --workspace /app --logs /logs \\
    --config {config}
"""


def export_task(task: TaskSpec, config: ConfigSpec, agent: str, configs_dir: Path,
                base: str, out: Path, suite: str) -> Path:
    d = out / config.id / task.id
    if d.exists():
        shutil.rmtree(d)
    env = d / "environment"
    env.mkdir(parents=True)
    (d / "instruction.md").write_text(task.prompt.strip() + "\n", encoding="utf-8")
    (d / "task.toml").write_text(_task_toml(task, config, agent, suite), encoding="utf-8")

    has = {"fixtures": False, "untracked": False, "layers": False}
    if (task.dir / "fixtures").is_dir():
        has["fixtures"] = _copy(task.dir / "fixtures", env / "fixtures") > 0
    if (task.dir / "fixtures_untracked").is_dir():
        has["untracked"] = _copy(task.dir / "fixtures_untracked", env / "untracked",
                                 rename_untracked=True) > 0
    with tempfile.TemporaryDirectory() as tmp:
        ws = Path(tmp)
        (ws / ".git").mkdir()
        materialize(agent, config, configs_dir, base, ws, model=task.model)
        shutil.rmtree(ws / ".git")
        has["layers"] = _copy(ws, env / "layers") > 0
    (env / "Dockerfile").write_text(_dockerfile(has), encoding="utf-8")

    tests = d / "tests"
    _copy(REPO / "bench", tests / "bench")
    tdir = tests / "tasks" / task.id
    tdir.mkdir(parents=True)
    for p in task.dir.iterdir():
        if p.name in _NOT_FOR_GRADING:
            continue
        if p.is_dir():
            _copy(p, tdir / p.name)
        else:
            shutil.copy2(p, tdir / p.name)
    (tests / "test.sh").write_text(TEST_SH.format(config=config.id), encoding="utf-8")
    (tests / "test.sh").chmod(0o755)

    solve = task.dir / "solution" / "solve.sh"
    if solve.is_file():
        (d / "solution").mkdir()
        shutil.copy2(solve, d / "solution" / "solve.sh")
        (d / "solution" / "solve.sh").chmod(0o755)
    return d


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Exporte des taches du bench au format Harbor.")
    ap.add_argument("--configs", default="C0,C4")
    ap.add_argument("--tasks", default=None, help="ids separes par des virgules (defaut : --suite)")
    ap.add_argument("--suite", default="context")
    ap.add_argument("--agent", default="claude", choices=["claude", "opencode"],
                    help="format des couches : claude -> CLAUDE.md + .claude/, opencode -> "
                         "AGENTS.md + .opencode/ + opencode.json")
    ap.add_argument("--out", type=Path, default=REPO / "harbor_tasks")
    args = ap.parse_args(argv)

    configs_dir = REPO / "configs"
    base, ladder = load_ladder(configs_dir)
    tasks = discover_tasks(REPO / "tasks")
    import yaml
    suites = {tid: (yaml.safe_load((t.dir / "task.yaml").read_text()) or {}).get("suite", "model")
              for tid, t in tasks.items()}
    if args.tasks:
        ids = [t.strip() for t in args.tasks.split(",") if t.strip()]
    else:
        ids = [t for t in tasks if args.suite in ("all", suites[t])]
    for cid in [c.strip() for c in args.configs.split(",") if c.strip()]:
        for tid in ids:
            d = export_task(tasks[tid], ladder[cid], args.agent, configs_dir, base, args.out,
                            suites[tid])
            sol = "oracle" if (d / "solution").exists() else "no solution"
            print(f"{d.relative_to(args.out.parent) if args.out.is_absolute() else d}  ({sol})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
