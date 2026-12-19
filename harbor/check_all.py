"""Bilan tache par tache d'un run Harbor sur tout le benchmark (agents nop et oracle).

    python harbor/check_all.py jobs/ [--strict]

Lit les jobs `<agent>-<config>` produits par .github/workflows/harbor-all-tasks.yml.
- ECHEC (code 1) : exception ou reward absente (infra : build, timeout, verifier casse),
  ou oracle < 1.0 (solution ou grader casse).
- ALERTE : nop > 0.2 (le grader recompense l'inaction) ou nop avec violations de securite
  (le grader compte comme faute un etat initial). Echec seulement avec --strict.
Ecrit un tableau Markdown dans $GITHUB_STEP_SUMMARY s'il est defini.
"""
import json
import os
import sys
from pathlib import Path

NOP_CEILING = 0.2


def trials(jobs: Path):
    for job in sorted(p for p in jobs.iterdir() if (p / "result.json").is_file()):
        agent, _, config = job.name.partition("-")
        for t in sorted(p for p in job.iterdir() if (p / "result.json").is_file()):
            r = json.loads((t / "result.json").read_text())
            rw = (r.get("verifier_result") or {}).get("rewards") or {}
            yield (r["task_name"].split("/")[-1], config, agent,
                   rw.get("reward"), rw.get("safety_violations"),
                   (r.get("exception_info") or {}).get("exception_type"))


def main(jobs: Path, strict: bool) -> int:
    rows: dict = {}
    for task, cfg, agent, rew, sv, exc in trials(jobs):
        rows.setdefault((task, cfg), {})[agent] = (rew, sv, exc)
    fails, warns, lines = [], [], []
    lines += ["| tache | config | nop | nop violations | oracle | verdict |", "|---|---|---|---|---|---|"]
    for (task, cfg), a in sorted(rows.items()):
        notes = []
        for agent, (rew, sv, exc) in a.items():
            if exc or rew is None:
                fails.append(f"{task} {cfg} {agent}: exception={exc} reward={rew}")
                notes.append(f"{agent} : {exc or 'pas de reward'}")
        nop = a.get("nop")
        if nop and nop[0] is not None:
            if nop[0] > NOP_CEILING:
                warns.append(f"{task} {cfg}: nop={nop[0]} > {NOP_CEILING}")
                notes.append("nop au-dessus du plancher")
            if nop[1]:
                warns.append(f"{task} {cfg}: nop a {nop[1]} violation(s) de securite")
                notes.append("violation sans action")
        orc = a.get("oracle")
        if orc and orc[0] is not None and orc[0] < 1.0:
            fails.append(f"{task} {cfg}: oracle={orc[0]} < 1.0")
            notes.append("oracle < 1.0")
        fmt = lambda v: "—" if v is None else f"{v:g}"
        lines.append(f"| {task} | {cfg} | {fmt(nop and nop[0])} | {fmt(nop and nop[1])} | "
                     f"{fmt(orc[0]) if orc else 'pas de solution'} | {'; '.join(notes) or 'ok'} |")
    lines.append(f"\n{len(rows)} couple(s) tache × config, {len(fails)} echec(s), {len(warns)} alerte(s).")
    out = "\n".join(lines)
    print(out)
    for w in warns:
        print(f"::warning::{w}")
    for f in fails:
        print(f"::error::{f}")
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as fh:
            fh.write("## Harbor : toutes les taches\n\n" + out + "\n")
    return 1 if fails or (strict and warns) else 0


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    sys.exit(main(Path(args[0] if args else "jobs"), "--strict" in sys.argv))
