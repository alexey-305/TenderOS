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

## EIS transport boundary

The EIS SOAP client already supports an external transport executable and
base URL. On the server, install a supported CryptoPro/GOST stack or a private
gateway, then make that transport reachable only from the backend network.
Do not expose a tunnel listener publicly. Keep the token and certificate
private key out of the image, repository, XML fixtures and logs. Enable
upstream certificate verification; the old prototype's `verify=0` setting
must not be copied into production.
