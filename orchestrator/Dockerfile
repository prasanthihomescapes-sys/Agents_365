FROM python:3.11-slim
WORKDIR /app
COPY meeting-to-action/requirements.txt /app/meeting-to-action/requirements.txt
COPY orchestrator/requirements.txt /app/orchestrator/requirements.txt
RUN pip install --no-cache-dir -r orchestrator/requirements.txt && useradd -m -u 10001 agent && mkdir /data && chown agent:agent /data
COPY meeting-to-action /app/meeting-to-action
COPY orchestrator /app/orchestrator
USER agent
WORKDIR /app/orchestrator
ENV PYTHONDONTWRITEBYTECODE=1
ENTRYPOINT ["python","client_cli.py"]
