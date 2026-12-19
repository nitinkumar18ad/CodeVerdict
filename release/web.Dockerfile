FROM node:24.14.0-bookworm-slim AS build
WORKDIR /app
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund
COPY frontend/ ./
ENV NEXT_TELEMETRY_DISABLED=1 CODEVERDICT_STANDALONE=1 CODEVERDICT_API=http://api:8000
RUN npm run build

FROM node:24.14.0-bookworm-slim
WORKDIR /app
ENV CODEVERDICT_API=http://api:8000 NODE_ENV=production HOSTNAME=0.0.0.0 PORT=3000 NEXT_TELEMETRY_DISABLED=1
COPY --from=build /app/.next/standalone ./
COPY --from=build /app/.next/static ./.next/static
USER node
EXPOSE 3000
CMD ["node","server.js"]
