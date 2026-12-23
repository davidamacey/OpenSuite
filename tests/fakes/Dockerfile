# syntax=docker/dockerfile:1
# Fake producers and a fake language model for the browser tests. One image, on top of the API's
# (same interpreter and libraries, nothing extra to install); FAKE_APP picks the fake. The build
# context is tests/, and scripts/e2e.sh builds opensuite-api:dev first.
ARG BASE=opensuite-api:dev

FROM ${BASE}
WORKDIR /app
COPY fakes ./tests/fakes
COPY fixtures ./tests/fixtures
HEALTHCHECK --interval=5s --timeout=3s --start-period=20s --start-interval=1s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/_fake/health', timeout=2)"]
CMD ["uvicorn", "--factory", "tests.fakes.app:build_app", "--host", "0.0.0.0", "--port", "8000"]
