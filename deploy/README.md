# Production deployment (Linux server)

This is a deployment template for a continuously running Linux host. It is
separate from the Windows development stack and does not migrate or overwrite
any existing database volume.

## Prerequisites

- A Linux server with Docker Engine and the Compose plugin.
- A domain name whose A/AAAA records point to the server.
- Inbound TCP 80/443 and UDP 443 allowed for automatic HTTPS.
- At least 4 GB RAM; 8 GB or more is preferable when OCR and OpenSearch run
  alongside the API and background workers.
- Set `vm.max_map_count=262144` on the host for OpenSearch.
- A supported EIS GOST-TLS transport installed and tested separately if live
  EIS synchronization is required. The Windows `stunnel-msspi.exe` binary
  from the prototype repository is not a Linux transport.

## Configure and start

1. Copy `.env.server.example` to `.env.server` in the repository root.
2. Set `DOMAIN`, unique strong database/Redis passwords, and a random
   `JWT_SECRET`. Keep the database password URL-safe or percent-encode it in
   `DATABASE_URL`. Set `REDIS_PASSWORD` and the matching `REDIS_URL`.
3. Set `CORS_ORIGINS` to a JSON array containing the public HTTPS origin.
4. Configure `EIS_TOKEN`, `EIS_ORG_REGION`, and the transport variables only
   after the GOST-TLS transport is available from the backend container.
5. Start from the repository root:

```bash
docker compose --env-file .env.server -f deploy/compose.server.yml up -d --build
```

Caddy obtains and renews the HTTPS certificate. Only Caddy publishes ports;
PostgreSQL, Redis, OpenSearch and the API remain on the private Compose network.
Migrations and source registration run before the API becomes healthy. Celery
worker and beat start only after the API healthcheck succeeds.

## Operations

```bash
docker compose --env-file .env.server -f deploy/compose.server.yml ps
docker compose --env-file .env.server -f deploy/compose.server.yml logs -f backend celery_worker celery_beat
docker compose --env-file .env.server -f deploy/compose.server.yml pull
docker compose --env-file .env.server -f deploy/compose.server.yml up -d --build
```

Back up PostgreSQL regularly and test restoration. A manual backup can be
created from the repository root:

```bash
bash deploy/backup-postgres.sh
```

The script writes a timestamped custom-format dump to `backups/`; keep that
directory outside the application host as well. Schedule it with cron or the
server's backup system. OpenSearch is a derived index and can be rebuilt from
PostgreSQL; do not treat it as the primary data store. Keep database and
OpenSearch volumes persistent. Do not use `docker compose down -v` for routine
maintenance.

## Moving the existing local database to the server

Do this only during a planned maintenance window. Keep the original local
PostgreSQL volume intact until the server has been verified.

1. On the Windows development machine, create a custom-format dump:

```powershell
docker exec tender_postgres pg_dump -U tender_app -d tender_aggregator -Fc > tenderos-local.dump
```

2. Copy `tenderos-local.dump` to the server using a secure file-transfer
   method. Do not put the dump in Git or a public file share.
3. On the server, start only the infrastructure:

```bash
docker compose --env-file .env.server -f deploy/compose.server.yml up -d postgres opensearch redis
```

4. Restore the dump before starting the API and Celery:

```bash
docker compose --env-file .env.server -f deploy/compose.server.yml exec -T postgres \
  sh -c 'pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner' < tenderos-local.dump
```

5. Start the API (its startup command applies any newer Alembic migrations and
   registers sources), then rebuild the derived OpenSearch index:

```bash
docker compose --env-file .env.server -f deploy/compose.server.yml up -d backend
docker compose --env-file .env.server -f deploy/compose.server.yml exec backend \
  python -m app.reindex_search_index --batch-size 250
docker compose --env-file .env.server -f deploy/compose.server.yml up -d celery_worker celery_beat frontend caddy
```

6. Verify login, saved search templates, workboard, tender documents and the
   source health state before switching users to the server.

The PostgreSQL dump does not contain EIS credentials or the CryptoPro private
key. Configure those separately in the server secret environment and its
protected certificate store. Do not copy the old public prototype token into
the new deployment.

## EIS transport boundary

The EIS SOAP client already supports an external transport executable and
base URL. On the server, install a supported CryptoPro/GOST stack or a private
gateway, then make that transport reachable only from the backend network.
For a private HTTP tunnel gateway, configure `EIS_BASE_URL` to its internal
SOAP URL and set `EIS_CURL_BINARY=/usr/bin/curl` (the production backend image
includes standard curl). If CryptoPro provides its own GOST-aware curl binary,
set `EIS_CURL_BINARY` to that installed path instead.

Do not expose a tunnel listener publicly. Keep the token and certificate
private key out of the image, repository, XML fixtures and logs. Enable
upstream certificate verification; the old prototype's `verify=0` setting
must not be copied into production.
