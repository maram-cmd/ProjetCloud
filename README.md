# ProjetCloud: Student Management System

A three-tier web app deployed with Docker Compose:

```
Browser ──► Nginx (web, :8080) ──► Flask API (backend) ──► MariaDB (db)
            only published port     private network         private network + volume
```

Students can be listed, added, renamed and deleted from the page at **http://localhost:8080**.
The full write-up (architecture, security, test results) is in [`REPORT.md`](REPORT.md).

## Quick start

Requirements: Docker with the Compose v2 plugin (on Windows: Docker Desktop running, with WSL integration enabled), plus `openssl`.

```bash
cp .env.example .env                      # non-secret settings (port, DB name, user)

# Passwords: create them ONCE, before the first start (see REPORT.md §21.4)
mkdir -p secrets && chmod 700 secrets
openssl rand -base64 24 | tr -d '\n' > secrets/db_root_password.txt
openssl rand -base64 24 | tr -d '\n' > secrets/db_password.txt
chmod 644 secrets/*.txt

docker compose up -d --build --wait       # build Flask, start db → backend → web
docker compose ps                         # all three should be "healthy"
```

Then open http://localhost:8080.

> ⚠️ Never run `docker compose down -v`: it deletes the database volume.
> Never regenerate `secrets/` on an existing volume: MariaDB keeps the old passwords.

## API

| Method | URL | Body | Success |
|---|---|---|---|
| GET | `/api/health` | – | `200` |
| GET | `/api/students` | – | `200 {"count": n, "students": [...]}` |
| POST | `/api/students` | `{"name": "Alice"}` | `201 {"id": .., "name": ..}` |
| PUT | `/api/students/<id>` | `{"name": "Alice B."}` | `200 {"id": .., "name": ..}` |
| DELETE | `/api/students/<id>` | – | `200` |

Errors are always JSON `{"error": "..."}`: `400` invalid name, `404` unknown id, `415` body not JSON, `413` body > 16 KB, `503` database unavailable. Names are 1–100 characters, trimmed.

## Tests

The API tests mock the database, so they need neither Docker nor MariaDB.

```bash
# With Docker (same Python image as the backend):
docker run --rm -v "$PWD/backend:/src" -w /src python:3.12-slim \
  sh -c "pip install -q -r requirements-dev.txt && python -m pytest -v"

# Or locally (Ubuntu/WSL: sudo apt install python3-venv first):
cd backend && python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt && pytest -v
```

## Project layout

```
compose.yaml            3 services, 2 networks (backend is internal), 1 volume, 2 secrets
.env.example            template for .env (non-secret settings)
nginx/default.conf      static files + reverse proxy /api/ → backend:5000, security headers
html/index.html         the page (vanilla JS, calls the API with fetch)
backend/app.py          Flask API (parameterized SQL, input validation)
backend/tests/          pytest tests (database mocked)
db/init/01-init.sql     students table + seed row (runs on an empty volume only)
secrets/, .env          local only, never committed
```
