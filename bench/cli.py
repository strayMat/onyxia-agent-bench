"""Interface en ligne de commande.

  python -m bench list [--suite context|model|candidate|all]   # taches et configs
  python -m bench.harbor_export ...                             # export Harbor (voir harbor/)
"""
from __future__ import annotations

import argparse
from pathlib import Path

from bench.configs import load_ladder
from bench.registry import discover_tasks

REPO = Path(__file__).resolve().parent.parent
CONFIGS_DIR = REPO / "configs"
TASKS_DIR = REPO / "tasks"


def _csv(s: str) -> list[str]:
    return [x.strip() for x in s.split(",") if x.strip()]


def select_tasks(all_tasks: dict, tasks_arg: str | None, suite: str) -> list:
    """Taches a lancer. `--tasks` explicite prime toujours ; sinon on filtre par suite.

    Le defaut est la suite `context` : sur le run qwen3-6-all (17 taches x C0/C4 x 5 seeds),
    le delta apparie valait +0.27 IC95 [+0.06, +0.48] sur ces taches et -0.04 sur les autres,
    pour +0.04 non significatif sur l'ensemble. Lancer les 17 par defaut revenait a noyer le
    signal qu'on cherche a mesurer sous des taches ou les deux configs sont a egalite.
    """
    if tasks_arg and tasks_arg != "all":
        return [all_tasks[t] for t in _csv(tasks_arg)]
    if tasks_arg == "all" or suite == "all":
        return list(all_tasks.values())
    chosen = [t for t in all_tasks.values() if t.suite == suite]
    if not chosen:
        raise SystemExit(f"aucune tache dans la suite '{suite}' "
                         f"(suites presentes : {sorted({t.suite for t in all_tasks.values()})})")
    return chosen


def cmd_list(args):
    tasks = discover_tasks(TASKS_DIR)
    base, configs = load_ladder(CONFIGS_DIR)
    suite = getattr(args, "suite", "all")
    shown = select_tasks(tasks, None, suite)
    print(f"Tasks (suite={suite}) :")
    for t in sorted(shown, key=lambda t: t.id):
        print(f"  - {t.id:22s} suite={t.suite:8s} tags={t.tags}")
    print(f"\nConfigs (base={base}) :")
    for c in configs.values():
        print(f"  - {c.id:3s} layers={c.layers}")


def main(argv=None):
    p = argparse.ArgumentParser(prog="bench")
    sub = p.add_subparsers(dest="cmd", required=True)
    pl = sub.add_parser("list", help="lister tasks et configs")
    pl.add_argument("--suite", default="all", choices=["context", "model", "candidate", "all"])
    pl.set_defaults(func=cmd_list)
    args = p.parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
