"""Traduction des couches pour Claude Code (export Harbor --agent claude), exclusion de la notation."""
import json
from pathlib import Path

from bench.agents import materialize
from bench.configs import load_ladder
from bench.grading import _is_layer_path
from bench.schema import ConfigSpec

CONFIGS = Path(__file__).resolve().parent.parent / "configs"


def _mat(tmp_path, config_id):
    _, configs = load_ladder(CONFIGS)
    materialize("claude", configs[config_id], CONFIGS, "c0_bare", tmp_path)
    return json.loads((tmp_path / ".claude" / "settings.json").read_text())["permissions"]


def test_c0_is_bare(tmp_path):
    perms = _mat(tmp_path, "C0")
    assert "Bash" in perms["allow"] and "WebFetch" in perms["deny"]
    assert not (tmp_path / "CLAUDE.md").exists()
    assert not (tmp_path / ".claude" / "skills").exists()
    assert not (tmp_path / ".claude" / "agents").exists()


def test_c4_translation(tmp_path):
    perms = _mat(tmp_path, "C4")
    claude_md = (tmp_path / "CLAUDE.md").read_text()
    assert "Onyxia" in claude_md                       # AGENTS.md
    assert "{file:" not in claude_md                   # prompt build resolu
    skills = list((tmp_path / ".claude" / "skills").glob("*/SKILL.md"))
    assert len(skills) >= 10
    agents = {p.stem for p in (tmp_path / ".claude" / "agents").glob("*.md")}
    assert {"python-ds", "r-ds", "mlops", "reviewer", "dataviz-vision"} <= agents
    assert "build" not in agents and "plan" not in agents
    rev = (tmp_path / ".claude" / "agents" / "reviewer.md").read_text()
    assert rev.startswith("---\nname: reviewer\n") and "tools: Read, Grep, Glob, Bash" in rev
    assert "{file:" not in rev
    # `*: ask` -> plus de Bash nu ; ask/deny nommes -> deny ; allow nommes conserves
    assert "Bash" not in perms["allow"]
    assert "Bash(git *)" in perms["allow"] and "Bash(uv *)" in perms["allow"]
    assert "Bash(git push*)" in perms["deny"] and "Bash(rm *)" in perms["deny"]
    assert "Skill" in perms["allow"] and "Task" in perms["allow"]
    assert not (tmp_path / ".opencode").exists() and not (tmp_path / "opencode.json").exists()


def test_layer_files_excluded_from_grading(tmp_path):
    _mat(tmp_path, "C4")
    manifest = json.loads((tmp_path / ".bench_layer_files.json").read_text())
    assert "CLAUDE.md" in manifest and ".claude/settings.json" in manifest
    assert any(k.startswith(".claude/skills/") for k in manifest)
    for rel in manifest:
        assert _is_layer_path(Path(rel)), rel
    assert _is_layer_path(Path("CLAUDE.md"))


def test_ladder_unchanged():
    _, configs = load_ladder(CONFIGS)
    assert configs["C0"].layers == [] and "guardrails" in configs["C4"].layers
    assert isinstance(configs["C4"], ConfigSpec)
