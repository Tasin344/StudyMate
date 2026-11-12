# Uptime monitoring

StudyMate exposes one health endpoint, `GET /health/`. It needs no login, is
cheap, and is what Docker, the load balancer and an external uptime monitor
should poll.

## What `/health/` checks

| Check | How | Fails the probe (HTTP 503) when |
|---|---|---|
| `database` | `SELECT 1` on the default connection | the database is unreachable |
| `cache` | set + get a key (Redis when `CACHE_USE_REDIS=1`) | the cache is down (the rate limits live there) |
| `vector_store` | looks at the Chroma files; `?deep=1` opens the store and counts vectors | the store is unreadable or the deep check is slow |
| `worker` | age of the heartbeat the Celery worker writes to the cache every 30 s | the heartbeat is older than 120 s (`stale`) - only with a shared (Redis) cache |

Response (200 when healthy, 503 when degraded):

```json
{"status": "ok", "checks": {"database": "ok", "cache": "ok", "vector_store": "ok", "worker": "ok"},
 "cache_backend": "redis", "ai_provider": "gemini", "error_tracking": "on"}
```

`?deep=1` (counts the vectors) is honoured only for a signed-in staff user or
with the secret from `HEALTH_CHECK_SECRET` (header `X-Health-Secret: <secret>`;
avoid `?secret=` because query strings end up in access logs). Use it for a
slower check every 10-15 minutes, not for the 30-second probe.

### Liveness vs readiness

There is a single endpoint, and it is a **readiness** check (it fails when a
dependency is down). That is the right signal for a load balancer and for an
uptime monitor. Do not use it as an orchestrator *liveness* probe that kills
the container: restarting the web process does not fix a database outage and
only adds a restart storm. If you run on Kubernetes, use a TCP probe on port
8000 for liveness and `/health/` for readiness.

`/api/config/` is another cheap, unauthenticated URL; it touches no database
and is useful for a "is the app process serving at all" check.

## Where it is already wired

* `Dockerfile` - `HEALTHCHECK` with `curl -fsS http://127.0.0.1:8000/health/`.
* `docker-compose.yml` - `web` has the same health check; the worker uses
  `celery inspect ping`.
* Logs: `/health` requests are logged at DEBUG only (with `LOG_REQUESTS=1`),
  so a 30-second probe does not flood the access log.

## Example monitors

### Uptime Kuma / Better Stack / UptimeRobot (HTTP keyword monitor)

| Setting | Value |
|---|---|
| URL | `https://studymate.example.com/health/` |
| Method | GET |
| Interval | 60 s (30 s for paid tiers) |
| Timeout | 10 s |
| Expected status | 200 |
| Keyword | `"status": "ok"` |
| Alert after | 2 consecutive failures |
| Second monitor | `https://studymate.example.com/health/?deep=1`, header `X-Health-Secret`, every 15 min |

### Prometheus blackbox exporter

```yaml
# blackbox.yml
modules:
  studymate_health:
    prober: http
    timeout: 10s
    http:
      valid_status_codes: [200]
      fail_if_body_not_matches_regexp: ['"status": "ok"']

# prometheus.yml
scrape_configs:
  - job_name: studymate-uptime
    metrics_path: /probe
    params: {module: [studymate_health]}
    static_configs:
      - targets: ["https://studymate.example.com/health/"]
    relabel_configs:
      - {source_labels: [__address__], target_label: __param_target}
      - {source_labels: [__param_target], target_label: instance}
      - {target_label: __address__, replacement: blackbox-exporter:9115}

# alert rule
groups:
  - name: studymate
    rules:
      - alert: StudyMateDown
        expr: probe_success{job="studymate-uptime"} == 0
        for: 2m
        labels: {severity: page}
        annotations:
          summary: "StudyMate /health/ failing for 2 minutes"
          runbook: "docs/operations/runbook.md#incident-checklist"
```

### Plain cron (no monitoring service)

```sh
*/2 * * * * curl -fsS --max-time 10 https://studymate.example.com/health/ >/dev/null \
  || echo "StudyMate health check failed at $(date)" | mail -s "StudyMate DOWN" ops@example.com
```

## Error tracking

* Server: set `SENTRY_DSN` (Django + Celery integrations, `send_default_pii`
  off, release = `SENTRY_RELEASE` or the git sha).
* Browser: set `SENTRY_FRONTEND_DSN`. `/api/config/` hands it to the SPA,
  which then lazy-loads `@sentry/browser`; the DSN's ingest origin is added
  to the CSP `connect-src` automatically.
* `/health/` reports `"error_tracking": "on"` when the server DSN is set.

When an alert fires, follow [the incident checklist](../docs/operations/runbook.md#incident-checklist).
