FROM python:3.11-slim AS base
WORKDIR /app
COPY meeting-to-action/requirements.txt /app/meeting-to-action/requirements.txt
COPY orchestrator/requirements.txt /app/orchestrator/requirements.txt
RUN pip install --no-cache-dir -r orchestrator/requirements.txt
COPY meeting-to-action /app/meeting-to-action
COPY orchestrator /app/orchestrator
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONNOUSERSITE=1 \
    PYTHONPATH=/app/orchestrator

# Ephemeral, unprivileged worker image: no /data mount, fixed worker_entry.py entrypoint.
FROM base AS worker
RUN useradd -M -u 10003 -s /usr/sbin/nologin worker
USER 10003:10003
WORKDIR /app/orchestrator
ENTRYPOINT ["python", "/app/orchestrator/worker_entry.py"]

# Personal domain runtime container: dedicated non-root UID 10001 and /data/personal only.
FROM base AS personal
RUN useradd -m -u 10001 -s /usr/sbin/nologin personal \
    && mkdir -p /data/personal \
    && chown 10001:10001 /data/personal \
    && chmod 0700 /data/personal
USER 10001:10001
WORKDIR /app/orchestrator
ENV AGENTS365_DOMAIN=personal
ENTRYPOINT ["python", "/app/orchestrator/client_cli.py"]

# Business domain runtime container: dedicated non-root UID 10002 and /data/business only.
FROM base AS business
RUN useradd -m -u 10002 -s /usr/sbin/nologin business \
    && mkdir -p /data/business \
    && chown 10002:10002 /data/business \
    && chmod 0700 /data/business
USER 10002:10002
WORKDIR /app/orchestrator
ENV AGENTS365_DOMAIN=business
ENTRYPOINT ["python", "/app/orchestrator/client_cli.py"]
