# Image de base de toutes les taches Harbor exportees (bench/harbor_export.py).
#   docker build -t onyxia-bench-base:noble harbor/base
# Contenu = ce dont la NOTATION a besoin dans le conteneur (le verifier tourne en mode
# "shared", dans le conteneur de l'agent) + git et tmux (requis par les agents Harbor).
FROM ubuntu:24.04
ENV DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates curl git tmux python3 python3-pip \
        python3-yaml python3-pytest python3-pandas python3-numpy \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir --break-system-packages uv
RUN git config --system user.email bench@onyxia.local \
 && git config --system user.name bench \
 && git config --system init.defaultBranch main \
 && git config --system --add safe.directory '*'
CMD ["/bin/bash"]
