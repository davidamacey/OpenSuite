FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14 AS build
WORKDIR /app
COPY requirements.txt ./
RUN python -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir -r requirements.txt \
    && /opt/venv/bin/pip uninstall -y pip

FROM python:3.12-slim@sha256:d348349087e79cfc52b4a3eda389c62ff9cee8f71f01cafb9e0f4e3e7eb70c14 AS runtime
# The runtime installs nothing: the package installer is removed with what it would bring.
# Compose runs the portal with the group of the secret files' owner (1000 by default). Celery takes
# a group without an entry for a superuser's and warns at every start, so that one gets a name.
RUN python -m pip uninstall -y pip \
    && groupadd --gid 1000 owner \
    && useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin appuser
WORKDIR /app
COPY --from=build /opt/venv /opt/venv
# One image for the API, the sync worker, the scheduler and the migration step: compose picks the
# command. `alembic upgrade head` runs from this folder, so its ini comes along.
COPY opensuite ./opensuite
COPY alembic.ini ./
# Compose runs the portal as the owner of the secret files, a user with no home folder here.
ENV PATH="/opt/venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HOME=/tmp
USER 10001
# scripts/release/build_push.sh passes the release's version.
ARG VERSION=dev
LABEL org.opencontainers.image.title="opensuite-api" \
      org.opencontainers.image.description="OpenSuite API, sync worker, scheduler and migrations" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.source="https://github.com/davidamacey/OpenSuite" \
      org.opencontainers.image.licenses="AGPL-3.0-only"
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --start-interval=2s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3)"]
CMD ["uvicorn", "--factory", "opensuite.main:create_app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]
