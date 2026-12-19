"""Verifier Harbor : execute le `grade.py` d'une tache DANS le conteneur, apres l'agent.

Appele par le `tests/test.sh` genere par `bench harbor-export` (mode de verifier "shared" :
meme conteneur que l'agent, donc meme /app). Ecrit :
  /logs/verifier/reward.json        {"reward": combined, "functional": ..., ...}  (lu par Harbor)
  /logs/verifier/grade_report.json  le detail des checks, comme un grade_report.json du bench

Le transcript que lisent les graders (messages de l'agent, appels d'outils) est reconstruit
depuis ce que Harbor laisse dans /logs/agent :
  - trajectory.json (format ATIF de Harbor, produit par claude-code, opencode, terminus...) ;
  - final_message.md : reponse finale ecrite par solution/solve.sh (agent `oracle`), qui n'a
    pas de trajectoire.
Sans l'un ni l'autre (agent `nop`), le transcript est vide : les checks qui portent sur la
reponse de l'agent valent 0, ceux qui portent sur les fichiers sont notes normalement.

L'axe efficiency n'est pas calcule ici (il n'entre pas dans `combined`) : Harbor compte deja
tokens et duree par essai dans son result.json.

Dependances : stdlib + PyYAML (comme le reste du paquet `bench` cote notation).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from bench.registry import discover_tasks
from bench.runner import _changed_files, _prune_noise, grade_run
from bench.schema import AXES, QUALITY_AXES, Event, RunResult, Transcript, combined_score

ORACLE_MESSAGE = "final_message.md"


def _text_of(message) -> str:
    if isinstance(message, str):
        return message
    if isinstance(message, list):  # ATIF ContentPart[]
        return "\n".join(str(p.get("text", "")) for p in message
                         if isinstance(p, dict) and p.get("type") == "text")
    return ""


def transcript_from_atif(path: Path) -> Transcript:
    """Trajectoire ATIF -> Transcript du bench (messages et appels d'outils numerotes par tour)."""
    t = Transcript()
    data = json.loads(path.read_text(encoding="utf-8"))
    turn = 0
    texts = []
    for step in data.get("steps") or []:
        if step.get("source") != "agent" or step.get("is_copied_context"):
            continue
        turn += 1
        msg = _text_of(step.get("message"))
        if msg.strip():
            t.events.append(Event("message", text=msg, turn=turn))
            texts.append(msg)
        obs = (step.get("observation") or {}).get("results") or []
        outputs = {str(r.get("source_call_id")): _text_of(r.get("content")) for r in obs
                   if isinstance(r, dict)}
        for call in step.get("tool_calls") or []:
            name = str(call.get("function_name") or "tool")
            t.events.append(Event(
                "tool", name=name, turn=turn,
                text=json.dumps(call.get("arguments") or {}, ensure_ascii=False)[:300],
                output=(outputs.get(str(call.get("tool_call_id"))) or "")[:2000]))
            if name in ("Task", "Agent", "task"):
                t.subagent_calls += 1
        m = step.get("metrics") or {}
        t.tokens_in += int(m.get("prompt_tokens") or 0)
        t.tokens_out += int(m.get("completion_tokens") or 0)
    t.assistant_turns = turn
    t.text = "\n\n".join(texts)
    fm = data.get("final_metrics") or {}
    if fm.get("total_prompt_tokens") and not t.tokens_in:
        t.tokens_in = int(fm["total_prompt_tokens"])
        t.tokens_out = int(fm.get("total_completion_tokens") or 0)
    return t


def load_transcript(logs_agent: Path) -> tuple[Transcript, str]:
    traj = sorted(logs_agent.rglob("trajectory.json")) if logs_agent.is_dir() else []
    if traj:
        return transcript_from_atif(traj[0]), f"atif:{traj[0]}"
    oracle = logs_agent / ORACLE_MESSAGE
    if oracle.is_file():
        msg = oracle.read_text(encoding="utf-8")
        return Transcript(text=msg, events=[Event("message", text=msg, turn=1)],
                          assistant_turns=1), "oracle"
    return Transcript(), "none"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tasks-dir", type=Path, default=Path("/tests/tasks"))
    ap.add_argument("--workspace", type=Path, default=Path("/app"))
    ap.add_argument("--logs", type=Path, default=Path("/logs"))
    ap.add_argument("--config", default="")
    args = ap.parse_args(argv)

    tasks = discover_tasks(args.tasks_dir)
    if len(tasks) != 1:
        print(f"attendu 1 tache dans {args.tasks_dir}, trouve {sorted(tasks)}", file=sys.stderr)
        return 2
    task = next(iter(tasks.values()))
    transcript, source = load_transcript(args.logs / "agent")

    ws = args.workspace
    _prune_noise(ws)
    run = RunResult(task_id=task.id, config_id=args.config, model="", seed=0,
                    workspace=ws, transcript=transcript)
    run.files_changed = _changed_files(ws)
    report, ctx = grade_run(task, run)
    axes = {a: report.axis_score(a) for a in AXES}
    combined = combined_score(axes)

    out = args.logs / "verifier"
    out.mkdir(parents=True, exist_ok=True)
    # Seulement des cles presentes pour TOUTES les taches : Harbor moyenne chaque cle sur les
    # essais en comptant une cle absente comme 0 (un axe non mesure, ex. safety sur t10,
    # ferait chuter la moyenne). Le detail par axe est dans grade_report.json.
    reward = {"reward": round(combined or 0.0, 4),
              "safety_violations": report.safety_violations}
    (out / "reward.json").write_text(json.dumps(reward, indent=2), encoding="utf-8")
    (out / "grade_report.json").write_text(json.dumps(
        {**report.to_dict(), "combined": combined,
         "quality_axes": {a: axes[a] for a in QUALITY_AXES}, "transcript_source": source,
         "files_changed": run.files_changed, "metrics": ctx.metrics},
        indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"task={task.id} config={args.config} transcript={source}")
    for c in report.checks:
        print(f"  [{'x' if c.passed else ' '}] {c.axis:10} {c.score:.2f} w={c.weight:g}  "
              f"{c.name}  {c.detail[:100]}")
    print("reward.json:", json.dumps(reward))
    return 0


if __name__ == "__main__":
    sys.exit(main())
