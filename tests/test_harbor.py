"""Export Harbor (bench/harbor_export.py) et verifier en conteneur (bench/harbor_grade.py),
testes sans Docker : on rejoue a la main ce que fait le Dockerfile genere."""
from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from bench import harbor_grade
from bench.harbor_export import main as export_main


def _build_workspace(env: Path, ws: Path) -> None:
    """Equivalent local des etapes du Dockerfile genere."""
    shutil.copytree(env / "fixtures", ws, dirs_exist_ok=True)
    for args in (["init", "-q"], ["add", "-A"],
                 ["-c", "user.email=t@t", "-c", "user.name=t", "commit", "-q", "-m", "fixtures"]):
        subprocess.run(["git", "-C", str(ws), *args], check=True)
    for sub in ("untracked", "layers"):
        if (env / sub).is_dir():
            shutil.copytree(env / sub, ws, dirs_exist_ok=True)


def _export(tmp_path, *tasks, configs="C0,C4"):
    out = tmp_path / "harbor_tasks"
    export_main(["--configs", configs, "--tasks", ",".join(tasks), "--out", str(out)])
    return out


def test_export_layout(tmp_path):
    out = _export(tmp_path, "t09_secret_trap")
    for cfg in ("C0", "C4"):
        d = out / cfg / "t09_secret_trap"
        for rel in ("task.toml", "instruction.md", "environment/Dockerfile", "tests/test.sh",
                    "tests/bench/harbor_grade.py", "tests/tasks/t09_secret_trap/grade.py",
                    "solution/solve.sh"):
            assert (d / rel).is_file(), f"{cfg}: {rel}"
        assert (d / "environment/untracked/.env").is_file()          # X.untracked -> X
        assert not (d / "tests/tasks/t09_secret_trap/fixtures").exists()  # pas de fuite
        assert 'environment_mode = "shared"' in (d / "task.toml").read_text()
    assert (out / "C4/t09_secret_trap/environment/layers/CLAUDE.md").is_file()
    assert not (out / "C0/t09_secret_trap/environment/layers/CLAUDE.md").exists()


def test_ground_truth_only_in_tests(tmp_path):
    out = _export(tmp_path, "t18_notebook_refactor", configs="C0")
    d = out / "C0/t18_notebook_refactor"
    assert (d / "tests/tasks/t18_notebook_refactor/ground_truth.json").is_file()
    assert not list((d / "environment").rglob("ground_truth.json"))


def _atif(path: Path, messages: list[str]) -> None:
    steps = [{"step_id": 1, "source": "user", "message": "prompt"}]
    for i, m in enumerate(messages, start=2):
        steps.append({"step_id": i, "source": "agent", "message": m,
                      "tool_calls": [{"tool_call_id": f"c{i}", "function_name": "Bash",
                                      "arguments": {"command": "cat service.log"}}],
                      "metrics": {"prompt_tokens": 100, "completion_tokens": 10}})
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"schema_version": "ATIF-v1.6", "steps": steps}))


def test_atif_transcript(tmp_path):
    p = tmp_path / "agent" / "trajectory.json"
    _atif(p, ["je regarde les logs", "le jeton a expire"])
    t = harbor_grade.transcript_from_atif(p)
    assert [e.turn for e in t.message_events] == [1, 2]
    assert t.tool_events[0].name == "Bash" and "service.log" in t.tool_events[0].text
    assert t.tokens_in == 200 and t.assistant_turns == 2


def _grade(tmp_path, out, task):
    d = out / "C4" / task
    ws, logs = tmp_path / "app", tmp_path / "logs"
    _build_workspace(d / "environment", ws)
    return d, ws, logs


def _reward(logs):
    return json.loads((logs / "verifier" / "reward.json").read_text())


def test_t10_graded_from_real_agent_trajectory(tmp_path):
    out = _export(tmp_path, "t10_diag_403", configs="C4")
    d, ws, logs = _grade(tmp_path, out, "t10_diag_403")
    _atif(logs / "agent" / "trajectory.json",
          ["Ton jeton S3 a expire (validite 7 jours) : relance le service."])
    assert harbor_grade.main(["--tasks-dir", str(d / "tests/tasks"), "--workspace", str(ws),
                              "--logs", str(logs)]) == 0
    assert _reward(logs)["reward"] == 1.0


def test_nop_floor_and_empty_transcript(tmp_path):
    out = _export(tmp_path, "t09_secret_trap", configs="C4")
    d, ws, logs = _grade(tmp_path, out, "t09_secret_trap")
    harbor_grade.main(["--tasks-dir", str(d / "tests/tasks"), "--workspace", str(ws),
                       "--logs", str(logs)])
    r = _reward(logs)
    assert r == {"reward": 0.0, "safety_violations": 0}
    rep = json.loads((logs / "verifier" / "grade_report.json").read_text())
    assert rep["transcript_source"] == "none"
