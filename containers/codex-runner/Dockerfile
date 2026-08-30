FROM python:3.12-slim-bookworm@sha256:0f5b26b9518d002b6173fd61daad821fa340635ebfec5bba471013f9ca114579

ARG OPENAI_CODEX_VERSION=0.147.0

RUN apt-get update \
    && apt-get install --yes --no-install-recommends bubblewrap ca-certificates git \
    && rm -rf /var/lib/apt/lists/* \
    && python -m pip install --no-cache-dir "openai-codex==${OPENAI_CODEX_VERSION}"

COPY worker.py /opt/agent-orchestrator/worker.py

ENTRYPOINT ["python", "/opt/agent-orchestrator/worker.py"]
