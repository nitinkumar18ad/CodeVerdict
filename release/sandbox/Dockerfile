FROM docker:28-cli AS cli
FROM python:3.13-slim-bookworm
WORKDIR /srv
# The public worker uses the static scanner. Leave local embeddings and MCP offline.
COPY requirements.lock .
RUN sed -n '1,/^python-dotenv==/p; /^tree-sitter/p; /^PyYAML==/p; /^pyjwt==/p' requirements.lock > public.lock \
 && python -m pip install --no-cache-dir -r public.lock && python -m pip check
COPY --from=cli /usr/local/bin/docker /usr/local/bin/docker
COPY backend/src/codeverdict_api codeverdict_api
COPY packages/analysis-engine/src/codeverdict codeverdict
COPY packages/storage/src/codeverdict_storage codeverdict_storage
COPY packages/storage/migrations packages/storage/migrations
COPY scripts scripts
COPY alembic.ini .
ENV PYTHONPATH=/srv PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHON_DOTENV_DISABLED=1 HOME=/tmp
USER 65532:65532
CMD ["sleep","infinity"]
