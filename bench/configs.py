"""Chargement de l'echelle d'ablation et materialisation d'une config dans un workspace."""
from __future__ import annotations

import hashlib
import json
import re
import shutil
from pathlib import Path

import yaml

from bench.schema import ConfigSpec

SKILLS_SUBDIR = (".opencode", "skills")
_LAYER_RE = re.compile(r"^([A-Za-z0-9_\-]+)(?:\[([^\]]*)\])?$")


def available_skills(configs_dir: Path, layer: str = "skills") -> list[str]:
    d = configs_dir / "layers" / layer / "root" / Path(*SKILLS_SUBDIR)
    return sorted(p.name for p in d.iterdir() if p.is_dir()) if d.is_dir() else []


def parse_layer(entry: str) -> tuple[str, set[str] | None, set[str]]:
    """`nom` ou `nom[+a,+b]` (ne garder que ces skills) ou `nom[-a,-b]` (retirer ces skills).

    Le filtre ne porte que sur `root/.opencode/skills/<skill>/` ; le reste de la couche est
    copie tel quel. Renvoie (nom de couche, skills a garder ou None = toutes, skills a retirer)."""
    m = _LAYER_RE.match(entry.strip())
    if not m:
        raise ValueError(f"entree de couche invalide : {entry!r}")
    keep: set[str] | None = None
    drop: set[str] = set()
    for tok in filter(None, (t.strip() for t in (m.group(2) or "").split(","))):
        if tok[0] == "+":
            keep = (keep or set()) | {tok[1:]}
        elif tok[0] == "-":
            drop.add(tok[1:])
        else:
            raise ValueError(f"{entry!r} : chaque skill doit etre prefixee par + ou -")
    return m.group(1), keep, drop


def skill_kept(skill: str, keep: set[str] | None, drop: set[str]) -> bool:
    return (keep is None or skill in keep) and skill not in drop


def _check_skill_filters(config: ConfigSpec, configs_dir: Path) -> None:
    for entry in config.layers:
        name, keep, drop = parse_layer(entry)
        unknown = ((keep or set()) | drop) - set(available_skills(configs_dir, name))
        if unknown:
            raise ValueError(f"config {config.id} : skill(s) inconnue(s) {sorted(unknown)} "
                             f"dans la couche {name!r}")


def _generate(data: dict, configs: dict[str, ConfigSpec], configs_dir: Path) -> None:
    """Section `generate:` de ladder.yaml : une config par skill, sans les ecrire a la main.

      drop_each_skill: {from: C4, prefix: C4_noskill_}   -> C4 privee d'UNE skill
      only_each_skill: {from: C1, prefix: C1_skill_}     -> C1 + cette seule skill
    """
    gen = data.get("generate") or {}
    for kind, spec in gen.items():
        src = configs[spec["from"]]
        layer = spec.get("layer", "skills")
        for skill in available_skills(configs_dir, layer):
            cid = spec["prefix"] + skill
            if kind == "drop_each_skill":
                if layer not in src.layers:
                    raise ValueError(f"generate.{kind} : {spec['from']} n'a pas la couche {layer}")
                layers = [f"{layer}[-{skill}]" if l == layer else l for l in src.layers]
            elif kind == "only_each_skill":
                layers = [l for l in src.layers if l != layer] + [f"{layer}[+{skill}]"]
            else:
                raise ValueError(f"generate : type inconnu {kind!r}")
            if cid in configs:
                raise ValueError(f"generate : {cid} existe deja")
            configs[cid] = ConfigSpec(cid, layers)


def load_ladder(configs_dir: Path) -> tuple[str, dict[str, ConfigSpec]]:
    data = yaml.safe_load((configs_dir / "ladder.yaml").read_text(encoding="utf-8"))
    base = data["base"]
    configs = {cid: ConfigSpec(cid, layers or [])
               for cid, layers in data["configs"].items()}
    _generate(data, configs, configs_dir)
    for c in configs.values():
        _check_skill_filters(c, configs_dir)
    return base, configs


def _deep_merge(a: dict, b: dict) -> dict:
    """Fusionne b dans a (recursif pour les dicts) et renvoie a."""
    for k, v in b.items():
        if isinstance(v, dict) and isinstance(a.get(k), dict):
            _deep_merge(a[k], v)
        else:
            a[k] = v
    return a


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _copy_tree(src: Path, dst: Path, keep: set[str] | None = None,
               drop: frozenset[str] | set[str] = frozenset()) -> dict[str, str]:
    """Copie src/ dans dst et renvoie {chemin relatif: sha256} des fichiers ecrits.
    `keep`/`drop` filtrent les dossiers `.opencode/skills/<skill>/` (voir parse_layer)."""
    written: dict[str, str] = {}
    n = len(SKILLS_SUBDIR)
    for p in src.rglob("*"):
        rel = p.relative_to(src)
        if (rel.parts[:n] == SKILLS_SUBDIR and len(rel.parts) > n
                and not skill_kept(rel.parts[n], keep, drop)):
            continue
        target = dst / rel
        if p.is_dir():
            target.mkdir(parents=True, exist_ok=True)
        else:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, target)
            written[rel.as_posix()] = _sha256(target)
    return written


# Nom du manifeste {chemin relatif: sha256} des fichiers deposes par les couches (root/ +
# opencode.json) - permet a bench/grading.py d'exclure ces fichiers de la notation *tant
# qu'ils sont intacts* : sans ca, un `file_exists`/`code_text` sur `*.py`/`*.yaml`/... matche
# aussi les scripts/manifestes de reference que les skills embarquent (ex. `.opencode/skills/
# eda-duckdb/scripts/profile_parquet.py`), et une cellule ou l'agent n'a RIEN produit peut
# noter functional=1.0 en lisant le fichier de la skill comme s'il etait la sortie de l'agent
# (constate sur de vrais runs). Le hash (plutot qu'une simple liste de chemins) permet de ne
# PAS exclure un fichier que l'agent aurait lui-meme modifie/complete - ca reste alors bien
# son travail.
LAYER_FILES_MANIFEST = ".bench_layer_files.json"

# Agents dont le modele n'est jamais ecrase par `model=` : "reviewer" doit rester sur un
# modele different de celui qu'il note (le but est un second avis independant, pas le
# modele qui se note lui-meme) ; "dataviz-vision" est fige sur un modele vision - lui
# imposer le modele texte teste par le run casserait sa seule raison d'etre.
MODEL_OVERRIDE_EXCLUDE_AGENTS = {"reviewer", "dataviz-vision"}


# Fournisseur ad hoc : n'importe quel endpoint OpenAI-compatible, sans declaration prealable.
# `--model custom/<id> --base-url <url>` ; l'URL et la cle viennent de l'environnement (jamais
# ecrites dans opencode.json) et le modele est declare ici, a la volee.
CUSTOM_PROVIDER = "custom"
CUSTOM_BASE_URL_ENV = "OPENCODE_CUSTOM_BASE_URL"
CUSTOM_API_KEY_ENV = "OPENCODE_CUSTOM_API_KEY"


def _inject_custom_provider(cfg: dict, model_id: str) -> None:
    cfg.setdefault("provider", {})[CUSTOM_PROVIDER] = {
        "npm": "@ai-sdk/openai-compatible",
        "name": "Endpoint ad hoc",
        "options": {"baseURL": "{env:%s}" % CUSTOM_BASE_URL_ENV,
                    "apiKey": "{env:%s}" % CUSTOM_API_KEY_ENV},
        "models": {model_id: {}},
    }


def materialize(config: ConfigSpec, configs_dir: Path, base: str, workspace: Path,
                model: str | None = None) -> Path:
    """Assemble opencode.json (base + patches) et copie les fichiers des couches.

    Si `model` est fourni, ecrase le "model" de premier niveau et celui de chaque agent
    (sauf `MODEL_OVERRIDE_EXCLUDE_AGENTS`) par cette valeur. Necessaire car `--model`/`-m`
    ne s'applique qu'a l'agent primaire invoque par `opencode run` : un agent delegue via
    le tool `task` (python-ds, r-ds, mlops) tourne sinon sur le modele fige dans sa propre
    entree "agent" de la config, quel que soit `--model` - ce qui casse la promesse "meme
    modele sur toute l'echelle" du benchmark des qu'on teste un modele different de celui
    code en dur dans les couches. Constate empiriquement : un agent `r-ds` delegue restait
    sur qwen3-6-35b-moe alors que `--model` demandait qwen3-8-27b pour l'agent `build`.

    Renvoie le chemin d'opencode.json. Ecrit aussi `LAYER_FILES_MANIFEST` a la racine du
    workspace : {chemin: sha256} des fichiers deposes par les couches (pas produits par
    l'agent), pour que la notation les exclue tant qu'ils restent inchanges.
    """
    base_cfg_path = configs_dir / base / "opencode.json"
    cfg = json.loads(base_cfg_path.read_text(encoding="utf-8"))

    layer_files: dict[str, str] = {}
    for entry in config.layers:
        layer, keep, drop = parse_layer(entry)
        ldir = configs_dir / "layers" / layer
        root = ldir / "root"
        if root.is_dir():
            layer_files.update(_copy_tree(root, workspace, keep, drop))
        patch = ldir / "opencode.patch.json"
        if patch.exists():
            _deep_merge(cfg, json.loads(patch.read_text(encoding="utf-8")))

    if model and model.startswith(CUSTOM_PROVIDER + "/"):
        _inject_custom_provider(cfg, model.partition("/")[2])

    if model:
        if "model" in cfg:
            cfg["model"] = model
        for agent_name, agent_cfg in cfg.get("agent", {}).items():
            if agent_name in MODEL_OVERRIDE_EXCLUDE_AGENTS:
                continue
            if isinstance(agent_cfg, dict) and "model" in agent_cfg:
                agent_cfg["model"] = model

    out = workspace / "opencode.json"
    out.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    layer_files["opencode.json"] = _sha256(out)
    (workspace / LAYER_FILES_MANIFEST).write_text(
        json.dumps(layer_files, indent=2, sort_keys=True), encoding="utf-8")
    _exclude_from_git(workspace, list(layer_files) + [LAYER_FILES_MANIFEST])
    return out


def _exclude_from_git(workspace: Path, rel_paths: list[str]) -> None:
    """Rend les fichiers de couche invisibles a git dans le workspace (`.git/info/exclude`,
    jamais commite, ne modifie pas le .gitignore que l'agent peut ecrire). Sans ca,
    `git status`/`git add -A` dans la cellule voient AGENTS.md, opencode.json, .opencode/**
    et ce manifeste comme du travail en cours : un agent qui "commite tout" (t09) commitait
    ~50 fichiers du harnais, et `files_changed` les listait comme production de l'agent."""
    info = workspace / ".git" / "info"
    if not (workspace / ".git").is_dir():
        return
    info.mkdir(parents=True, exist_ok=True)
    lines = ["# fichiers deposes par onyxia-agent-bench (couches de config) - pas du travail agent"]
    lines += ["/" + p for p in sorted(set(rel_paths))]
    (info / "exclude").write_text("\n".join(lines) + "\n", encoding="utf-8")
