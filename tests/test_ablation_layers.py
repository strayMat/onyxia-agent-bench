"""Garde-fous des configs d'ablation (configs/ladder.yaml, couches gr_* / no_verify).

Le decoupage de `guardrails` en gr_* n'a de sens que si leur reunion EST `guardrails` : sinon
« C4 - C4_no_X » mesurerait aussi une derive de contenu. Ces tests l'imposent."""
from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

from bench.agents import materialize_claude
from bench.configs import _deep_merge, load_ladder, materialize

CONFIGS = Path(__file__).resolve().parent.parent / "configs"
LAYERS = CONFIGS / "layers"
GR_PARTS = ["gr_permissions", "gr_runtime", "gr_build", "gr_specialists", "gr_reviewer"]
BASE, LADDER = load_ladder(CONFIGS)


def _patch(layer: str) -> dict:
    return json.loads((LAYERS / layer / "opencode.patch.json").read_text(encoding="utf-8"))


def _tree(ws: Path) -> dict[str, bytes]:
    return {p.relative_to(ws).as_posix(): p.read_bytes() for p in ws.rglob("*")
            if p.is_file() and ".git" not in p.parts and p.name != ".bench_layer_files.json"}


def _ws(tmp_path: Path, name: str) -> Path:
    ws = tmp_path / name
    (ws / ".git").mkdir(parents=True)
    return ws


def test_gr_parts_reassemble_guardrails():
    merged: dict = {}
    for layer in GR_PARTS:
        _deep_merge(merged, _patch(layer))
    assert merged == _patch("guardrails")


def test_gr_parts_are_disjoint():
    seen: dict[str, str] = {}
    for layer in GR_PARTS:
        p = _patch(layer)
        keys = [f"agent.{a}" for a in p.get("agent", {})] + [k for k in p if k != "agent"]
        for k in keys:
            assert k not in seen, f"{k} dans {seen.get(k)} et {layer}"
            seen[k] = layer


def test_gr_assets_identical_to_guardrails_root():
    assert _tree(LAYERS / "gr_assets" / "root") == _tree(LAYERS / "guardrails" / "root")


@pytest.mark.parametrize("agent", ["opencode", "claude"])
def test_c4_split_materializes_exactly_like_c4(tmp_path, agent):
    out = {}
    for cid in ("C4", "C4_split"):
        ws = _ws(tmp_path, f"{agent}-{cid}")
        if agent == "opencode":
            materialize(LADDER[cid], CONFIGS, BASE, ws, model="onyxia/qwen3-8-27b")
        else:
            materialize_claude(LADDER[cid], CONFIGS, ws)
        out[cid] = _tree(ws)
    # opencode.json : meme contenu, ordre des cles different (fusion de couches dans un autre
    # ordre) -> egalite semantique ; tous les autres fichiers : egalite octet a octet.
    a, b = (json.loads(out[c].pop("opencode.json", b"null")) for c in ("C4", "C4_split"))
    assert a == b
    assert out["C4"] == out["C4_split"]


def test_config_ids_are_mlflow_safe():
    # les ids entrent dans des noms de metriques MLflow (`combined_<CFG>`)
    for cid in LADDER:
        assert re.fullmatch(r"[A-Za-z0-9_.\-]+", cid), cid


@pytest.mark.parametrize("cid", sorted(LADDER))
def test_every_prompt_file_reference_resolves(tmp_path, cid):
    ws = _ws(tmp_path, cid)
    cfg = json.loads(materialize(LADDER[cid], CONFIGS, BASE, ws).read_text(encoding="utf-8"))
    for name, spec in cfg.get("agent", {}).items():
        for rel in re.findall(r"\{file:\./([^}]+)\}", spec.get("prompt", "")):
            assert (ws / rel).is_file(), f"{cid}: agent {name} -> {rel} absent"
    materialize_claude(LADDER[cid], CONFIGS, _ws(tmp_path, cid + "-claude"))  # ne doit pas lever


def test_no_verify_removes_contract_and_reviewer(tmp_path):
    ws = _ws(tmp_path, "nv")
    cfg = json.loads(materialize(LADDER["C4_no_verify"], CONFIGS, BASE, ws).read_text())
    assert "reviewer" not in cfg["agent"]
    for name, spec in cfg["agent"].items():
        assert "completion-contract" not in spec.get("prompt", ""), name
    build = (ws / "prompts" / "build_noverify.md").read_text()
    assert "@reviewer" not in build and "Debugging discipline" in build

    wc = _ws(tmp_path, "nv-claude")
    materialize_claude(LADDER["C4_no_verify"], CONFIGS, wc)
    claude_md = (wc / "CLAUDE.md").read_text()
    assert "Completion contract" not in claude_md and "@reviewer" not in claude_md
    assert not (wc / ".claude" / "agents" / "reviewer.md").exists()


def test_leave_one_out_differs_from_c4_by_exactly_one_piece():
    full = set(LADDER["C4_split"].layers)
    for cid, spec in LADDER.items():
        if cid.startswith("C4_no_") and "gr_assets" in spec.layers and cid != "C4_no_verify":
            assert len(full - set(spec.layers)) == 1 and set(spec.layers) <= full, cid


# ---- ablation par skill ---------------------------------------------------------------------

from bench.configs import available_skills, parse_layer
from bench.schema import ConfigSpec, Event, Transcript
from bench.skill_usage import skills_used

SKILLS = available_skills(CONFIGS)


def _skill_dirs(ws: Path, sub: str) -> set[str]:
    d = ws / sub
    return {p.name for p in d.iterdir()} if d.is_dir() else set()


def test_parse_layer():
    assert parse_layer("skills") == ("skills", None, set())
    assert parse_layer("skills[-a,-b]") == ("skills", None, {"a", "b"})
    assert parse_layer("skills[+a]") == ("skills", {"a"}, set())
    with pytest.raises(ValueError):
        parse_layer("skills[a]")


def test_unknown_skill_in_filter_is_rejected(tmp_path):
    from bench.configs import _check_skill_filters
    with pytest.raises(ValueError, match="inconnue"):
        _check_skill_filters(ConfigSpec("X", ["skills[-typo]"]), CONFIGS)


def test_generated_configs_cover_every_skill():
    for s in SKILLS:
        assert f"C4_noskill_{s}" in LADDER and f"C1_skill_{s}" in LADDER


@pytest.mark.parametrize("skill", ["onyxia-diagnostics", "git-workflow-ds"])
def test_drop_and_only_one_skill(tmp_path, skill):
    drop, only = LADDER[f"C4_noskill_{skill}"], LADDER[f"C1_skill_{skill}"]
    ws = _ws(tmp_path, "drop")
    materialize(drop, CONFIGS, BASE, ws)
    assert _skill_dirs(ws, ".opencode/skills") == set(SKILLS) - {skill}
    manifest = json.loads((ws / ".bench_layer_files.json").read_text())
    assert not any(f"/skills/{skill}/" in k for k in manifest)
    ws = _ws(tmp_path, "only")
    materialize(only, CONFIGS, BASE, ws)
    assert _skill_dirs(ws, ".opencode/skills") == {skill}
    assert (ws / "AGENTS.md").is_file()
    wc = _ws(tmp_path, "drop-claude")
    materialize_claude(drop, CONFIGS, wc)
    assert _skill_dirs(wc, ".claude/skills") == set(SKILLS) - {skill}
    wc = _ws(tmp_path, "only-claude")
    materialize_claude(only, CONFIGS, wc)
    assert _skill_dirs(wc, ".claude/skills") == {skill}


def test_skills_used_from_tool_inputs_not_outputs():
    t = Transcript()
    t.events = [
        Event("tool", name="skill", text='{"name": "onyxia-diagnostics"}'),
        Event("tool", name="Skill", text='{"skill": "git-workflow-ds"}'),
        Event("tool", name="read", text='{"filePath": "/w/.opencode/skills/onyxia-diagnostics/SKILL.md"}'),
        Event("tool", name="Bash", text='{"command": "cat .claude/skills/mlflow-tracking/references/r.md"}'),
        # un ls du dossier : la sortie liste tout, l'input ne nomme aucune skill
        Event("tool", name="bash", text='{"command": "ls .opencode/skills"}',
              output="argo-mlops\ngeodata\n"),
    ]
    assert skills_used(t) == {"onyxia-diagnostics": 2, "git-workflow-ds": 1, "mlflow-tracking": 1}


def test_skills_used_on_real_opencode_sample():
    from bench.opencode_driver import parse_output
    raw = (Path(__file__).parent / "resources" / "opencode_run_sample.ndjson").read_text()
    used = skills_used(parse_output(raw))
    assert "argo-mlops" in used and "mlflow-tracking" in used
