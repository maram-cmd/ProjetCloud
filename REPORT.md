# Deploying Nginx and MariaDB with Docker Compose: Implementation Report

**Date:** 2026-11-28
**Environment:** Windows + WSL2 (kernel 6.18.58.1-microsoft-standard-WSL2), Docker Desktop
**Versions:** Docker Engine 29.9.3, Docker Compose v5.7.0
**Images:** `nginx:1.27-alpine`, `mariadb:11.4`, `python:3.12-slim` (base of the locally built `projetr-backend` image, added in Part 2)
**Project directory:** `/home/lenovo/projetR`

All command outputs quoted below come from the actual run.

> **How to read this report.** The report is **chronological** and has three parts:
> * **Part 1** (§1–§9): Nginx + MariaDB.
> * **Part 2** (§10–§14): Flask backend and reverse proxy.
> * **Part 3** (§15–§20): create and delete students.
> * **Part 4** (§24–§28, after the reference sections): update (edit) students, automated tests, README and git.
>
> Each part records the configuration and test results *as they were at that stage*. Where a Part 1 description was later superseded, a short **"Updated"** note points to the current version. The project files themselves (`compose.yaml`, `nginx/default.conf`, `backend/`, `html/`) are always the reference for the final configuration.
>
> Reference sections:
> * **§21** Deployment from scratch (including the secrets/volume warning)
> * **§22** All environment variables
> * **§23** How each result was verified (curl vs. browser)
>
> **Project renamed.** Parts 1–3 were carried out in `/home/lenovo/projetR`, with Compose project name `projetr`. The project now lives in `/home/lenovo/ProjetCloud` and every name uses `projetcloud` (containers `projetcloud-web/-backend/-db`, volume `projetcloud_mariadb_data`). The command outputs in §2–§20 are **kept exactly as recorded**, so they still show the old `projetr` names. The reference sections (§21, §22) and Part 4 use the current names. See §28.1 for what the rename means for the data volume.

---

## 1. Objectives

| # | Requirement | How it is met | Verified in |
|---|---|---|---|
| 1 | Nginx web server | `web` service, image `nginx:1.27-alpine` | §6 T1 |
| 2 | MariaDB database | `db` service, image `mariadb:11.4` | §6 T9 |
| 3 | Docker Compose orchestration | single `compose.yaml` | §5 |
| 4 | Private Docker network | `backend` bridge network with `internal: true` | §6 T5, T6, T7 |
| 5 | Persistent volume for MariaDB | named volume `projetr_mariadb_data` → `/var/lib/mysql` | §7 |
| 6 | Website at http://localhost:8080 | port mapping `8080:80` on `web` only | §6 T1 |
| 7 | MariaDB not exposed publicly | no `ports:` on `db` | §6 T4 |
| 8 | Environment variables + protected credentials | `.env` for settings, Docker secrets for passwords | §6 T8, T10 |
| 9 | Healthchecks and restart policies | `healthcheck:` + `restart: unless-stopped` on both | §5, §6 T11 |
| 10 | Persistence after `down` / `up -d` | test with a marker row | §7 |

---

## 2. Preliminary inspection

| Command | Purpose | Result |
|---|---|---|
| `pwd && ls -la` | Check the working directory | `/home/lenovo/projetR`, empty |
| `docker --version` | Check the Docker CLI | `Docker version 29.9.3` |
| `docker compose version` | Check Compose v2 plugin | `Docker Compose version v5.7.0` |
| `docker info` | Check the engine is running | First attempt failed (`failed to connect to the docker API ... dockerDesktopLinuxEngine`) because Docker Desktop was not started. After starting Docker Desktop: `Server Version: 29.9.3`, `Operating System: Docker Desktop` |
| `docker ps -a`, `docker volume ls`, `docker network ls` | Avoid name/port conflicts | Only an unrelated container on port 3000; no conflict |
| `ss -ltn \| grep -E ':8080\|:3306'` | Check ports are free | 8080 and 3306 free |

---

## 3. Architecture

```
 Browser ──► http://localhost:8080
                  │  (only published port: host 8080 → container 80)
          ┌───────▼────────┐
          │  web (nginx)   │  networks: frontend + backend
          └───────┬────────┘
                  │  "backend" network: internal bridge (private, no Internet)
          ┌───────▼────────┐
          │  db (mariadb)  │  network: backend only, NO published port
          └───────┬────────┘
                  │
     named volume projetr_mariadb_data → /var/lib/mysql
```

* **frontend** is a normal bridge network that only `web` joins. It allows the host port mapping.
* **backend** is an `internal: true` bridge network. Docker creates no route to the outside world for it, so the database can neither be reached from outside nor reach the Internet. `web` joins it so it can reach `db` by its service name (Docker's built-in DNS).
* The database is only reachable at `db:3306` from containers on `backend`.

> **Updated (Part 2):** this diagram shows the Part 1 architecture. The final architecture adds the Flask `backend` service between Nginx and MariaDB: **Browser → Nginx (`web`) → Flask (`backend`) → MariaDB (`db`)**. See §10.

---

## 4. Project structure

Final project structure (files added in Part 2 are marked):

```
projetR/
├── compose.yaml          # services (web, backend, db), networks, volume, secrets
├── .env                  # non-secret variables (ignored by git)
├── .env.example          # template to recreate .env
├── .gitignore            # excludes .env and secrets/
├── secrets/              # chmod 700, never committed or submitted
│   ├── db_root_password.txt
│   └── db_password.txt
├── backend/              # (Part 2) Flask API
│   ├── Dockerfile        #   image definition (python:3.12-slim, non-root user, gunicorn)
│   ├── requirements.txt  #   pinned Python dependencies
│   └── app.py            #   API: /api/health, GET/POST /api/students, DELETE /api/students/<id>
├── nginx/default.conf    # Nginx server block + /api/ reverse proxy (proxy added in Part 2)
├── html/index.html       # Student Management frontend (static page in Part 1)
├── db/init/01-init.sql   # first-start schema + seed data
└── REPORT.md             # this report
```

In Part 1 the `backend/` folder did not exist yet, and `html/index.html` was a static information page.

### 4.1 Creating folders and secrets

```bash
mkdir -p nginx html db/init secrets
umask 077
openssl rand -base64 24 | tr -d '\n' > secrets/db_root_password.txt
openssl rand -base64 24 | tr -d '\n' > secrets/db_password.txt
chmod 700 secrets
chmod 644 secrets/*.txt
```

* `mkdir -p` creates the directory tree.
* `openssl rand -base64 24` generates 24 random bytes encoded as a 32-character password. `tr -d '\n'` removes the trailing newline so it doesn't become part of the password.
* **Permissions:** the `secrets/` **directory** is `700`, so no other host user can open it. The **files** are `644` because the MariaDB entrypoint drops privileges to the `mysql` user (UID 999) *before* reading `*_FILE` variables. With `600`, owned by UID 1000, it could not read them. The bind mount is created by the Docker daemon, so the 700 directory does not block the container.

---

## 5. Configuration files explained

### 5.1 `.env`

```dotenv
COMPOSE_PROJECT_NAME=projetr
WEB_PORT=8080
MARIADB_DATABASE=appdb
MARIADB_USER=appuser
```

Compose reads `.env` automatically and substitutes `${VAR}` in `compose.yaml`. It holds **only non-secret** values. Passwords are kept out on purpose, because environment variables show up in `docker inspect`.

> **Updated:** §22 has a complete table of every variable (including `COMPOSE_PROJECT_NAME`, `WEB_PORT` and the Flask `DB_*` variables), with defaults and where each is used.

### 5.2 `compose.yaml`

> **Updated (Part 2):** the listing below is the **Part 1 version**. In the final `compose.yaml`:
> * a third service, `backend` (Flask), was added (§11.4);
> * `web` now has `depends_on: backend: condition: service_healthy` instead of depending directly on `db`;
> * `backend` itself has `depends_on: db: condition: service_healthy`.
>
> The startup order is therefore **db (healthy) → backend (healthy) → web**. The `db` service, the networks, the volume and the secrets shown here are unchanged in the final version.

```yaml
services:
  web:
    image: nginx:1.27-alpine
    container_name: projetr-web
    restart: unless-stopped
    ports:
      - "${WEB_PORT:-8080}:80"
    volumes:
      - ./html:/usr/share/nginx/html:ro
      - ./nginx/default.conf:/etc/nginx/conf.d/default.conf:ro
    networks: [frontend, backend]
    depends_on:
      db:
        condition: service_healthy
    healthcheck:
      test: ["CMD", "wget", "-q", "-O", "/dev/null", "http://127.0.0.1/health"]
      interval: 15s
      timeout: 5s
      retries: 3
      start_period: 10s

  db:
    image: mariadb:11.4
    container_name: projetr-db
    restart: unless-stopped
    environment:
      MARIADB_DATABASE: ${MARIADB_DATABASE}
      MARIADB_USER: ${MARIADB_USER}
      MARIADB_PASSWORD_FILE: /run/secrets/db_password
      MARIADB_ROOT_PASSWORD_FILE: /run/secrets/db_root_password
    secrets: [db_password, db_root_password]
    volumes:
      - mariadb_data:/var/lib/mysql
      - ./db/init:/docker-entrypoint-initdb.d:ro
    networks: [backend]
    healthcheck:
      test: ["CMD", "healthcheck.sh", "--connect", "--innodb_initialized"]
      interval: 10s
      timeout: 5s
      retries: 5
      start_period: 30s

networks:
  frontend:
    driver: bridge
  backend:
    driver: bridge
    internal: true

volumes:
  mariadb_data:
    name: projetr_mariadb_data

secrets:
  db_password:
    file: ./secrets/db_password.txt
  db_root_password:
    file: ./secrets/db_root_password.txt
```

Key directives:

| Directive | Meaning |
|---|---|
| `image: …:1.27-alpine` / `:11.4` | Pinned versions for reproducibility (11.4 is a MariaDB LTS release) |
| `restart: unless-stopped` | Docker restarts the container if it exits or crashes, or after the daemon restarts, unless an admin stopped it on purpose |
| `ports: "8080:80"` | Publishes container port 80 on host port 8080. **This is the only published port.** |
| `:ro` mounts | Nginx gets the HTML and config read-only, so a compromised container can't modify them |
| `depends_on … service_healthy` | `web` starts only after `db` passes its healthcheck |
| `healthcheck` (web) | Every 15 s, `wget` requests `/health`. 3 failures mark it `unhealthy`. `127.0.0.1` avoids IPv6 `localhost` issues. |
| `healthcheck` (db) | The official image's `healthcheck.sh` checks that the server accepts connections and that InnoDB is initialized. `start_period: 30s` covers first-time initialization. |
| `*_FILE` variables | The MariaDB entrypoint reads each password from the file instead of an env value |
| `secrets:` | Mounts each secret file at `/run/secrets/<name>` inside the container only |
| no `ports:` on `db` | MariaDB is not reachable from the host or the LAN |
| `mariadb_data:/var/lib/mysql` | Database files live in a named volume, independent of the container's lifecycle |
| `./db/init:/docker-entrypoint-initdb.d` | SQL scripts that run **only** when the data directory is empty (first start) |
| `internal: true` | Private network: no external connectivity |

### 5.3 `nginx/default.conf`

```nginx
server {
    listen 80;
    server_name localhost;
    server_tokens off;
    add_header X-Content-Type-Options "nosniff" always;
    add_header X-Frame-Options "DENY" always;
    add_header Referrer-Policy "no-referrer" always;
    root  /usr/share/nginx/html;
    index index.html;
    location / { try_files $uri $uri/ =404; }
    location = /health { access_log off; default_type text/plain; return 200 "OK\n"; }
    location ~ /\. { deny all; }
}
```

* `server_tokens off` hides the Nginx version in headers and error pages.
* The security headers protect against MIME sniffing, clickjacking, and referrer leaks.
* `try_files` serves existing files and returns 404 for anything else.
* `/health` is a lightweight endpoint for the healthcheck, excluded from the access logs.
* `location ~ /\.` denies hidden files such as `.env` and `.git`.

### 5.4 `db/init/01-init.sql`

Creates the table `students(id, name, created_at)` and inserts one seed row. The MariaDB entrypoint runs it against `MARIADB_DATABASE` (`appdb`), and only during first-time initialization.

### 5.5 `html/index.html`

Part 1: a static page that describes the deployed architecture.

> **Updated:** since Part 2, `html/index.html` is the frontend of the **Student Management System**. It loads students from `GET /api/students`. Since Part 3 it can also add students (`POST`) and delete them (`DELETE`). It keeps the "projetR is running" status badge and a short architecture section. See §11.6 and §17. Test T1 in §6.3 below reflects the Part 1 page.

### 5.6 `.gitignore`

Contains `.env` and `secrets/`, so credentials are never committed. `.env.example` documents how to recreate them.

---

## 6. Deployment and tests

### 6.1 Validation

```bash
docker compose config --quiet && echo "compose.yaml VALID"
```
Output: `compose.yaml VALID`. I also checked that neither password string appears in the rendered `docker compose config` output: both were reported as *not present*.

### 6.2 Start

```bash
docker compose up -d
```
`-d` runs in the background. Output (excerpt):
```
Network projetr_frontend Created
Network projetr_backend Created
Volume projetr_mariadb_data Created
Container projetr-db Started
Container projetr-db Waiting
Container projetr-db Healthy
Container projetr-web Starting
Container projetr-web Started
```
This shows that `web` waited for `db` to become healthy before starting.

```bash
docker compose ps
```
```
NAME          IMAGE               SERVICE   STATUS                    PORTS
projetr-db    mariadb:11.4        db        Up 20 seconds (healthy)   3306/tcp
projetr-web   nginx:1.27-alpine   web       Up 9 seconds (healthy)    0.0.0.0:8080->80/tcp, [::]:8080->80/tcp
```
`3306/tcp` without `0.0.0.0:` means the port exists only inside the container network and is **not** published.

```bash
docker inspect -f '{{.Name}} restart={{.HostConfig.RestartPolicy.Name}} health={{.State.Health.Status}}' projetr-web projetr-db
```
```
/projetr-web restart=unless-stopped health=healthy
/projetr-db restart=unless-stopped health=healthy
```

The MariaDB logs confirm the init script ran on first start:
```
[Entrypoint]: running /docker-entrypoint-initdb.d/01-init.sql
[Entrypoint]: MariaDB init process done. Ready for start up.
mariadbd: ready for connections.
```
(The log also shows a warning: `io_uring_queue_init() failed with EPERM`. The kernel disables io_uring, so MariaDB falls back to its standard asynchronous I/O. It is harmless.)

### 6.3 Functional and security tests

| Test | Command | Actual result | Status |
|---|---|---|---|
| T1 Website | `curl -w "%{http_code}" http://localhost:8080/` | `HTTP 200`, `<h1>projetR is running</h1>`, headers `Server: nginx` (no version), `X-Frame-Options: DENY`, `X-Content-Type-Options: nosniff` | PASS |
| T2 Health endpoint | `curl http://localhost:8080/health` | `OK` | PASS |
| T3 Hidden files | `curl -w "%{http_code}" http://localhost:8080/.env` | `HTTP 403` | PASS |
| T4 DB not exposed | `docker port projetr-db` ; `bash -c '</dev/tcp/127.0.0.1/3306'` | no port mappings; `Connection refused` | PASS |
| T5 Networks | `docker network inspect projetr_backend` / `projetr_frontend` | `backend internal=true members=projetr-db projetr-web`; `frontend internal=false members=projetr-web` | PASS |
| T6 web → db on private network | `docker exec projetr-web nc -zv -w3 db 3306` | `db (172.21.0.2:3306) open` | PASS |
| T7 db has no external access | `docker exec projetr-db bash -c '</dev/tcp/1.1.1.1/80'` | `Network is unreachable` | PASS |
| T8 No passwords in env | `docker inspect projetr-db -f '{{range .Config.Env}}…'` | only `MARIADB_PASSWORD_FILE=/run/secrets/db_password` and `MARIADB_ROOT_PASSWORD_FILE=/run/secrets/db_root_password` | PASS |
| T9 App login + seed data | `mariadb -u appuser -p"$(cat /run/secrets/db_password)" appdb -e "SELECT * FROM students"` | `1  Initial seed row  2026-11-28 10:06:25` | PASS |
| T10 Wrong password rejected | `mariadb -uappuser -pwrong appdb` | `ERROR 1045 (28000): Access denied for user 'appuser'@'localhost'` | PASS |

### 6.4 T11: Restart policy

To simulate a crash, nginx was stopped from **inside** the container. A `docker stop` would count as a deliberate stop, which `unless-stopped` respects.

```bash
docker exec projetr-web nginx -s stop
sleep 6
docker inspect -f '{{.RestartCount}}' projetr-web
```
Result: `RestartCount before=0 after=1`, `status=running`, website `HTTP 200`. Docker restarted the container automatically. **PASS**

---

## 7. Persistence test (`docker compose down` → `docker compose up -d`)

1. **Insert a unique marker row:**
   ```sql
   INSERT INTO students(name) VALUES('persistence-test-1795860431');
   ```
   ```
   1  Initial seed row              2026-11-28 10:06:25
   2  persistence-test-1795860431   2026-11-28 10:07:11
   ```
   Volume creation time: `2026-11-28T10:06:18Z`.

2. **Stop and remove the stack** (no `-v`, so volumes are kept):
   ```bash
   docker compose down
   ```
   ```
   Container projetr-db Removed
   Network projetr_frontend Removed
   Network projetr_backend Removed
   ```
   After this, `docker compose ps -a` lists no containers, but `docker volume ls` still shows `projetr_mariadb_data`.

3. **Recreate the stack:**
   ```bash
   docker compose up -d --wait
   ```
   `--wait` blocks until the services are healthy: `projetr-db Healthy`, `projetr-web Healthy`.

4. **Check the data:**
   ```
   1  Initial seed row              2026-11-28 10:06:25
   2  persistence-test-1795860431   2026-11-28 10:07:11
   ```
   * `SELECT COUNT(*) … WHERE name='persistence-test-1795860431'` → `1`
   * The volume creation time is still `2026-11-28T10:06:18Z`, so the volume was reused, not recreated.
   * The new container's logs contain **0** "running /docker-entrypoint-initdb.d" lines, so MariaDB found the existing data and skipped initialization.

**Result: PASS.** The data survived the containers being destroyed and recreated.

> ⚠️ `docker compose down -v` would **delete** the volume and all data. It was not used.

---

## 8. Useful commands

| Command | Purpose |
|---|---|
| `docker compose up -d` | Create/start the stack in the background |
| `docker compose ps` | Status and health of the services |
| `docker compose logs -f db` | Follow the database logs |
| `docker compose down` | Stop and remove containers and networks (keeps data) |
| `docker exec -it projetr-db sh -c 'mariadb -u"$MARIADB_USER" -p"$(cat /run/secrets/db_password)" "$MARIADB_DATABASE"'` | Interactive SQL shell |

---

## 9. Security summary

* Only port 8080 (HTTP) is published. MariaDB is reachable only on an internal Docker network.
* The database container has no outbound Internet access.
* Passwords are randomly generated and delivered as Docker secrets. They don't appear in `compose.yaml`, `.env`, `docker inspect`, or git.
* Config and content are mounted read-only into Nginx. The Nginx version is hidden, security headers are set, and dotfiles are denied.
* The application uses a dedicated non-root DB account (`appuser`) limited to `appdb`.

**Possible improvements:** HTTPS with TLS certificates on Nginx, CPU and memory limits (`deploy.resources`), and regular volume backups (`mariadb-dump`).

---
---

# Part 2: Student Management application (Nginx → Flask → MariaDB)

**Goal:** turn the static site into a small three-tier application and show how Docker containers communicate. The existing database, volume, secrets and private network were **kept as they were**.

## 10. New architecture

```
 Browser ──► http://localhost:8080
                  │  (only published port)
          ┌───────▼─────────────────────┐
          │ web: Nginx                   │  "/"     → static html/index.html
          │ nginx:1.27-alpine            │  "/api/" → reverse proxy to backend:5000
          └───────┬─────────────────────┘
                  │  private network "backend" (internal: true)
          ┌───────▼─────────────────────┐
          │ backend: Flask + gunicorn    │  GET /api/health, GET /api/students
          │ projetr-backend (built)      │  port 5000, NOT published
          └───────┬─────────────────────┘
                  │  same private network, host name "db"
          ┌───────▼─────────────────────┐
          │ db: MariaDB 11.4             │  port 3306, NOT published
          └───────┬─────────────────────┘
                  │
     named volume projetr_mariadb_data → /var/lib/mysql   (unchanged)
```

### 10.1 Role of each container

| Container | Role | Networks | Published port |
|---|---|---|---|
| `projetr-web` (Nginx) | Serves the HTML/JS frontend and is the **single entry point**. Forwards `/api/...` to Flask (reverse proxy). | `frontend`, `backend` | `8080 → 80` |
| `projetr-backend` (Flask) | Application logic: receives API requests, queries MariaDB, returns JSON | `backend` only | none |
| `projetr-db` (MariaDB) | Stores the `students` table on the persistent volume | `backend` only | none |

### 10.2 How the containers communicate

1. The **browser** loads `http://localhost:8080/`. Docker forwards host port 8080 to Nginx port 80, and Nginx returns `index.html`.
2. JavaScript in the page calls `fetch("/api/students")`. This is the same origin, so there are no CORS issues, and the browser **never talks to Flask or MariaDB directly**.
3. **Nginx** matches `location /api/` and proxies the request to `http://backend:5000`. `backend` is the **Compose service name**. Docker's embedded DNS server (`127.0.0.11`) resolves it to the Flask container's IP on the private network.
4. **Flask** (`app.py`) opens a MariaDB connection to host **`db`** (also a service name resolved by Docker DNS) on port 3306. It logs in with `appuser` and the password read from the secret file, runs `SELECT id, name FROM students`, and returns JSON.
5. Nginx passes the JSON back to the browser, and the page renders the table.

> Note: `backend` is both the **network** name (from Part 1) and the **service** name (requested for Part 2). Compose keeps networks and services in separate namespaces, so this is valid. The DNS name `backend` refers to the Flask container.

## 11. New and modified files

```
projetR/
├── backend/               NEW
│   ├── Dockerfile
│   ├── requirements.txt
│   └── app.py
├── compose.yaml           MODIFIED (new "backend" service; web now depends on backend)
├── nginx/default.conf     MODIFIED (new /api/ reverse-proxy block)
├── html/index.html        MODIFIED (Student Management UI)
└── (db/init, .env, secrets/, volume: unchanged)
```

### 11.1 `backend/requirements.txt`

```
Flask==3.1.3
mysql-connector-python==9.7.0
gunicorn==23.0.0
```
* **Flask** is the web framework.
* **mysql-connector-python** is the official MySQL/MariaDB driver for Python.
* **gunicorn** is a production WSGI server. Flask's built-in server is meant for development only.
* Exact versions are pinned so that every rebuild produces the same image. These are the versions pip installed in the first build.

### 11.2 `backend/app.py`

* `read_db_password()` reads the password from the file named in `DB_PASSWORD_FILE` (`/run/secrets/db_password`). **No credential is written in the code.**
* `get_db_connection()` connects to `DB_HOST` (`db`), `DB_PORT`, `DB_USER` and `DB_NAME`, all taken from environment variables, with a 5 s timeout.
* `GET /api/health` returns `{"status":"ok","service":"backend"}`. It shows Flask is running and is used by the healthcheck. It deliberately does **not** depend on the database.
* `GET /api/students` runs `SELECT id, name FROM students ORDER BY id` and returns `{"count": n, "students": [...]}`. The connection is always closed (`finally`).
* If the database is unavailable, the endpoint catches `mysql.connector.Error`, logs the real error in the container log, and returns **HTTP 503** `{"error":"Database unavailable"}`, so internal details are not leaked to the client.

### 11.3 `backend/Dockerfile`

| Instruction | Purpose |
|---|---|
| `FROM python:3.12-slim` | Small official Python base image |
| `ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1` | No `.pyc` files; logs appear immediately in `docker logs` |
| `COPY requirements.txt` → `RUN pip install` | Dependencies installed in their own layer, so changing `app.py` doesn't reinstall them (layer caching) |
| `COPY app.py .` | Application code |
| `RUN useradd … appuser` / `USER appuser` | The process runs as an **unprivileged user** (UID 10001), not root |
| `EXPOSE 5000` | Documents the internal port. It does **not** publish it. |
| `CMD ["gunicorn", "--bind", "0.0.0.0:5000", "--workers", "2", …, "app:app"]` | Starts 2 gunicorn workers serving the `app` object from `app.py` |

> The `backend` network is `internal: true`, so a running container on it cannot reach the Internet. That doesn't matter here: `pip install` runs during the **image build**, which uses the normal build network.

### 11.4 `compose.yaml`: new `backend` service

```yaml
  backend:
    build: ./backend
    image: projetr-backend:latest
    container_name: projetr-backend
    restart: unless-stopped
    environment:
      DB_HOST: db
      DB_PORT: "3306"
      DB_NAME: ${MARIADB_DATABASE}
      DB_USER: ${MARIADB_USER}
      DB_PASSWORD_FILE: /run/secrets/db_password
    secrets:
      - db_password
    networks:
      - backend
    depends_on:
      db:
        condition: service_healthy
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5000/api/health', timeout=3)"]
      interval: 15s
      timeout: 5s
      retries: 3
      start_period: 10s
```
* `build: ./backend` builds the image from `backend/Dockerfile`, and `image:` names the result.
* **No `ports:`**, so Flask is reachable only from containers on the `backend` network.
* `${MARIADB_DATABASE}` and `${MARIADB_USER}` come from the **existing `.env`**, and `db_password` is the **existing secret**. Both MariaDB and Flask use the same values, which avoids duplication.
* **Healthcheck:** the slim image has no `curl`, so Python's built-in `urllib` calls `/api/health`. An HTTP error or timeout raises an exception, which gives a non-zero exit code and marks the container unhealthy.
* **Startup order:** `depends_on … service_healthy` creates the chain **db (healthy) → backend (healthy) → web**.

Change to `web`: `depends_on` now points to `backend` (service_healthy) instead of `db`. `db` itself is still started first because `backend` depends on it. **The `db` service, the volume, the secrets and the networks were not modified.**

### 11.5 `nginx/default.conf`: reverse proxy

```nginx
resolver 127.0.0.11 valid=10s ipv6=off;
location /api/ {
    set $flask_upstream http://backend:5000;
    proxy_pass $flask_upstream;
    proxy_set_header Host              $host;
    proxy_set_header X-Real-IP         $remote_addr;
    proxy_set_header X-Forwarded-For   $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_connect_timeout 5s;
    proxy_read_timeout    15s;
}
```
* `location /api/` matches every request whose path starts with `/api/`.
* `proxy_pass` forwards the request **with its full path** (e.g. `/api/students`) to Flask.
* `resolver 127.0.0.11` plus a **variable** in `proxy_pass` makes Nginx re-resolve `backend` through Docker DNS (cached for 10 s). Without it, Nginx resolves the name only once at startup and would keep a stale IP if the Flask container were recreated. Test T13 shows this working.
* The `proxy_set_header` lines pass the original client information to Flask.
* The timeouts keep a slow or unavailable backend from hanging requests.

### 11.6 `html/index.html`: frontend

* Title **Student Management System**, with the original **"projetR is running"** kept as a status line.
* Three UI states:
  * a blue **"Loading students…"** box (shown first);
  * a **table** (ID, Name) filled from the API;
  * a red **error box** if `fetch` fails or the HTTP status is not 2xx (e.g. 503 from Flask or 502 from Nginx).
* Data comes **only** from `fetch("/api/students")`, never directly from MariaDB.
* Cells are filled with `textContent` rather than `innerHTML`, so a student name containing HTML cannot inject code (XSS protection).

## 12. Commands used

| Step | Command | Explanation |
|---|---|---|
| Inspect | `cat compose.yaml nginx/default.conf …`, `docker compose ps`, `docker network inspect projetr_backend`, `docker volume inspect projetr_mariadb_data` | Understand the current state before changing anything |
| Validate | `docker compose config --quiet` | Parse and check `compose.yaml` |
| Check Nginx syntax | `docker run --rm -v "$PWD/nginx/default.conf:/etc/nginx/conf.d/default.conf:ro" --add-host backend:127.0.0.1 nginx:1.27-alpine nginx -t` | Test the new config in a throw-away container (`--add-host` stands in for the `backend` name) |
| Build | `docker compose build backend` | Build the Flask image |
| Inspect image | `docker run --rm projetr-backend:latest pip list` / `id` | Check installed versions and the non-root user |
| Preview | `docker compose up -d --dry-run` | Show what Compose *would* do without doing it |
| Start | `docker compose up -d --wait` | Create the new container and wait until all services are healthy |
| Reload Nginx | `docker compose restart web` | Nginx reads its config only at startup, and the bind-mounted file had changed |
| Status | `docker compose ps`, `docker inspect -f '{{.State.Health.Status}}' …` | Health and restart policy |
| Logs | `docker compose logs web` / `backend` | Follow one request through the chain |

## 13. Test results (actual output)

### 13.1 Validation and build

* `docker compose config --quiet` → `compose.yaml VALID`. Neither password value appears in the rendered config.
* `nginx -t` → `syntax is ok` / `test is successful`.
* Build → `Image projetr-backend:latest Built`. Installed: `Flask 3.1.3`, `gunicorn 23.0.0`, `mysql-connector-python 9.7.0`. `id` → `uid=10001(appuser)`.
* `docker compose up -d --dry-run` → `projetr-db Running` (no recreation), `projetr-backend Creating`.

### 13.2 Containers healthy

```
NAME              IMAGE                    SERVICE   STATUS                    PORTS
projetr-backend   projetr-backend:latest   backend   Up 13 seconds (healthy)   5000/tcp
projetr-db        mariadb:11.4             db        Up 13 minutes (healthy)   3306/tcp
projetr-web       nginx:1.27-alpine        web       Up 6 seconds (healthy)    0.0.0.0:8080->80/tcp, [::]:8080->80/tcp
```
```
/projetr-web     restart=unless-stopped health=healthy
/projetr-backend restart=unless-stopped health=healthy
/projetr-db      restart=unless-stopped health=healthy started=2026-11-28T10:07:13Z
```
The database container kept its earlier start time, so it was **not** recreated by the deployment.

### 13.3 Functional, security and error tests

| Test | Command | Actual result | Status |
|---|---|---|---|
| T1 Homepage | `curl http://localhost:8080/` | `HTTP 200`, `<h1>Student Management System</h1>`, `projetR is running`, `Loading students` | PASS |
| T2 Health | `curl http://localhost:8080/api/health` | `{"service":"backend","status":"ok"}` `[HTTP 200]` | PASS |
| T3 Students | `curl http://localhost:8080/api/students` | `{"count":2,"students":[{"id":1,"name":"Initial seed row"},{"id":2,"name":"persistence-test-1795860431"}]}` `[HTTP 200]` | PASS |
| T4 Same as DB | `mariadb … -e 'SELECT id, name FROM students'` in `projetr-db` | `1 Initial seed row`, `2 persistence-test-1795860431` (identical to T3) | PASS |
| T5 Live data from MariaDB | `INSERT INTO students(name) VALUES('Flask-API-check-1795861245')` directly in MariaDB, then `curl /api/students` | API immediately returned `"name":"Flask-API-check-1795861245"` | PASS |
| T6 Request path | `docker compose logs web` / `backend` | Nginx: `"GET /api/students HTTP/1.1" 200`. Flask (gunicorn): `172.20.0.3 … "GET /api/students HTTP/1.0" 200`. `172.20.0.3` is **Nginx's IP on the `projetr_backend` network** (`docker inspect` → `projetr_backend=172.20.0.3`), so Browser → Nginx → Flask is confirmed. | PASS |
| T7 No DB/Flask ports on host | `docker port …`; `bash -c '</dev/tcp/127.0.0.1/3306'` and `/5000` | `projetr-db:` (none), `projetr-backend:` (none), `projetr-web: 80/tcp -> 0.0.0.0:8080`; host 3306 **refused**, host 5000 **refused** | PASS |
| T8 Private network | `docker network inspect projetr_backend` | `internal=true members=projetr-backend projetr-db projetr-web` | PASS |
| T9 No password in env | `docker inspect projetr-backend` (Env) | `DB_HOST=db`, `DB_PORT=3306`, `DB_NAME=appdb`, `DB_USER=appuser`, `DB_PASSWORD_FILE=/run/secrets/db_password` (no password value) | PASS |
| T10 Unknown API route | `curl /api/nope` | `HTTP 404` | PASS |
| T11 DB unavailable | `docker compose stop db` (container and volume kept), then `curl /api/students` | `{"error":"Database unavailable"}` `[HTTP 503]`. `/api/health` still `200`. Flask log: `Database error: 2005 (HY000): Unknown MySQL server host 'db'` | PASS |
| T12 DB recovery | `docker compose start db` → healthy → `curl /api/students` | `HTTP 200`, 3 students | PASS |
| T13 Flask unavailable | `docker compose stop backend` → `curl /api/students` → `docker compose start backend` | `HTTP 502` from Nginx while stopped; `HTTP 200` after restart **without restarting Nginx** (proves the `resolver` setting works) | PASS |

In T11 and T13 the page's JavaScript treats any non-2xx response as a failure and shows the red message *"Unable to load students: the API or the database is unavailable."*

### 13.4 Persistence test (Part 2)

```bash
docker compose down        # NO -v: the volume is kept
docker compose up -d --wait
```
| Check | Before | After |
|---|---|---|
| Volume `projetr_mariadb_data` CreatedAt | `2026-11-28T10:06:18Z` | `2026-11-28T10:06:18Z` (same volume, never recreated) |
| `GET /api/students` | `{"count":3,"students":[{"id":1,"name":"Initial seed row"},{"id":2,"name":"persistence-test-1795860431"},{"id":3,"name":"Flask-API-check-1795861245"}]}` | byte-for-byte **IDENTICAL** |

* `down` removed `projetr-web`, `projetr-backend`, `projetr-db` and both networks. `docker volume ls` still listed `projetr_mariadb_data`.
* `up -d --wait` started them in dependency order: `projetr-db Healthy` → `projetr-backend Healthy` → `projetr-web Healthy`.
* `docker compose logs db | grep -c 'running /docker-entrypoint-initdb.d'` → `0`. MariaDB reused the existing data and did not re-initialize.
* The unrelated `ai-chatbot-dev` container was still `Up` during the whole test.

**Result: PASS.**

## 14. Security summary (Part 2)

* Still **only one published port (8080)**. Flask (5000) and MariaDB (3306) are reachable only on the internal Docker network.
* Flask reuses the existing Docker secret. No password appears in code, image, `compose.yaml`, `.env` or `docker inspect`.
* The Flask container runs as a non-root user. Database errors are logged internally but not returned to clients.
* The frontend uses `textContent` to prevent HTML injection.
* **Possible improvement:** put Nginx and Flask on one network and Flask and MariaDB on another, so Nginx could not reach the database at all. At the moment, all three share the existing `backend` network, as the assignment requires.

---
---

# Part 3: Create and delete students (full CRUD-style API)

**Goal:** extend the existing application (no rebuild from scratch) so users can **add** and **delete** students from the web page.

**Files changed in Part 3:** `backend/app.py` (extended) and `html/index.html` (redesigned).
**Unchanged:** `compose.yaml`, `nginx/default.conf`, `.env`, `secrets/`, the `db` service and the volume `projetr_mariadb_data`.

> `nginx/default.conf` needed no change: `location /api/ { proxy_pass … }` already forwards **every HTTP method** (GET, POST, DELETE…) with its body to Flask.

## 15. API endpoints

| Method | URL | Request body | Success response | Error responses |
|---|---|---|---|---|
| GET | `/api/health` | – | `200 {"status":"ok","service":"backend"}` | – |
| GET | `/api/students` | – | `200 {"count":n,"students":[{"id":..,"name":..}]}` | `503` DB unavailable |
| **POST** | `/api/students` | JSON `{"name":"Alice Martin"}` | `201 {"id":4,"name":"Alice Martin"}` | `400` invalid name / invalid JSON, `415` body not JSON, `413` body > 16 KB, `503` DB unavailable |
| **PUT** *(Part 4)* | `/api/students/<id>` | JSON `{"name":"Alice Dupont"}` | `200 {"id":3,"name":"Alice Dupont"}` | `400` invalid name / invalid JSON, `415` body not JSON, `413` body > 16 KB, `404` student does not exist, `503` DB unavailable |
| **DELETE** | `/api/students/<id>` | – | `200 {"id":5,"message":"Student 5 deleted."}` | `404` student does not exist, `503` DB unavailable |

Status codes used:
* **201 Created** is the standard answer when a new resource is created.
* **400 Bad Request** means the client sent invalid data.
* **404 Not Found** means there is no student with this id. A non-numeric id (`/api/students/abc`) also gives 404, because the route only accepts integers (`<int:student_id>`).
* **405 Method Not Allowed** means the method isn't supported, e.g. `PATCH`. *(In Part 3 the example was `PUT`; since Part 4, `PUT` is supported. See §25.)*
* **415 Unsupported Media Type** means the body is not JSON.
* **503 Service Unavailable** means the database can't be reached.

All errors, including 404, 405 and 413, are returned as **JSON** `{"error": "..."}`, so the frontend can always display the message.

## 16. Backend code explained (`backend/app.py`)

### 16.1 Input validation: `validate_name(data)`

```python
NAME_MAX_LENGTH = 100   # same size as the column: name VARCHAR(100)

def validate_name(data):
    if not isinstance(data, dict) or "name" not in data:
        return None, "The field 'name' is required."
    name = data["name"]
    if not isinstance(name, str):
        return None, "The field 'name' must be text."
    name = name.strip()
    if not name:
        return None, "The name cannot be empty."
    if len(name) > NAME_MAX_LENGTH:
        return None, f"The name must be at most {NAME_MAX_LENGTH} characters."
    return name, None
```
* Validation happens **on the server**. Browser checks can be bypassed (e.g. with `curl`), so they are only for convenience.
* `strip()` removes leading and trailing spaces, so `"   "` counts as empty and `"  Alice Martin  "` is saved as `"Alice Martin"`.
* The maximum of 100 matches the database column `VARCHAR(100)`.
* The function returns either the clean name or an error message. This keeps the route short and easy to read.

### 16.2 Create: `POST /api/students`

```python
@app.post("/api/students")
def create_student():
    if not request.is_json:
        return jsonify(error="The request body must be JSON."), 415
    data = request.get_json(silent=True)
    if data is None:
        return jsonify(error="The request body is not valid JSON."), 400

    name, error = validate_name(data)
    if error:
        return jsonify(error=error), 400

    try:
        conn = get_db_connection()
        try:
            cursor = conn.cursor()
            cursor.execute("INSERT INTO students (name) VALUES (%s)", (name,))
            conn.commit()
            new_id = cursor.lastrowid
        finally:
            conn.close()
    except mysql.connector.Error as err:
        return database_error(err)

    return jsonify(id=new_id, name=name), 201
```
Step by step:
1. `request.is_json` checks the `Content-Type: application/json` header. Requiring JSON also blocks simple cross-site HTML form posts, because a browser form cannot send JSON.
2. `get_json(silent=True)` parses the body and returns `None` instead of crashing if the JSON is malformed.
3. The name is validated (16.1).
4. **Parameterized query:** `"INSERT INTO students (name) VALUES (%s)", (name,)`. The SQL text and the value are sent **separately** to the driver, which escapes the value. The name is **never** concatenated into the SQL string, so SQL injection is impossible (test P9 proves this).
5. `conn.commit()` makes the insert permanent. Without it, the change would be discarded when the connection closes.
6. `cursor.lastrowid` is the id generated by `AUTO_INCREMENT`.
7. `finally: conn.close()` always closes the connection, even if an error occurs.
8. Any `mysql.connector.Error` goes to `database_error()`, which logs the real error and returns a generic `503`.

### 16.3 Delete: `DELETE /api/students/<id>`

```python
@app.delete("/api/students/<int:student_id>")
def delete_student(student_id):
    ...
            cursor.execute("DELETE FROM students WHERE id = %s", (student_id,))
            conn.commit()
            deleted_rows = cursor.rowcount
    ...
    if deleted_rows == 0:
        return jsonify(error=f"Student {student_id} does not exist."), 404
    return jsonify(message=f"Student {student_id} deleted.", id=student_id), 200
```
* `<int:student_id>` is a Flask converter. Only integers match, and Flask converts the value to a Python `int`.
* The `DELETE` is also **parameterized** (`%s`).
* `cursor.rowcount` is the number of rows deleted. If it is `0`, no student had this id, so the API returns **404**.

### 16.4 Other additions

* `database_error(err)` is a shared helper used by all routes. It writes the real error to the container log (`docker compose logs backend`) and returns only `{"error":"Database unavailable"}` with a 503.
* `app.config["MAX_CONTENT_LENGTH"] = 16 * 1024` makes Flask reject very large bodies with 413.
* The JSON error handlers for 404, 405 and 413 keep the API consistent.

## 17. Frontend code explained (`html/index.html`)

> **Updated (Part 4):** each row now also has an **Edit** button. See §26.

### 17.1 Layout and design

* **Header:** title *Student Management System* and a green **"projetR is running"** status badge (the original identity is kept).
* **Dashboard row:** a *Total students* counter card and an *Add a student* form card.
* **Students card:** a professional table (ID, Name, Actions) with a **Delete** button on each row, a hover effect, and an empty-state message.
* **Messages:** a green success banner and a red error banner (`role="status"` for screen readers) that hide after 5 s. A blue loading message appears while the data is fetched.
* **Architecture card:** short descriptions of Nginx, Flask and MariaDB, plus the flow *Browser → Nginx → Flask → MariaDB*.
* **Responsive:** CSS grid. Under 680 px wide (`@media (max-width: 680px)`) the cards stack in one column, and the table scrolls horizontally if needed (`overflow-x: auto`).
* Colors are kept in CSS variables (`--primary`, `--danger`, …) so the theme is easy to change.

### 17.2 How the frontend communicates with Flask

The page never talks to Flask or MariaDB directly. It sends HTTP requests to **its own origin** (`localhost:8080`), and Nginx forwards `/api/...` to Flask on the private network.

```
Browser (JavaScript fetch) ──HTTP──► Nginx :80 ──proxy_pass──► Flask :5000 ──SQL──► MariaDB :3306
                           ◄──JSON──           ◄──JSON──                ◄──rows──
```

All calls go through one helper:
```js
async function callApi(url, options = {}) {
  const response = await fetch(url, options);
  let data = {};
  try { data = await response.json(); } catch (e) { /* e.g. 502 page from Nginx */ }
  if (!response.ok) {
    throw new Error(data.error || "The server answered with HTTP " + response.status);
  }
  return data;
}
```
If the status is not 2xx, the Flask error message (e.g. *"The name cannot be empty."*) is thrown and shown in the red banner.

**Read:** `loadStudents()` calls `GET /api/students`, builds the rows and updates the counter.

**Create:**
```js
form.addEventListener("submit", async (event) => {
  event.preventDefault();                      // no page reload
  ...
  const student = await callApi("/api/students", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name: name }),
  });
  tableBody.appendChild(createRow(student));   // add the row returned by Flask
  ...
});
```
* `preventDefault()` stops the browser's normal form submission (which would reload the page).
* The new row is built from the **JSON returned by Flask** (with the real id from MariaDB), so the table updates **without refreshing**.
* The button shows *"Adding…"* and is disabled during the request, so it can't be clicked twice.

**Delete:**
```js
if (!confirm('Delete student "' + student.name + '" (ID ' + student.id + ')?')) return;
await callApi("/api/students/" + encodeURIComponent(student.id), { method: "DELETE" });
row.remove();
```
* `confirm()` asks the user first. *Cancel* sends nothing.
* The row is removed from the page **only after** Flask confirms the deletion. If Flask answers 404 or 503, the row stays and the error is displayed.

**XSS protection:** rows are built with `document.createElement` and `textContent`, never by inserting names into `innerHTML`. A name such as `<script>…</script>` is therefore shown as text and never executed.

## 18. How Flask modifies MariaDB

| Action | SQL executed by Flask | Notes |
|---|---|---|
| List | `SELECT id, name FROM students ORDER BY id` | read only |
| Create | `INSERT INTO students (name) VALUES (%s)` + `COMMIT` | `id` from `AUTO_INCREMENT`, `created_at` filled by MariaDB's `DEFAULT CURRENT_TIMESTAMP` |
| Delete | `DELETE FROM students WHERE id = %s` + `COMMIT` | `rowcount` = 0 → 404 |

* Flask connects as `appuser`, which only has privileges on `appdb`, with the password read from the **existing Docker secret** `/run/secrets/db_password`.
* MariaDB writes the change to `/var/lib/mysql`, which is the **named volume** `projetr_mariadb_data`. That is why the changes survive container restarts and recreation.
* **Why id 5 is missing:** `AUTO_INCREMENT` never reuses ids after a deletion. After student 5 was deleted, the next student received id 6. This is normal and prevents confusion between old and new records.

## 19. Commands used (Part 3)

| Command | Purpose |
|---|---|
| `cat backend/app.py nginx/default.conf compose.yaml …` | Inspect the existing project |
| `docker exec projetr-db sh -c 'mariadb … -e "DESCRIBE students"'` | Check the table structure (name is `VARCHAR(100)`) |
| `docker run --rm -v "$PWD/backend/app.py:/tmp/app.py:ro" python:3.12-slim python -m py_compile /tmp/app.py` | Python syntax check in a throw-away container |
| `docker compose build backend` | Rebuild the Flask image (the code is copied into the image) |
| `docker compose up -d --dry-run` | Preview: only `projetr-backend` would be recreated; `db` and `web` keep running |
| `docker compose up -d --wait` / `docker compose up -d --build --wait backend` | Apply: recreate the backend container and wait until healthy |
| `curl -X POST -H 'Content-Type: application/json' -d '{"name":"…"}' http://localhost:8080/api/students` | Create a student through Nginx |
| `curl -X DELETE http://localhost:8080/api/students/<id>` | Delete a student through Nginx |
| `docker compose stop db` / `docker compose start db` | Simulate a database failure (container and volume kept) |
| `docker compose restart` | Restart all 3 containers |
| `docker compose down` (no `-v`) / `docker compose up -d --wait` | Remove and recreate containers and networks, keeping the volume |

`html/index.html` is bind-mounted read-only into Nginx, so the new page was served immediately without restarting Nginx.

## 20. Test results (actual output)

All API tests were run with `curl` against `http://localhost:8080/api/...`, through Nginx, the same path the browser uses.

### 20.1 Deployment

* `py_compile` → `app.py syntax OK`. `docker compose config --quiet` → `compose VALID`. Build → `Image projetr-backend:latest Built`.
* `up -d --dry-run`: `projetr-backend Recreate`, `projetr-db Running`, `projetr-web Running`.
* After deployment: `projetr-backend`, `projetr-db` and `projetr-web` all `(healthy)`.

### 20.2 Read and create

| # | Request | Actual response | Status |
|---|---|---|---|
| P1 | `GET /api/students` | `{"count":3,"students":[{"id":1,"name":"Initial seed row"},{"id":2,"name":"persistence-test-1795860431"},{"id":3,"name":"Flask-API-check-1795861245"}]}` `[HTTP 200]` | PASS |
| P2 | `POST {"name":"  Alice Martin  "}` | `{"id":4,"name":"Alice Martin"}` `[HTTP 201]` (spaces trimmed) | PASS |
| P3 | `POST {"name":""}` | `{"error":"The name cannot be empty."}` `[HTTP 400]` | PASS |
| P4 | `POST {"name":"     "}` | `{"error":"The name cannot be empty."}` `[HTTP 400]` | PASS |
| P5 | `POST {}` | `{"error":"The field 'name' is required."}` `[HTTP 400]` | PASS |
| P6 | `POST {"name":123}` | `{"error":"The field 'name' must be text."}` `[HTTP 400]` | PASS |
| P7 | `POST` name of 101 characters | `{"error":"The name must be at most 100 characters."}` `[HTTP 400]` | PASS |
| P8 | `POST` body `not json` with JSON content type | `{"error":"The request body is not valid JSON."}` `[HTTP 400]` | PASS |
| P8b | `POST -d 'name=Bob'` (form, not JSON) | `{"error":"The request body must be JSON."}` `[HTTP 415]` | PASS |
| P9 | **SQL injection:** `POST {"name":"Robert'); DROP TABLE students;--"}` | `{"id":5,"name":"Robert'); DROP TABLE students;--"}` `[HTTP 201]`. `SHOW TABLES` still lists `students`. The text was stored as a plain name, not executed. | PASS |

Note on P8: the first version of the code answered *"The field 'name' is required."* for malformed JSON. That was correct as a status but unclear as a message, so an explicit `data is None` check was added, the backend was rebuilt, and the test was re-run with the result above.

### 20.3 Delete

| # | Request | Actual response | Status |
|---|---|---|---|
| D1 | `DELETE /api/students/5` (existing; MariaDB showed `5  Robert'); DROP TABLE students;--`) | `{"id":5,"message":"Student 5 deleted."}` `[HTTP 200]`. MariaDB: `rows_with_id_5 = 0` | PASS |
| D2 | `DELETE /api/students/5` again | `{"error":"Student 5 does not exist."}` `[HTTP 404]` | PASS |
| D3 | `DELETE /api/students/999999` | `{"error":"Student 999999 does not exist."}` `[HTTP 404]` | PASS |
| D4 | `DELETE /api/students/abc` | `{"error":"Not found."}` `[HTTP 404]` | PASS |
| D5 | `PUT /api/students` | `{"error":"Method not allowed."}` `[HTTP 405]` | PASS |

### 20.4 Changes really saved in MariaDB

Direct query in the database container, compared with the API:
```
id  name                          created_at
1   Initial seed row              2026-11-28 10:06:25
2   persistence-test-1795860431   2026-11-28 10:07:11
3   Flask-API-check-1795861245    2026-11-28 10:20:45
4   Alice Martin                  2026-11-28 10:28:00
```
`GET /api/students` → `{"count":4,"students":[…ids 1,2,3,4… "Alice Martin"]}`, identical. The row created via POST (id 4) is in MariaDB, and the deleted row (id 5) is gone.

The logs show each request going through the chain:
```
web     : 172.21.0.1 - - "DELETE /api/students/999999 HTTP/1.1" 404 43
backend : 172.20.0.4 - - "DELETE /api/students/999999 HTTP/1.0" 404 43
```
`172.20.0.4` is Nginx's address on `projetr_backend` (`docker inspect` → `projetr_backend=172.20.0.4`).

### 20.5 Database unavailable

With `docker compose stop db`:

| Request | Actual response |
|---|---|
| `POST {"name":"Should fail"}` | `{"error":"Database unavailable"}` `[HTTP 503]` |
| `DELETE /api/students/4` | `{"error":"Database unavailable"}` `[HTTP 503]` |

After `docker compose start db` (healthy again): `SELECT COUNT(*) … WHERE name='Should fail'` → `0`, so nothing was half-written. Student 4 still existed. **PASS**

### 20.6 Persistence after restarting containers

1. Created `POST {"name":"Persistence Check Student"}` → `{"id":6,…}` `[HTTP 201]`.
2. State before: `{"count":5,"students":[ids 1,2,3,4,6]}`.
3. `docker compose restart` (3 containers restarted) → `GET /api/students` **IDENTICAL**.
4. `docker compose down` (**no `-v`**; 5 objects removed: 3 containers + 2 networks; `volume kept: projetr_mariadb_data`) → `docker compose up -d --wait` (`projetr-db`, `projetr-backend`, `projetr-web` Healthy) → `GET /api/students` **IDENTICAL**.
5. The volume is still `CreatedAt 2026-11-28T10:06:18Z`, the same volume since Part 1.

Content in MariaDB at the end of this test (snapshot taken right after the down/up, before any browser use):
```
1  Initial seed row
2  persistence-test-1795860431
3  Flask-API-check-1795861245
4  Alice Martin
6  Persistence Check Student
```
**PASS.** Created data survived both a restart and a full down/up.

#### 20.6.1 Current database records (re-checked during the final documentation review)

`SELECT id, created_at, CHAR_LENGTH(name) FROM students ORDER BY id;` (read-only):

| id | created_at | Created by | How it was created |
|---|---|---|---|
| 1 | 2026-11-28 10:06:25 | `db/init/01-init.sql` | Seed row, first initialization (Part 1) |
| 2 | 2026-11-28 10:07:11 | Part 1 persistence test | SQL `INSERT` in the `db` container |
| 3 | 2026-11-28 10:20:45 | Part 2 test T5 | SQL `INSERT` in the `db` container |
| 4 | 2026-11-28 10:28:00 | Part 3 test P2 ("Alice Martin") | `curl -X POST /api/students` |
| 5 | (deleted) | Part 3 tests P9 / D1 | Created with `curl -X POST`, deleted with `curl -X DELETE` |
| 6 | 2026-11-28 10:28:45 | Part 3 persistence test | `curl -X POST /api/students` |
| **7** | 2026-11-28 10:34:20 | **User, through the web page in a browser** | Browser form → `POST /api/students` |
| **8** | 2026-11-28 10:34:27 | **User, through the web page in a browser** | Browser form → `POST /api/students` |
| 9, 10 | (deleted) | Manual browser test by the author (§20.8.3) | Created with the browser form (`POST`), then deleted with the **Delete** button (`DELETE`) |

* **Ids 7 and 8 were added through the browser after the automated Part 3 tests.** Their `created_at` values match, to the second, two browser requests in the Nginx access log: `10:34:20 "POST /api/students" 201` and `10:34:27 "POST /api/students" 201` (see §20.8.2).
* The names stored in ids 7 and 8 are personal names, so they are deliberately **not reproduced** in this report.
* Ids 7 and 8 were created **after** the persistence tests of §20.6. They have not been through a `down`/`up` cycle themselves, but they are stored in the same volume as the rows that were.
* Ids 9 and 10 were created and deleted during the manual browser test (§20.8.3). A read-only `SELECT` after the test confirms they are **no longer in MariaDB**. Ids 1–4 and 6–8 are unchanged.

### 20.7 Security checks (Part 3)

* `127.0.0.1:3306` and `127.0.0.1:5000` on the host → **refused**. Only `0.0.0.0:8080->80/tcp` (Nginx) is published.
* No credentials were added. Flask still uses `DB_PASSWORD_FILE=/run/secrets/db_password`.
* The unrelated `ai-chatbot-dev` container stayed `Up` during all tests.

### 20.8 Frontend

The frontend evidence comes in different kinds, which are kept separate below:
* §20.8.1 checked with `curl`;
* §20.8.2 browser requests found in the Nginx log;
* §20.8.3 manual browser test with screenshots;
* §20.8.4 still not verified.

#### 20.8.1 Checked with `curl` (page content only, no JavaScript executed)

`curl http://localhost:8080/` → `HTTP 200`. The served page contains the `<h1>Student Management System</h1>` header, the `projetR is running` badge, the form `id="add-form"` with the `Add Student` button, the `fetch` calls with `method: "POST"` and `method: "DELETE"`, `confirm(`, the responsive rule `@media (max-width: 680px)` and the architecture flow.

This proves the right page is served. It does **not** prove the JavaScript works, because `curl` does not run JavaScript.

#### 20.8.2 Browser activity observed in the Nginx access log

The automated tests ran in a terminal without a browser. The page was then used in a real browser by the project author, and the requests below were found afterwards in `docker compose logs web`. Requests whose user agent was a web browser (not `curl` or `wget`):

```
10:32:16  "GET / HTTP/1.1"              200    # page loaded
10:32:16  "GET /api/students HTTP/1.1"  200    # page's JavaScript fetched the list
10:34:20  "POST /api/students HTTP/1.1" 201    # Add Student form submitted
10:34:27  "POST /api/students HTTP/1.1" 201    # Add Student form submitted
```

What this proves:
* In a real browser, the page's JavaScript called `GET /api/students` immediately after loading.
* The **Add Student form** sent two `POST /api/students` requests through Nginx, and Flask answered **201 Created**.
* The two students were really stored in MariaDB as ids 7 and 8, with matching `created_at` times (§20.6.1).
* After the page load at 10:32:16 there is **no further `GET /`** in the log, which means the page was not reloaded while the two students were added. This matches the design (`event.preventDefault()` + `fetch`), but at that time the table updating on screen was **not visually observed** or recorded. The later manual test with screenshots is in §20.8.3.

Limitation: the Nginx log only covers the current `web` container, which was created during the Part 3 `down`/`up` at about 10:28. Browser activity before that time, if any, is not in the log.

#### 20.8.3 Manual browser test with screenshots (performed by the project author)

The project author tested the following operations by hand in a web browser at http://localhost:8080 and captured screenshots of each. The screenshots are kept by the author for the submitted report. They are not stored in the project folder.

| # | Operation tested in the browser | Result reported by the author | Screenshot | Server-side corroboration (Nginx access log, browser user agent) |
|---|---|---|---|---|
| B1 | **Adding a student** with the *Add Student* form | Student added | Yes | `10:49:25 "POST /api/students" 201` and `10:49:58 "POST /api/students" 201` |
| B2 | Clicking **Delete** on a row | The **confirmation dialog** (`confirm()`) is displayed | Yes | None possible: the dialog runs only in the browser, and no request is sent until the user confirms |
| B3 | **Confirming** the deletion | The student **disappears from the table** | Yes | `10:49:40 "DELETE /api/students/9" 200` and `10:50:03 "DELETE /api/students/10" 200`. A read-only `SELECT` afterwards shows ids 9 and 10 are no longer in MariaDB (§20.6.1). |

Additional observations from the same log:
* The test session starts with a page load at `10:48:26 "GET /" 304`. A 304 means the browser re-checked its cached copy of `index.html` and Nginx answered "not modified". It is followed by `"GET /api/students" 200`.
* There is **no further `GET /`** between 10:48:26 and the last DELETE at 10:50:03. The page was not reloaded during the adds and deletes, which matches the design (`fetch` + `row.remove()`).
* The log shows **two** add-then-delete cycles: id 9 (POST 10:49:25 → DELETE 10:49:40) and id 10 (POST 10:49:58 → DELETE 10:50:03). The log alone cannot tell which cycle each screenshot shows.

What this adds to the curl tests (D1–D5): the **Delete button, the confirmation dialog and the row disappearing from the table** are now verified in a real browser, and the DELETE requests the page sent were accepted by Flask (200) and applied in MariaDB.

#### 20.8.4 Not verified

These behaviors exist in the code (§17) but **have no recorded evidence**:

| Behavior | Status |
|---|---|
| Clicking **Cancel** in the confirmation dialog (the row should stay, and no request should be sent) | Not verified |
| Green **success** banner after adding or deleting | Not verified (not part of the reported browser test) |
| Red **error** banners in the page (e.g. empty name, database stopped, student already deleted) | Not visually observed. The API responses they display (400, 404, 503, 502) were tested with `curl`. |
| "Loading students…" message | Not visually observed |
| Responsive layout on a narrow screen | Not verified (only the CSS rule's presence was checked) |

To close these gaps, take the remaining screenshots listed in §23.

---
---

# Reference sections

## 21. Deployment from scratch

> **Status of this procedure:** every command below was executed at some point during this project (§6, §12, §19). However, the **complete sequence on an empty volume with the final three-service version has not been run**: since Part 1, the stack has only been started on the existing volume. Results below are therefore labeled **expected**, not recorded.

### 21.1 Prerequisites

| Requirement | Why | How to check |
|---|---|---|
| Docker Engine with the **Compose v2** plugin (`docker compose`, not `docker-compose`) | Runs the containers. Tested with Docker Engine 29.9.3 and Compose v5.7.0. | `docker --version` and `docker compose version` |
| A running Docker daemon. On Windows/WSL2: **Docker Desktop started**, with WSL integration enabled for the distribution | Without it every `docker` command fails (see §2) | `docker info --format '{{.ServerVersion}}'` |
| `openssl` | Generates random passwords | `openssl version` |
| `curl` | Tests the site and the API | `curl --version` |
| Host port **8080** free (or another port set in `WEB_PORT`) | Nginx is published on it | `ss -ltn \| grep ':8080' \|\| echo "8080 free"` |
| Internet access on the first start | Pulls `nginx:1.27-alpine`, `mariadb:11.4`, `python:3.12-slim`, and runs `pip install` during the build | – |
| The project files from §4, **without** `secrets/` and `.env` | Those two are local only and are never distributed | – |

### 21.2 Steps

```bash
# 1. Go to the project folder
cd ProjetCloud

# 2. Create the settings file from the template (non-secret values; edit WEB_PORT if 8080 is taken)
cp .env.example .env

# 3. Create the two secret files with random passwords
mkdir -p secrets && chmod 700 secrets
openssl rand -base64 24 | tr -d '\n' > secrets/db_root_password.txt
openssl rand -base64 24 | tr -d '\n' > secrets/db_password.txt
chmod 644 secrets/*.txt

# 4. Validate the Compose file
docker compose config --quiet && echo "compose.yaml VALID"

# 5. Build the Flask image and start all three services, waiting until they are healthy
docker compose up -d --build --wait

# 6. Check the status
docker compose ps
```

Explanation:

| Step | What it does |
|---|---|
| 2 | Compose reads `.env` automatically. It contains only names and ports, not passwords (§22). |
| 3 | `secrets/` is `700`, so other host users cannot open it. The files are `644` so the `mysql` (UID 999) and `appuser` (UID 10001) users inside the containers can read them (§4.1). `tr -d '\n'` keeps the newline out of the password. **Create these files only once, before the first start** (§21.4). |
| 4 | Parses `compose.yaml` and substitutes the `.env` values. Prints nothing and exits 0 if it is valid. |
| 5 | `--build` builds `projetcloud-backend` from `backend/Dockerfile`. On the first start Compose creates the networks `projetcloud_frontend` and `projetcloud_backend`, the volume `projetcloud_mariadb_data`, and the containers in the order **db → backend → web**, each one waiting for the previous one to be healthy. `--wait` returns once all are healthy. On an empty volume MariaDB initializes `appdb`, creates `appuser` with the secret passwords, and runs `db/init/01-init.sql`. |
| 6 | **Expected:** `projetcloud-db`, `projetcloud-backend`, `projetcloud-web` all `Up … (healthy)`. Only `projetcloud-web` shows `0.0.0.0:8080->80/tcp`. |

### 21.3 Checking the application

```bash
# Website served by Nginx
curl -s -o /dev/null -w "%{http_code}\n" http://localhost:8080/         # expected: 200

# Flask is running (through the Nginx reverse proxy)
curl -s http://localhost:8080/api/health                                # expected: {"service":"backend","status":"ok"}

# Students read from MariaDB (fresh volume: only the seed row)
curl -s http://localhost:8080/api/students                              # expected: {"count":1,"students":[{"id":1,"name":"Initial seed row"}]}

# Create a student
curl -s -X POST -H 'Content-Type: application/json' \
     -d '{"name":"Test Student"}' http://localhost:8080/api/students     # expected: 201 {"id":2,"name":"Test Student"}

# Confirm it is really stored in MariaDB
docker exec projetcloud-db sh -c 'mariadb -u"$MARIADB_USER" -p"$(cat /run/secrets/db_password)" "$MARIADB_DATABASE" -e "SELECT id, name FROM students;"'

# MariaDB (3306) and Flask (5000) must NOT be reachable from the host
for p in 3306 5000; do timeout 3 bash -c "</dev/tcp/127.0.0.1/$p" 2>/dev/null && echo "$p OPEN (problem)" || echo "$p closed (correct)"; done

# Persistence: remove and recreate the containers, keep the volume
docker compose down            # NEVER add -v: it would delete the database volume
docker compose up -d --wait
curl -s http://localhost:8080/api/students                              # expected: "Test Student" still listed
```

Then open **http://localhost:8080** in a browser to use the page.

### 21.4 ⚠️ Secrets and an existing volume: do not regenerate the password files

MariaDB uses the secret files **only once**: when it initializes an **empty** data directory, i.e. the first time the volume `projetcloud_mariadb_data` is used. At that moment it stores the root and `appuser` passwords *inside the database files on the volume*. On every later start the volume is already initialized, so the entrypoint skips initialization and **ignores** `MARIADB_PASSWORD_FILE`, `MARIADB_ROOT_PASSWORD_FILE`, `MARIADB_DATABASE` and `MARIADB_USER`.

The problem is that Flask reads `secrets/db_password.txt` **on every request**. If the secret files are regenerated (step 3 run again) while the existing volume is kept:

* MariaDB still expects the **old** password stored in the volume.
* Flask sends the **new** password from the file.
* Expected result: every database request fails with `1045 (28000): Access denied for user 'appuser'`, and the API returns `503 {"error":"Database unavailable"}`. The same error message was observed in §6.3 T10 when a wrong password was used.
* The containers can still all show **healthy**. The `db` healthcheck uses MariaDB's own `healthcheck` account (stored in the volume), and the `backend` healthcheck (`/api/health`) does not touch the database. So "healthy" does not prove the password is correct. `GET /api/students` does.

The same applies to `MARIADB_DATABASE` and `MARIADB_USER` in `.env`. Changing them after the first start does not rename the database or the user. Flask would then try to use a database or user that does not exist.

**Rules:**
1. Run step 3 of §21.2 **only on a new installation**, before the first `docker compose up`.
2. Keep a secure copy of `secrets/` outside the project folder (not in the submission).
3. If the files were regenerated by mistake, **restore the original files**. Do not delete the volume to "fix" it: removing the volume (e.g. `docker compose down -v`) makes MariaDB re-initialize with the new passwords, but it **permanently deletes all student data**. This was never done in this project.
4. Changing a password on purpose requires changing it **inside MariaDB** as well (with SQL `ALTER USER … IDENTIFIED BY …`, run as root), then updating the file. This procedure was not performed in this project.

### 21.5 Updating the existing deployment (this machine)

```bash
cd /home/lenovo/ProjetCloud
docker compose up -d --build --wait     # rebuilds backend if backend/ changed; recreates only changed services
docker compose restart web              # only after editing nginx/default.conf (Nginx reads it at startup)
```
* `html/index.html` is bind-mounted, so edits are visible after a browser reload, with no restart.
* Do **not** regenerate `secrets/` (§21.4). Do **not** use `-v`.
* Stop without removing: `docker compose stop`. Remove the containers and networks (volume kept): `docker compose down`.

## 22. Environment variables

### 22.1 Complete table

| Variable | Defined in | Used by | Value in this project | Default if not set | Purpose |
|---|---|---|---|---|---|
| `COMPOSE_PROJECT_NAME` | `.env` | Docker Compose | `projetcloud` | the project folder name, lowercased (`projetcloud`) | Project name. It groups the containers for `docker compose ps/down` and prefixes the networks Compose creates: `projetcloud_frontend`, `projetcloud_backend`. Container names (`container_name:`), the volume name (`name: projetcloud_mariadb_data`) and the backend image name (`image:`) are set explicitly, so they do not depend on it. |
| `WEB_PORT` | `.env`, used as `${WEB_PORT:-8080}` in `compose.yaml` | `web` (`ports:`) | `8080` | `8080` (the `:-8080` in `compose.yaml`) | **Host** port published for Nginx, the only published port. The site is at `http://localhost:<WEB_PORT>`. The container port stays 80. |
| `MARIADB_DATABASE` | `.env` | `db` (env), and `backend` through `DB_NAME` | `appdb` | none: Compose warns and substitutes an empty string | Database created at **first initialization** |
| `MARIADB_USER` | `.env` | `db` (env), and `backend` through `DB_USER` | `appuser` | none (empty string) | Application user created at **first initialization**, with privileges on `appdb` only |
| `MARIADB_PASSWORD_FILE` | `compose.yaml` (`db`) | MariaDB entrypoint | `/run/secrets/db_password` | – | File holding `appuser`'s password. Read at **first initialization only** (§21.4). |
| `MARIADB_ROOT_PASSWORD_FILE` | `compose.yaml` (`db`) | MariaDB entrypoint | `/run/secrets/db_root_password` | – | File holding the root password. Read at **first initialization only**. |
| `DB_HOST` | `compose.yaml` (`backend`) | `backend/app.py` | `db` | `"db"` (in `app.py`) | Host name of MariaDB: the Compose **service name**, resolved by Docker DNS |
| `DB_PORT` | `compose.yaml` (`backend`) | `backend/app.py` | `"3306"` | `"3306"` (in `app.py`) | MariaDB port, converted with `int()` |
| `DB_NAME` | `compose.yaml` (`backend`) = `${MARIADB_DATABASE}` | `backend/app.py` | `appdb` | none: **required** | Database Flask connects to |
| `DB_USER` | `compose.yaml` (`backend`) = `${MARIADB_USER}` | `backend/app.py` | `appuser` | none: **required** | User Flask connects as |
| `DB_PASSWORD_FILE` | `compose.yaml` (`backend`) | `backend/app.py` | `/run/secrets/db_password` | none: **required** | File Flask reads the password from, on **every** connection |
| `PYTHONDONTWRITEBYTECODE` | `backend/Dockerfile` (`ENV`) | Python | `1` | – | Do not write `.pyc` files |
| `PYTHONUNBUFFERED` | `backend/Dockerfile` (`ENV`) | Python | `1` | – | Print logs immediately (visible in `docker compose logs backend`) |

**Secret values** are never stored in any variable. Only the *paths* (`*_FILE`) are. The two Compose secrets `db_password` and `db_root_password` come from `secrets/db_password.txt` and `secrets/db_root_password.txt` and are mounted read-only at `/run/secrets/<name>`. `db` receives both. `backend` receives only `db_password`.

`MARIADB_DATABASE` and `MARIADB_USER` feed both MariaDB and Flask (through `DB_NAME` and `DB_USER`), so the two services always use the same values from a single place.

### 22.2 Flask defaults for `DB_HOST` and `DB_PORT`

```python
host=os.environ.get("DB_HOST", "db"),
port=int(os.environ.get("DB_PORT", "3306")),
user=os.environ["DB_USER"],
password=read_db_password(),          # reads the file named by os.environ["DB_PASSWORD_FILE"]
database=os.environ["DB_NAME"],
```

* `os.environ.get(name, default)` returns the **default** when the variable is not set:
  * `DB_HOST` → `"db"`, the Compose service name of MariaDB;
  * `DB_PORT` → `"3306"`, MariaDB's standard port, converted to an integer by `int()`.
* `compose.yaml` sets both variables explicitly anyway, so in this project the defaults are only a **fallback**. They match the Compose setup, so the app still finds the database if those two lines are removed from `compose.yaml`.
* `os.environ[name]` (square brackets) has **no default**. `DB_USER`, `DB_NAME` and `DB_PASSWORD_FILE` are therefore **required**. From reading the code (not tested): if one were missing, opening a database connection would raise a Python `KeyError`. That error is not a `mysql.connector.Error`, so the route's `except` would not catch it, and the request would end with an HTTP 500 error. `/api/health` does not read these variables, so the container would still report healthy.

### 22.3 Fixed settings (not variables)

| Setting | Where | Value |
|---|---|---|
| Flask/gunicorn listen address and port | `backend/Dockerfile` `CMD` | `0.0.0.0:5000`, 2 workers |
| Maximum student name length | `app.py` `NAME_MAX_LENGTH` | 100 (matches `VARCHAR(100)`) |
| Maximum request body size | `app.py` `MAX_CONTENT_LENGTH` | 16 KB |
| Container names | `compose.yaml` `container_name:` | `projetcloud-web`, `projetcloud-backend`, `projetcloud-db` |
| Volume name | `compose.yaml` `volumes: mariadb_data: name:` | `projetcloud_mariadb_data` |
| Image tags | `compose.yaml`, `backend/Dockerfile` | `nginx:1.27-alpine`, `mariadb:11.4`, `python:3.12-slim` |

## 23. How each result was verified

| Method | What it can prove | Where used |
|---|---|---|
| **`curl` from the host, through Nginx** (`http://localhost:8080/...`) | HTTP status codes and JSON responses of Nginx and the Flask API. **Does not run the page's JavaScript.** | Part 1 T1–T3 · Part 2 T1–T3, T5, T10–T13 · Part 3 P1–P9, D1–D5, §20.5, §20.6, §20.8.1 |
| **SQL inside the `db` container** (`docker exec projetr-db mariadb …`) | What is really stored in MariaDB | Part 1 T9, T10, §7 · Part 2 T4, T5 · Part 3 D1, §20.4, §20.5, §20.6.1 |
| **Docker inspection** (`docker compose ps`, `docker inspect`, `docker port`, `docker network inspect`, `docker volume inspect`, `docker compose logs`) | Health status, restart policies, networks, published ports, environment, volume identity (creation time), request path through the containers | §6.2, §6.4, §13.2, §13.3 (T6–T9), §20.1, §20.4, §20.6 |
| **Commands inside containers** (`nc`, `bash /dev/tcp`) | Container-to-container reachability and network isolation | Part 1 T6, T7 |
| **Connection attempts from the host** to 3306 / 5000 | That MariaDB and Flask are not exposed | Part 1 T4 · Part 2 T7 · §20.7 |
| **Real browser**, used by the project author; **evidence = Nginx access log + database rows** | Page load, the page's `GET /api/students`, and two **Add Student** submissions (201) stored as ids 7 and 8 | §20.6.1, §20.8.2 |
| **Manual browser test by the project author, with screenshots** (corroborated by the Nginx access log and database rows) | B1 adding a student · B2 Delete button shows the confirmation dialog · B3 confirmed deletion removes the student from the table (ids 9 and 10, `DELETE` → 200, gone from MariaDB) | §20.6.1, §20.8.3 |
| **Not verified** | Cancel in the confirmation dialog, success and error banners as displayed, loading message, responsive layout | §20.8.4 |

Restart-policy note: all three containers have `restart: unless-stopped` (confirmed with `docker inspect`), but the crash-and-restart test (§6.4) was only performed on `projetr-web`.

**Screenshots taken by the project author** (§20.8.3):
* Adding a student (B1).
* Clicking Delete and the confirmation dialog (B2).
* After confirming: the student is gone from the table (B3).

**Screenshots still recommended** (not yet taken):
1. The green success message after adding or deleting a student.
2. The red error message, e.g. by submitting an empty name, or with the database stopped (`docker compose stop db`, reload the page, then `docker compose start db`).
3. Clicking **Cancel** in the confirmation dialog: the row stays.
4. The page in a narrow window (responsive layout).
5. Terminal output of `docker compose ps` showing the three healthy containers.

**Remaining gaps (non-browser):**
* The crash-and-restart test was only performed on `projetr-web` (see the restart-policy note above).
* The deployment-from-scratch sequence (§21) has not been run as a whole on an empty volume.

---
---

# Part 4: Update students, automated tests, README and git

> **Verification status:** the Part 4 code was written on 2026-11-30. At that time Docker Desktop was **not running**, and the WSL Python had no `pip`/`venv`. So **neither the stack nor the test suite has been run yet**. Only Python syntax was checked (`python3 -m py_compile`). Everything below labeled **expected** must be confirmed with the commands in §27 and §28.2, and the results recorded here.

## 24. Objectives

| # | Improvement | Files |
|---|---|---|
| 1 | Complete CRUD: **update** a student's name (`PUT /api/students/<id>`) | `backend/app.py` |
| 2 | **Edit** button in the page, with inline editing | `html/index.html` |
| 3 | Automated API tests that need no database | `backend/tests/test_app.py`, `backend/requirements-dev.txt`, `backend/pytest.ini` |
| 4 | Short `README.md` quickstart | `README.md` |
| 5 | Version control with git | `.git/`, `.gitignore` |
| 6 | Old `projetr` names removed from the live configuration | `.env.example`, §21, §22 |

`compose.yaml`, `nginx/default.conf`, `backend/Dockerfile` and `db/init/01-init.sql` did **not** change. Nginx already forwards every method under `/api/`. The Dockerfile copies only `app.py`, so the tests are not put into the production image.

## 25. Backend: `PUT /api/students/<id>`

```python
@app.put("/api/students/<int:student_id>")
def update_student(student_id):
    data, error_response = read_json_body()      # 415 / 400, shared with POST
    ...
    name, error = validate_name(data)            # same rules as POST
    ...
    cursor.execute("SELECT id FROM students WHERE id = %s", (student_id,))
    exists = cursor.fetchone() is not None
    if exists:
        cursor.execute("UPDATE students SET name = %s WHERE id = %s", (name, student_id))
        conn.commit()
```

* **Same validation as POST.** The JSON reading moved into a small helper, `read_json_body()`, used by both POST and PUT, so the two endpoints cannot drift apart.
* **Why a `SELECT` before the `UPDATE`?** By default MariaDB's `rowcount` for an `UPDATE` counts *changed* rows, not *matched* rows. Saving a name equal to the current one would give `rowcount = 0`, exactly like a missing id. If the code relied on `rowcount` the way `DELETE` does, that harmless request would wrongly return 404. Checking existence first avoids this.
* **Parameterized queries** (`%s`) as everywhere else, so the name can never change the SQL.
* PUT returns `200 {"id": .., "name": ..}` with the cleaned name (spaces trimmed), so the page shows exactly what was stored.

## 26. Frontend: Edit button

Each row now has **Edit** and **Delete**:

1. **Edit** replaces the name with a text box (pre-filled and selected) and shows **Save** and **Cancel**.
2. **Save** (or **Enter**) sends `PUT /api/students/<id>`. On success the row shows the new name and a green message reports the change: `Student "A" renamed to "B".` On error the row stays in edit mode and a red message shows the API's error.
3. **Cancel** (or **Escape**) restores the row without sending anything.
4. An empty name is refused in the browser. An unchanged name exits edit mode without a request. Flask validates again in any case.

As before, names are inserted with `textContent` / `input.value`, never `innerHTML`, so a name cannot inject HTML. The helpers `showViewMode()` and `showEditMode()` rebuild the name and action cells, so the Delete button now shares that code.

## 27. Automated tests (`backend/tests/test_app.py`)

The tests use Flask's test client and replace `get_db_connection()` with a fake (`unittest.mock`). They need **no Docker and no MariaDB**, and they check:

| Area | What is checked |
|---|---|
| `validate_name` | valid names, trimming, 100-character limit, missing / non-text / empty / too long |
| GET | JSON shape, connection closed, `503` with a **generic** message when the DB is down |
| POST | `201`, the exact parameterized `INSERT`, commit + close, SQL-injection text stored as plain data, `400`, `415`, `413`, `503` |
| PUT | `200`, the exact `UPDATE`, unchanged name still `200` (the case from §25), `404` without commit, `400`, `415`, `503` |
| DELETE | `200`, `404`, `503` |
| Routing | non-numeric id → JSON `404`, wrong method → JSON `405` |

**How to run them.** They have **not been run yet** (see the status note at the top of Part 4). Either option works:

```bash
# Option A: inside the same Python image as the backend (needs Docker Desktop running)
docker run --rm -v "$PWD/backend:/src" -w /src python:3.12-slim \
  sh -c "pip install -q -r requirements-dev.txt && python -m pytest -v"

# Option B: locally (on Ubuntu/WSL first: sudo apt install python3-venv)
cd backend
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
pytest -v
```

**Expected:** all tests pass (`… passed`). Paste the actual summary line here once run.

## 28. Deployment notes and checks for Part 4

### 28.1 ⚠️ The rename and the data volume

`compose.yaml` now names the volume `projetcloud_mariadb_data`. Parts 1–3 stored their data in **`projetr_mariadb_data`**. On the first `docker compose up` with the new name, Docker creates a **new, empty** volume. MariaDB then initializes it from the current `secrets/` files and `01-init.sql`, so the list starts with only `Initial seed row`. **The old students are not lost**: they are still in `projetr_mariadb_data` (`docker volume ls`). If you need them, point the volume name back to `projetr_mariadb_data` in `compose.yaml` **and use the secret files from that time** (§21.4). Do not delete either volume.

### 28.2 Checks to run (expected results)

```bash
docker compose up -d --build --wait        # rebuilds the backend with the PUT route

# Rename student 1
curl -s -X PUT -H 'Content-Type: application/json' \
     -d '{"name":"  Renamed Student "}' http://localhost:8080/api/students/1
# expected: 200 {"id":1,"name":"Renamed Student"}

# Same name again: must still be 200 (not 404)
curl -s -o /dev/null -w "%{http_code}\n" -X PUT -H 'Content-Type: application/json' \
     -d '{"name":"Renamed Student"}' http://localhost:8080/api/students/1          # expected: 200

# Unknown id / invalid name / not JSON
curl -s -X PUT -H 'Content-Type: application/json' -d '{"name":"X"}' http://localhost:8080/api/students/99999   # expected: 404
curl -s -X PUT -H 'Content-Type: application/json' -d '{"name":""}'  http://localhost:8080/api/students/1       # expected: 400
curl -s -X PUT -d 'name=X' http://localhost:8080/api/students/1                                               # expected: 415

# Stored in MariaDB?
docker exec projetcloud-db sh -c 'mariadb -u"$MARIADB_USER" -p"$(cat /run/secrets/db_password)" "$MARIADB_DATABASE" -e "SELECT id, name FROM students;"'
```

**Browser checks (not yet done):** Edit → change name → Save; Edit → Escape (no request in the Nginx log); Save with an empty name (red message); the green "renamed" message. Screenshots of these complete the list in §23.

### 28.3 Git

The project is now a git repository (branch `main`):

1. `Initial commit`: the project exactly as it was at the end of Part 3.
2. The Part 4 changes in a second commit.

`.gitignore` excludes `.env`, `secrets/`, and Python artifacts (`.venv/`, `__pycache__/`, `.pytest_cache/`). **The passwords are not in the repository.** `git log --stat` shows what each commit changed.
