FROM python:3.13-slim-bookworm AS build
WORKDIR /build
COPY requirements.lock .
RUN python -m venv /opt/env && /opt/env/bin/python -m pip install --no-cache-dir -r requirements.lock && /opt/env/bin/python -m pip check

FROM python:3.13-slim-bookworm
WORKDIR /srv
COPY --from=build /opt/env /opt/env
COPY packages/analysis-engine/src/codeverdict /srv/codeverdict
COPY packages/storage/src/codeverdict_storage /srv/codeverdict_storage
COPY backend/src/codeverdict_api /srv/codeverdict_api
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp
USER 65532:65532
EXPOSE 8000
CMD ["/opt/env/bin/python","-m","uvicorn","codeverdict_api.main:app","--host","0.0.0.0","--port","8000","--no-access-log","--no-server-header","--no-proxy-headers","--limit-concurrency","64"]
