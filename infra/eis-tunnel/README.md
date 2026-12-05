# EIS tunnel integration

TenderOS uses the official EIS SOAP integration endpoint and the `EisClient`
transport. The transport is deliberately separate from XML parsing, persistence,
search indexing and scheduled jobs.

## Windows development

The existing `alexey-305/eis-tunnel` repository is a working transport prototype
for `stunnel-msspi`/CryptoPro. TenderOS does not vendor the executable, user
certificate, private key, token, request captures or logs. Keep the executable
and certificate material on the machine/server that owns the CryptoPro
certificate.

Expected local tunnel:
- listener: `127.0.0.1:8443`
- upstream TLS/SNI: `int.zakupki.gov.ru:443`
- SOAP base URL as seen by TenderOS: `http://127.0.0.1:8443/eis-integration/services`
- curl executable: Windows `curl.exe`
- EIS token: `EIS_TOKEN` in the untracked `backend/.env`; never put it in XML
  fixtures, source code, GitHub Actions, logs or committed configuration.

Start the local stack with `./start-local.ps1`. By default it looks for:
`%USERPROFILE%\\Documents\\eis-tunnel\\stunnel-msspi\\stunnel-msspi\\stunnel-msspi.exe`
and `%USERPROFILE%\\Documents\\eis-tunnel\\stunnel.conf`.
Override either path with `-TunnelDir` or `-TunnelConf`. Use
`-SkipEisTunnel` to run the application without EIS synchronization.

The script sets the tunnel URL and `curl.exe` only in the child process
environment; it does not rewrite `backend/.env`.

## Production/server deployment

Do not expose the local listener publicly. Bind it to loopback and restrict
access to the TenderOS process. A production Linux host needs a separately
validated GOST-TLS transport (for example, supported CryptoPro CSP/curl or a
dedicated private tunnel host); the Windows `stunnel-msspi.exe` binary is not
a Linux deployment artifact.

Before production:
1. Rotate any EIS token that has ever been committed or shared in a public
   repository. Supply the replacement through the server secret manager.
2. Keep the private key in the protected CryptoPro certificate store; never
   commit it.
3. Enable upstream TLS certificate validation. The historical prototype
   configuration used `verify=0`; that setting is not an acceptable production
   security baseline.
4. Keep debug logging low and redact tokens, SOAP headers and signed URLs.
5. Poll at a measured, compliant interval; retry transient errors with
   exponential backoff and jitter. Keep per-document idempotency and retain
   raw source payloads for reprocessing.

Celery Beat schedules source synchronization and document processing. Celery
Workers execute those tasks. PostgreSQL is the source of truth; OpenSearch is
a rebuildable search index. The app can therefore move to a server without
moving user data into the tunnel repository.
