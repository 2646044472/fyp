FROM node:24-alpine AS frontend
WORKDIR /app
COPY package.json pnpm-lock.yaml pnpm-workspace.yaml ./
COPY apps ./apps
COPY packages ./packages
RUN npm install -g pnpm@12.18.0
RUN pnpm install --frozen-lockfile
COPY index.html vite.config.ts tsconfig.json playwright.config.ts ./
COPY public ./public
RUN pnpm build

FROM python:3.14-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PALMPAY_DATABASE_URL=sqlite:////data/palmpay.db
RUN groupadd --system palmpay && useradd --system --gid palmpay palmpay && install -d -m 0750 -o palmpay -g palmpay /data
COPY requirements.txt requirements.lock.txt ./
RUN pip install --no-cache-dir -r requirements.lock.txt
COPY backend ./backend
COPY scripts/database.py ./scripts/database.py
COPY alembic.ini .
COPY --from=frontend /app/dist ./dist
USER palmpay
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/ready', timeout=3)"
CMD ["sh", "-c", "alembic upgrade head && exec uvicorn backend.main:app --host 0.0.0.0 --port 8000"]
