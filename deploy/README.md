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

## ЕИС: 44-ФЗ и 223-ФЗ

В приложении зарегистрированы два самостоятельных коннектора:

- `eis`: подсистема 44-ФЗ (`PRIZ`), отдельные типы XML-извещений из
  `EIS_DOCUMENT_TYPES44`, разбор архивов и сохранение карточек/вложений.
- `eis223`: подсистема 223-ФЗ (`RI223`), отдельные `documentType223`
  для извещений и протоколов; форматы XML 223-ФЗ разбираются собственным
  адаптером, а не парсером 44-ФЗ.

Оба коннектора используют общий SOAP-клиент `getDocsIP` и один GOST-TLS
транспорт. Синхронизация извещений запускается каждые 15 минут. Протоколы
загружаются отдельными ежедневными задачами: 44-ФЗ в 06:20, 223-ФЗ в 06:27
по московскому времени. Скользящее окно протоколов задаётся
`EIS_PROTOCOL_LOOKBACK_DAYS` (по умолчанию 7 дней). Для извещений коннекторы
догоняют дни от последнего успешного курсора до текущей даты; один запуск
ограничен `EIS_NOTICE_BATCH_DAYS` (по умолчанию 14 дней). Если догрузка ещё
не завершена или отдельная дата завершилась ошибкой, курсор не перескакивает
через неё: источник остаётся DEGRADED и повторяет работу со сбойной даты.

Локальная проверка после запуска `start-local.ps1`:
```powershell
cd $HOME\Desktop\TenderOS
.\start-local.ps1 -CheckEis
```
Либо из каталога `backend` выполните
`python scripts/check_eis_connection.py --include-protocols`.
Диагностика проверяет оба закона, выводит количество реально полученных
извещений/протоколов и причины неполных ответов; токен не печатает и записи
в базу не создаёт.

Обязательные параметры в `.env.server`:

- `EIS_TOKEN` — действующий токен интеграции ЕИС; хранить только в секретном
  окружении, не в Git.
- `EIS_ORG_REGION` — один двухзначный код региона по КЛАДР (совместимость со старой конфигурацией).
- `EIS_ORG_REGIONS` — список кодов через запятую для нескольких регионов; имеет приоритет над `EIS_ORG_REGION`. Один регион не означает общероссийскую выгрузку.
- `EIS_BASE_URL` — адрес SOAP-шлюза, доступный именно из контейнеров backend
  и Celery.
- `EIS_CURL_BINARY` — путь к GOST-совместимому curl либо обычный `curl`,
  если GOST-TLS завершается отдельным локальным туннелем.
- `EIS_CURL_EXTRA_ARGS` — только необходимые параметры транспорта; не
  отключать проверку сертификата в production.

Важно: наличие кода коннектора не означает, что источник уже подключён.
После настройки токена и транспорта первый успешный цикл должен перевести
источник в состояние ACTIVE; при ошибке причина сохраняется в реестре
источников и логах Worker. Для 44-ФЗ настроен перебор публичных типов промежуточных и итоговых
протоколов из `eis_document_types44_protocols`. Общие реквизиты протокола
(номер закупки, номер и дата публикации) извлекаются универсальным парсером;
детальная информация о заявках и победителе заполняется только там, где она
есть в соответствующей XML-структуре. Неизвестные/неподдержанные типы
фиксируются как частичная выдача и повторно проверяются в следующем окне.
Для 223-ФЗ перечень публичных типов протоколов задаётся в
`backend/app/config.py`; парсер сохраняет исходную XML-структуру вместе с
извлечёнными полями.

Транспортный туннель должен быть доступен контейнерам по внутреннему адресу
и закрыт от публичного Интернета. В `deploy/compose.server.yml` для backend,
Celery Worker и Beat добавлен alias `host.docker.internal:host-gateway`.
В серверном `.env.server` используется
`EIS_BASE_URL=http://host.docker.internal:8443/eis-integration/services`,
а `EIS_CURL_BINARY=/usr/bin/curl`: curl обращается к локальному HTTP-порту,
GOST-TLS завершается на host-side gateway.

На Linux-сервере gateway должен слушать адрес Docker host-gateway (обычно
адрес интерфейса docker bridge), а не только `127.0.0.1`. Разрешите вход
на порт 8443 только от Docker bridge через firewall; не публикуйте его
в Интернет. Windows stunnel/MSSPI, который используется в локальной
разработке, нельзя просто перенести в Linux-контейнер: на сервере нужен
совместимый с CryptoPro/GOST TLS transport, установленный и проверенный
на самом сервере. Проверка TLS-сертификата upstream обязательна; не
используйте `verify=0` в production.

## AI analysis

The document-analysis service supports two API providers:

- `AI_PROVIDER=anthropic`, with `AI_API_KEY` and optional `AI_MODEL`.
- `AI_PROVIDER=openai`, with `AI_API_KEY` and optional `AI_MODEL`.

The API key is separate from a ChatGPT or Claude consumer subscription and may incur
usage charges under the provider's API billing. Leave the key empty to keep AI
analysis disabled; the application reports that state explicitly and does not
send document text anywhere. When enabled, only extracted text from current
tender documents is sent to the configured provider. The generated report
requires verifiable source-document IDs and quotations; AI contradictions must
cite two distinct documents and both quotations are checked against the
stored source text before the report is accepted.

## Deploying on an Ubuntu server

After cloning/pulling the repository on the server and preparing `.env.server`
from `.env.server.example`, run:

```bash
bash deploy/deploy.sh
```

The script validates Docker and Compose configuration, creates a PostgreSQL
backup before updating an already-running database, builds and starts the
services, and waits for the backend health endpoint. It does not delete
volumes or run destructive cleanup commands. To include a live EIS check
from inside the backend container after deployment:

```bash
bash deploy/deploy.sh --check-eis
```

The GOST-TLS gateway must already be running on the host and reachable from
the Docker bridge before using `--check-eis`.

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


## Общероссийский сбор и классификатор ОКПД2

Для получения общероссийской выборки ЕИС укажите `EIS_ORG_REGIONS=99` в корневом `.env` (код 99 — общероссийский запрос). Не оставляйте одновременно старое ограничение `EIS_ORG_REGION` на отдельный субъект: список `EIS_ORG_REGIONS` имеет приоритет.

Полный классификатор ОКПД2 загружается отдельно из официального архива Росстата: https://rosstat.gov.ru/classification. После распаковки RAR и применения миграций выполните из каталога `backend`:

```bash
python -m scripts.import_okpd2 /path/to/okpd2.csv --version "ОК 034-2014, редакция Росстата"
```

Импортёр также принимает XLS, XLSX, JSON и XML. Он проверяет, что в файле не менее 1 000 уникальных кодов, строит иерархию по родительским кодам и только после успешной проверки заменяет действующий справочник. В интерфейсе фильтр ОКПД2 поддерживает поиск по префиксу кода; API `GET /api/search-metadata/okpd2?q=...` позволяет искать коды по коду или наименованию и получать дерево по `parent_code`.
