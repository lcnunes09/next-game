# Build from repo root so we use the single package-lock.json (npm workspace).
# docker-compose uses context: . and dockerfile: frontend/Dockerfile
FROM node:20-alpine AS builder

WORKDIR /app

# Root workspace files and patches (for postinstall)
COPY package.json package-lock.json ./
COPY patches ./patches
COPY frontend/package.json ./frontend/package.json

ENV HUSKY=0
RUN npm ci

# Full frontend source
COPY frontend ./frontend

ENV NEXT_TELEMETRY_DISABLED=1
RUN mkdir -p frontend/public && cd frontend && npm run build

# ── Production runner ──────────────────────────────────────────
FROM node:20-alpine AS runner

WORKDIR /app

ENV NODE_ENV=production
ENV NEXT_TELEMETRY_DISABLED=1

# Workspace node_modules (hoisted) and frontend build output
COPY --from=builder /app/node_modules ./node_modules
COPY --from=builder /app/frontend/.next ./frontend/.next
COPY --from=builder /app/frontend/public ./frontend/public
COPY --from=builder /app/frontend/package.json ./frontend/package.json

EXPOSE 3000

WORKDIR /app/frontend
CMD ["npm", "start"]
