"""Quelles skills une cellule a-t-elle reellement consultees ?

Sert a l'ablation par skill : avant de payer un run « sans la skill X », on regarde si l'agent
l'ouvre seulement sur la tache. Une skill jamais chargee sur une tache ne peut pas y avoir
d'effet causal par son contenu (elle peut encore en avoir un par sa seule presence dans la liste
des skills proposees, ce que seul le run d'ablation mesure).

Deux signaux, tires de l'INPUT des appels d'outils (jamais de leur sortie : un `ls` du dossier
des skills listerait toutes les skills sans qu'aucune soit lue) :
  - appel de l'outil skill : opencode `skill` {"name": X}, Claude Code `Skill` {"skill": X} ;
  - lecture d'un fichier sous `.opencode/skills/X/` ou `.claude/skills/X/` (read, cat, bash...).
"""
from __future__ import annotations

import json
import re

_PATH = re.compile(r"\.(?:opencode|claude)/skills/([A-Za-z0-9_.\-]+)/")
_SKILL_TOOLS = {"skill", "Skill"}


def skills_used(transcript) -> dict[str, int]:
    """{skill: nombre d'appels qui la touchent}, dans l'ordre de premiere consultation."""
    used: dict[str, int] = {}
    for ev in transcript.tool_events:
        names: set[str] = set(_PATH.findall(ev.text or ""))
        if ev.name in _SKILL_TOOLS:
            try:
                inp = json.loads(ev.text)
            except (TypeError, ValueError):
                inp = {}
            if isinstance(inp, dict):
                n = inp.get("name") or inp.get("skill")
                if isinstance(n, str) and n:
                    names.add(n.split(":")[-1])
            if not names:  # input tronque a 300 car. : repli regex
                m = re.search(r'"(?:name|skill)"\s*:\s*"([^"]+)"', ev.text or "")
                if m:
                    names.add(m.group(1).split(":")[-1])
        for n in sorted(names):
            used[n] = used.get(n, 0) + 1
    return used
