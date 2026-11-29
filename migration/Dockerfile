FROM python:3.14-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app/fastapi_project
COPY fastapi_project/requirements.txt ./requirements.txt
RUN python -m pip install --no-cache-dir -r requirements.txt

RUN groupadd --gid 10001 notepad \
    && useradd --uid 10001 --gid notepad --no-create-home notepad \
    && mkdir -p /data/uploads /app/fastapi_project/certs \
    && chown -R notepad:notepad /data

COPY fastapi_project/app ./app
COPY fastapi_project/templates ./templates
COPY fastapi_project/static ./static
COPY fastapi_project/notifications.py fastapi_project/generate_local_cert.py ./
COPY migration/docker/bootstrap_admin.py /app/docker/bootstrap_admin.py

USER notepad
EXPOSE 8443
CMD ["python", "-m", "uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8443", "--workers", "1", "--timeout-graceful-shutdown", "10", "--ssl-keyfile", "/run/notepad-certs/notepad-key.pem", "--ssl-certfile", "/run/notepad-certs/notepad-cert.pem"]
