FROM zricethezav/gitleaks:v8.24.3 AS leaks
RUN cp "$(command -v gitleaks)" /leaks

FROM node:22.16.0-bookworm-slim AS javascript
WORKDIR /opt/checks
RUN npm install --ignore-scripts --no-audit --no-fund --no-save \
    eslint@9.35.0 @typescript-eslint/parser@8.42.0 typescript@5.9.2

FROM python:3.13.5-slim-bookworm
WORKDIR /opt/checks
RUN pip install --no-cache-dir ruff==0.13.0 radon==6.0.1 mando==0.7.1 six==1.17.0 colorama==0.4.6
COPY --from=leaks /leaks /usr/local/bin/gitleaks
COPY --from=javascript /usr/local/bin/node /usr/local/bin/node
COPY --from=javascript /opt/checks/node_modules ./node_modules
COPY worker.py lint.cjs ./
ENV HOME=/tmp RAYON_NUM_THREADS=1 GOMAXPROCS=2
USER 65532:65532
ENTRYPOINT ["python", "-IB", "/opt/checks/worker.py"]
