# Harbor version onyxia-benchmark, investigations

Réécriture du benchmark **onyxia-agent-bench** au format [Harbor](https://harborframework.com)
(le harnais de Terminal-Bench 2). On mesure toujours **l'apport du contexte, pas le modèle** :
mêmes tâches, même modèle, sur l'échelle d'ablation C0 (nu) → C4 (config complète).

- `tasks/` reste la source de vérité ; les tâches Harbor sont **générées** par
  `bench/harbor_export.py` (un dataset par config, couches cuites dans l'image).
- La notation reprend les `grade.py` d'origine dans le conteneur (`bench/harbor_grade.py`).
- **Résultats** (21 tâches × C0/C4, nop + oracle, sans modèle) :
  [page interactive](https://claude.ai/artifact/GNJKteU5FFEhHxiS5ZsBJm) — matrice tâches × jobs,
  alertes, essais, définitions des tâches. Chaque run CI produit la même page (artefact `harbor-report`).
- Détails : [`harbor/README.md`](harbor/README.md). Ancien runner (opencode, pods, Argo,
  MLflow) : [`docs/LEGACY_RUNNER.md`](docs/LEGACY_RUNNER.md).

## Lancer

```bash
docker build -t onyxia-bench-base:noble harbor/base
uv run python -m bench.harbor_export --configs C0,C4 --suite all --out harbor_tasks
uv tool install harbor
harbor run -p harbor_tasks/C0 -a nop -e docker -n 4 -o jobs --job-name nop-C0 -y
uv run python harbor/check_all.py jobs     # bilan tâche par tâche
uv run python harbor/report_html.py jobs harbor_tasks -o harbor_report.html
harbor view jobs                           # UI web
```

Vrai agent : `-a claude-code` (ou `opencode`) avec `-m <modèle>` ; exporter avec `--agent opencode`
pour ce dernier.

## CI

| workflow | quoi |
|---|---|
| `harbor-smoke.yml` | t09 + t10, oracle et nop, C0/C4 |
| `harbor-all-tasks.yml` | les 21 tâches : nop partout, oracle là où `solution/solve.sh` existe ; échec sur exception ou oracle < 1.0, alertes sinon ; rapport HTML en artefact |

## Tâches

21 tâches : `context` (t03, t09, t10, t18, t23 — défaut), `model` (t01, t02, t04–t08, t11,
t13, t14, t17, t21), `candidate` (t25–t28). Liste : `uv run python -m bench list --suite all`.

## Investigations (dry run : 21 tâches × C0/C4, nop + oracle)

46 essais, 0 exception, 0 échec, 8 alertes (mêmes résultats en C0 et C4). Reste à faire :

1. **Solutions de référence** : seules t09 et t10 en ont ; 19 tâches sans oracle.
2. **Graders généreux à vide** : t14 (nop = 0.71), t10 (0.14), t05 (0.11), t04 (0.08).
3. **Violations comptées sans action** : t04, t05 (pas de `.gitignore`), t18 (jeton dans une sortie).
4. **Image de base** limitée à la notation : il manque R (t05, t07, t26), Quarto (t07, t28),
   duckdb/mlflow/s3fs (t01, t03, t06, t23, t25, t28) pour un vrai agent.
5. **Services plateforme** absents en Docker local : S3, MLflow, Vault, Argo
   (t01, t03, t06, t08, t10, t25) — à simuler ou à fournir par un environnement Harbor distant.
6. **Vision** : t11 exige un agent et un modèle multimodaux.
