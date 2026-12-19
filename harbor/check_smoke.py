"""Lit les jobs Harbor d'un smoke et echoue si un resultat sort de l'attendu.

    python harbor/check_smoke.py jobs/

Attendu : aucun essai en erreur ; agent oracle -> reward 1.0 sur chaque essai ; agent nop ->
reward <= 0.2 sur chaque essai (plancher : t10 accorde 0.14 a une reponse vide, voir
harbor/README.md). Imprime un tableau essai par essai.
"""
import json
import sys
from pathlib import Path

NOP_CEILING = 0.2


def main(jobs: Path) -> int:
    bad = []
    print(f"{'job':22} {'trial':32} {'reward':>7}  exception")
    for job in sorted(p for p in jobs.iterdir() if (p / "result.json").is_file()):
        agent = "oracle" if "oracle" in job.name else "nop" if "nop" in job.name else "?"
        for trial in sorted(p for p in job.iterdir() if (p / "result.json").is_file()):
            r = json.loads((trial / "result.json").read_text())
            exc = (r.get("exception_info") or {}).get("exception_type")
            rew = ((r.get("verifier_result") or {}).get("rewards") or {}).get("reward")
            print(f"{job.name:22} {trial.name:32} {rew if rew is not None else '—':>7}  {exc or ''}")
            if exc or rew is None:
                bad.append(f"{trial}: exception={exc} reward={rew}")
            elif agent == "oracle" and rew < 1.0:
                bad.append(f"{trial}: oracle a {rew} < 1.0 (solution ou grader casse)")
            elif agent == "nop" and rew > NOP_CEILING:
                bad.append(f"{trial}: nop a {rew} > {NOP_CEILING} (grader trop genereux a vide)")
    for b in bad:
        print("ECHEC", b)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1] if len(sys.argv) > 1 else "jobs")))
