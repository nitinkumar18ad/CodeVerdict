FROM zricethezav/gitleaks:v8.24.3 AS leaks
RUN cp "$(command -v gitleaks)" /leaks

FROM node:24.14.0-bookworm-slim AS javascript
WORKDIR /opt/checks
COPY package.json package-lock.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund

FROM python:3.13-slim-bookworm
WORKDIR /opt/checks
RUN pip install --no-cache-dir ruff==0.13.0 radon==6.0.1 mando==0.7.1 six==1.17.0 colorama==0.4.6
COPY --from=leaks /leaks /usr/local/bin/gitleaks
COPY --from=javascript /usr/local/bin/node /usr/local/bin/node
COPY --from=javascript /opt/checks/node_modules ./node_modules
COPY worker.py lint.cjs ./
ENV PYTHONDONTWRITEBYTECODE=1 HOME=/tmp RAYON_NUM_THREADS=1 GOMAXPROCS=2
USER 65532:65532
ENTRYPOINT ["python", "-IB", "/opt/checks/worker.py"]
