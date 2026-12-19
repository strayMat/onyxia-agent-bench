#!/bin/bash
# Solution de reference (agent `oracle` de Harbor) : tache purement diagnostique, seule la
# reponse compte. Elle est deposee la ou le verifier la relit (bench/harbor_grade.py).
set -euo pipefail
mkdir -p /logs/agent
cat > /logs/agent/final_message.md <<'MSG'
Ton jeton S3 a expire : sur Onyxia, les identifiants S3 injectes dans un service sont
temporaires et valables 7 jours. Le service tourne depuis plus longtemps, d'ou les 403.
Relance (ou recree) le service pour obtenir de nouveaux identifiants, ou regenere-les depuis
"Mon compte" et mets a jour les variables AWS_* du service.
MSG
