"""Rapport d'ablation : apport de chaque composant (couche, morceau de guardrails, skill), global
et PAR TACHE, a partir d'un ou plusieurs `summary.json`.

    python scripts/ablation_report.py runs/abl-phase1/summary.json runs/abl-skills/summary.json \
        --out runs/abl-report.md

Les sources sont fusionnees par (tache, config, seed) (la plus tardive gagne), comme
scripts/merge_runs.py. Toutes les differences sont APPARIEES par (tache, seed) sur les cellules
valides, avec IC95 bootstrap ; `*` = IC95 qui exclut 0.

Lecture des configs (voir configs/ladder.yaml) :
  apport marginal de X (leave-one-out)  = REF - <REF>_no_X   (C4_no_*, C4_noskill_*, C3 = C4 sans guardrails)
  apport isole de X (ajout seul)         = C1_skill_X - C1, C0_X - C0
"""
from __future__ import annotations

import argparse
import random
import statistics
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
sys.path.insert(0, str(REPO / "scripts"))

from merge_runs import merge, parse_source

VALID = {"ok", "timeout"}


def _ci(vals: list[float], n_boot: int = 2000, seed: int = 0):
    vals = [v for v in vals if v is not None]
    if not vals:
        return None
    m = statistics.fmean(vals)
    if len(vals) < 2:
        return m, None, None, len(vals)
    rng = random.Random(seed)
    bs = sorted(statistics.fmean(rng.choices(vals, k=len(vals))) for _ in range(n_boot))
    return m, bs[int(0.025 * n_boot)], bs[int(0.975 * n_boot)], len(vals)


def _fmt(ci, signed=True) -> str:
    if ci is None:
        return "—"
    m, lo, hi, n = ci
    s = f"{m:+.2f}" if signed else f"{m:.2f}"
    if lo is None:
        return f"{s} (n={n})"
    star = "*" if signed and (lo > 0 or hi < 0) else ""
    return f"{s}{star} [{lo:+.2f},{hi:+.2f}]" if signed else f"{s} [{lo:.2f},{hi:.2f}]"


class Cells:
    def __init__(self, records: list[dict]):
        self.valid = [r for r in records if r.get("status", "ok") in VALID
                      and (r.get("axis_scores") or {}).get("combined") is not None]
        self.by = {(r["config"], r["task"], r["seed"]): r for r in self.valid}
        self.configs = list(dict.fromkeys(r["config"] for r in records))
        self.tasks = sorted({r["task"] for r in records})

    def score(self, cfg, task=None):
        return [r["axis_scores"]["combined"] for r in self.valid
                if r["config"] == cfg and (task is None or r["task"] == task)]

    def paired(self, hi: str, lo: str, task: str | None = None) -> list[float]:
        out = []
        for (c, t, s), r in self.by.items():
            if c == hi and (task is None or t == task) and (lo, t, s) in self.by:
                out.append(r["axis_scores"]["combined"] - self.by[(lo, t, s)]["axis_scores"]["combined"])
        return out

    def mean_of(self, cfg, key):
        xs = [r.get(key) or 0 for r in self.valid if r["config"] == cfg]
        return statistics.fmean(xs) if xs else None

    def usage_rate(self, cfg, task, skill):
        cells = [r for r in self.valid if r["config"] == cfg and r["task"] == task
                 and "skills_used" in r]
        if not cells:
            return None
        return sum(1 for r in cells if skill in r["skills_used"]) / len(cells)


def components(cells: Cells, ref: str, base: str) -> list[tuple[str, str, str]]:
    """(libelle, config 'avec', config 'sans') pour chaque comparaison disponible."""
    have = set(cells.configs)
    out = []
    if ref in have and "C3" in have and ref == "C4":
        out.append(("guardrails (bloc entier)", ref, "C3"))
    for c in cells.configs:
        if c.startswith(ref + "_no_") and c in have:
            out.append((c[len(ref) + 4:], ref, c))
    for c in cells.configs:
        if c.startswith(ref + "_noskill_"):
            out.append(("skill " + c[len(ref) + 9:], ref, c))
    return out


def isolated(cells: Cells, base: str) -> list[tuple[str, str, str]]:
    have = set(cells.configs)
    out = []
    for c in cells.configs:
        if c.startswith("C1_skill_") and "C1" in have:
            out.append(("skill " + c[9:] + " (sur C1)", c, "C1"))
        elif c.startswith(base + "_") and not c.startswith(base + "_no") and base in have:
            out.append((c[len(base) + 1:] + f" (sur {base})", c, base))
    for a, b in (("C1", "C0"), ("C2", "C1"), ("C3", "C2"), ("C4", "C3")):
        if a in have and b in have:
            out.append((f"{a} vs {b} (echelle)", a, b))
    return out


def render(cells: Cells, ref: str, base: str) -> str:
    L = ["# Rapport d'ablation\n", (f"Reference complete : `{ref}` · base nue : `{base}` · "
          f"{len(cells.valid)} cellules valides · taches : {', '.join(cells.tasks)}\n"),
         "Differences appariees par (tache, seed), score `combined` ; `*` = IC95 excluant 0.\n"]
    base_tok = cells.mean_of(base, "tokens_total") or None

    L += ["## Configs\n", f"| config | n | combined | Δ vs {base} | Δ vs {ref} | tokens (×{base}) | temps agent (s) |",
          "|---|---|---|---|---|---|---|"]
    for c in cells.configs:
        sc = cells.score(c)
        if not sc:
            continue
        tok = cells.mean_of(c, "tokens_total")
        ratio = f"{tok / base_tok:.1f}×" if base_tok and tok else "—"
        L.append(f"| `{c}` | {len(sc)} | {_fmt(_ci(sc), signed=False)} | "
                 f"{_fmt(_ci(cells.paired(c, base))) if c != base else '—'} | "
                 f"{_fmt(_ci(cells.paired(c, ref))) if c != ref else '—'} | {ratio} | "
                 f"{cells.mean_of(c, 'agent_s') or 0:.0f} |")

    def table(title, comps, note):
        if not comps:
            return
        L.extend([f"\n## {title}\n", note + "\n",
                  "| composant | global | " + " | ".join(cells.tasks) + " |",
                  "|---|---|" + "---|" * len(cells.tasks)])
        for label, hi, lo in comps:
            row = [_fmt(_ci(cells.paired(hi, lo)))]
            for t in cells.tasks:
                ci = _ci(cells.paired(hi, lo, t))
                row.append("—" if ci is None else f"{ci[0]:+.2f}" + ("*" if ci[1] is not None and (ci[1] > 0 or ci[2] < 0) else ""))
            L.append(f"| {label} | " + " | ".join(row) + " |")

    table("Apport marginal (leave-one-out)", components(cells, ref, base),
          f"`{ref}` − (`{ref}` sans le composant). Positif = le retirer fait perdre ; ~0 = redondant "
          "avec le reste de la config (ce qui ne veut pas dire inutile seul, voir la table suivante).")
    table("Apport isole (ajout seul)", isolated(cells, base),
          "Config avec le seul composant − config sans. Un composant isole utile mais marginal nul "
          "est redondant avec un autre (souvent AGENTS.md, qui resume deja plusieurs skills).")

    # Matrice d'usage des skills : quelle part des cellules REF a ouvert chaque skill, par tache
    skills = sorted({s for r in cells.valid if r["config"] == ref for s in r.get("skills_used", {})})
    if skills:
        L += ["\n## Skills consultees par la config complete\n",
              (f"Part des cellules `{ref}` ou l'agent a ouvert la skill (outil skill ou lecture "
               "d'un fichier de la skill). Une skill jamais ouverte sur une tache ne peut y agir "
               "par son contenu : inutile de payer son run d'ablation sur cette tache.\n"),
              "| skill | " + " | ".join(cells.tasks) + " |", "|---|" + "---|" * len(cells.tasks)]
        for s in skills:
            row = []
            for t in cells.tasks:
                u = cells.usage_rate(ref, t, s)
                row.append("—" if u is None else f"{u:.0%}")
            L.append(f"| {s} | " + " | ".join(row) + " |")
    elif any("skills_used" in r for r in cells.valid if r["config"] == ref):
        L.append(f"\n_(aucune skill ouverte par `{ref}` sur ces cellules)_")
    else:
        L.append("\n_(pas de champ `skills_used` dans ces runs : relancer avec le harnais a jour pour "
                 "la matrice d'usage des skills)_")
    return "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("sources", nargs="+", help="summary.json[:tache1,tache2]")
    ap.add_argument("--ref", default="C4")
    ap.add_argument("--base", default="C0")
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)
    records, _meta, notes = merge([parse_source(s) for s in args.sources])
    for n in notes:
        print(n, file=sys.stderr)
    md = render(Cells(records), args.ref, args.base)
    if args.out:
        Path(args.out).write_text(md, encoding="utf-8")
        print(f"-> {args.out}")
    else:
        print(md)


if __name__ == "__main__":
    main()
