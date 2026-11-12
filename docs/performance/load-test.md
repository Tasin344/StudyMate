# Load test

Tool: [Locust](https://locust.io) (`requirements-dev.txt`). Scenario: `loadtest/locustfile.py`.
Orchestration: `loadtest/run_local.py`.

## Scenario

Each simulated user is a student. It signs in with `POST /api/v1/auth/login/`
as one of the seeded `loadtest_NNN` accounts and then uses the API with token
auth, the same way the SPA does:

| Task | Weight | Requests |
|---|---:|---|
| Dashboard | 6 | `GET /dashboard/summary/` |
| Course list | 3 | `GET /courses/` |
| Course detail | 3 | `GET /courses/{id}/` |
| Documents | 3 | `GET /documents/?course=` |
| Planner | 3 | `GET /tasks/` + `GET /deadlines/` |
| Ask the tutor (non-streaming) | 1 | `POST /chats/` (once) + `POST /chats/{id}/ask/` |
| Take a quiz | 1 | `GET /quizzes/{id}/` + `POST /quizzes/{id}/submit/` |

Think time is 1-4 s between actions (`LOADTEST_THINK`, default `1,4`).

`manage.py seed_loadtest --users N` creates the students. Each gets a course,
a processed text document (chunked and embedded, so retrieval has data), a
five-question quiz, 2 deadlines and 3 tasks. The password comes from
`LOADTEST_PASSWORD`, so no password is stored in code. The emails use the
reserved `@loadtest.invalid` domain. The command refuses to run with DEBUG
off unless `--force` is given, and `--delete` removes the students together
with their files and vectors.

## Procedure

```sh
.venv/bin/python manage.py backup_all            # run_local restores the newest backup
.venv/bin/python loadtest/run_local.py --users 25 --duration 90s
.venv/bin/python loadtest/run_local.py --users 30 --duration 60s --think 0.1,0.5   # stress
```

`run_local.py`:

1. Restores the newest backup into a scratch database, `test_loadtest`.
   This gives a realistic data volume, and the dev database is never written.
2. Seeds the students with a random password, which is never printed.
3. Starts gunicorn with **production settings** on `127.0.0.1:8010`
   (`gunicorn.conf.py`, 4 workers x 2 threads gthread, `DEBUG=0`, JSON logs,
   Redis DB 5, a scratch Chroma directory). It uses the local AI fallback
   (`GEMINI_API_KEY=""`, `AI_FALLBACK_ENABLED=1`), so no paid model calls are made.
4. Runs Locust headless and writes CSV + HTML to `reports/loadtest-<stamp>/`
   (git-ignored). It prints the client-side percentiles and the server-side
   (Django) percentiles parsed from the JSON access log.
5. Stops gunicorn, deletes the `loadtest_*` students (with their files and
   vectors), and drops `test_loadtest`. Pass `--keep` to inspect the data afterwards.

## Results (2026-11-12, commit bfc27ac + working tree)

Environment: one 4-CPU Linux laptop running everything: Locust, gunicorn
(4 workers x 2 threads), MariaDB 11.8, Redis, and the shared dev server and
other agents' test runs. The numbers are a floor for a dedicated server, not
a ceiling.

### Run 1: 25 students, realistic pacing (think time 1-4 s), 90 s

**1120 requests, 0 failures (0.00%), 12.5 req/s.** The throughput here is
limited by the think time, not by the server.

| Endpoint | Requests | p50 ms | p95 ms | p99 ms | Server p50 / p95 / p99 ms |
|---|---:|---:|---:|---:|---|
| GET /dashboard/summary/ | 235 | 9 | 200 | 730 | 7.8 / 72 / 145 |
| GET /courses/ | 160 | 6 | 610 | 1300 | 4.4 / 45 / 145 |
| GET /courses/{id}/ | 116 | 6 | 110 | 1300 | 4.8 / 55 / 85 |
| GET /documents/ | 124 | 7 | 84 | 1600 | 5.0 / 38 / 71 |
| GET /tasks/ | 133 | 7 | 100 | 2400 | 5.2 / 64 / 114 |
| GET /deadlines/ | 133 | 5 | 110 | 540 | 4.1 / 30 / 118 |
| GET /quizzes/{id}/ | 49 | 12 | 120 | 170 | 7.4 / 88 / 151 |
| POST /quizzes/{id}/submit/ | 49 | 11 | 120 | 1400 | 10.0 / 108 / 1427 |
| POST /chats/{id}/ask/ | 49 | 30 | 2300 | 4900 | 28.5 / 2260 / 4745 |
| POST /auth/login/ | 25 | 1200 | 2000 | 2000 | 680 / 1635 / 1983 |
| **All** | **1120** | **9** | **590** | **1800** | 7.0 / 103 / 1023 |

"Server" is the time spent inside Django (`duration_ms` in the JSON access
line). The gap between the two columns is time the request waited for a
free worker thread on the shared CPU. Almost all of that wait happened during
the 5-second ramp-up, while 25 logins each ran a deliberately slow password
hash (PBKDF2).

### Run 2: 30 students, stress pacing (think time 0.1-0.5 s), 60 s

**6142 requests, 104 req/s sustained, p50 9 ms, p95 130 ms, p99 670 ms.**
There were 26 failures (0.42%):

- 24 x `429 Too Many Requests` on `POST /chats/{id}/ask/`. This is the
  per-user AI limit (`AI_RATE_LIMIT_PER_MINUTE=10`) working as designed:
  each stress user asked about 11 questions a minute.
- 2 x `RemoteDisconnected` on `GET /courses/` and `GET /deadlines/`. Both
  happened in the same second that gunicorn recycled a worker after
  `GUNICORN_MAX_REQUESTS=1000` (each worker served about 1500 requests, so
  all 4 were recycled during the run). The client had reused a keep-alive
  connection that the old worker closed. No server errors were logged
  (`"level": "ERROR"` count: 0).

| Endpoint | Requests | req/s | p50 ms | p95 ms | p99 ms | Server p95 ms |
|---|---:|---:|---:|---:|---:|---:|
| GET /dashboard/summary/ | 1492 | 25.2 | 11 | 120 | 400 | 45 |
| GET /courses/ | 767 | 13.0 | 6 | 170 | 740 | 24 |
| GET /courses/{id}/ | 732 | 12.4 | 7 | 150 | 470 | 39 |
| GET /documents/ | 737 | 12.5 | 7 | 110 | 350 | 33 |
| GET /tasks/ | 748 | 12.7 | 7 | 87 | 390 | 30 |
| GET /deadlines/ | 747 | 12.6 | 6 | 66 | 260 | 22 |
| GET /quizzes/{id}/ | 277 | 4.7 | 12 | 160 | 440 | 57 |
| POST /quizzes/{id}/submit/ | 277 | 4.7 | 13 | 120 | 490 | 64 |
| POST /chats/{id}/ask/ | 275 | 4.7 | 31 | 540 | 1300 | 296 |
| POST /auth/login/ | 30 | 0.5 | 950 | 1800 | 2200 | 1616 |
| **All** | **6142** | **103.9** | **9** | **130** | **670** | |

## Interpretation

- **Read endpoints are cheap.** Their median server time is 4-9 ms, so on
  4 CPUs the app sustains about 100 req/s at p95 130 ms. That is roughly 25-35
  active students per gunicorn host at stress pacing, and several hundred
  at realistic pacing (run 1 used about 12% of the stress throughput).
- **Login is the most expensive request (~0.4-0.7 s of CPU)** because of
  password hashing. That cost is intended. Bursts of logins (a class signing
  in at 9:00) queue behind it.
- **The tutor's tail latency is a cold start.** The first question in a
  worker opens the Chroma collection and loads its index (seconds); after that
  the median is about 30 ms with the fallback provider.
- **These numbers do not include the LLM.** With Gemini enabled, every
  tutor answer adds the model latency, typically 1-5 s. Streaming
  (`ask_stream`) hides that from the user, but each answer still occupies a
  worker thread for that long. Capacity for tutor traffic is therefore
  bounded by *threads* (workers x threads), not by CPU.

## Recommendations

1. **Put nginx (or a load balancer) in front of gunicorn.** It retries
   idempotent requests when an upstream connection is closed
   (`proxy_next_upstream error`), which removes the `RemoteDisconnected`
   class of errors caused by `max_requests` recycling. It also buffers slow clients.
2. **Size threads for the tutor, not for CPU:** with Gemini, use
   `GUNICORN_THREADS=4-8` (gthread). The threads mostly wait on network
   I/O, so more of them cost memory rather than CPU. Use about one worker per core.
3. **Warm the vector store per worker** (open the Chroma collection in a
   gunicorn `post_fork` hook) to remove the 2-5 s first-question latency.
4. **Keep the AI rate limit.** It held under stress and protects the model budget.
5. Re-run `loadtest/run_local.py` after changes to the dashboard, the
   retrieval pipeline or gunicorn settings, and compare `stats_stats.csv`.

## Caveats

- Load generator and server shared one 4-CPU machine with MariaDB, Redis,
  the dev server and other test runs. The client-side tail percentiles
  include that contention. The server-side columns are the cleaner signal.
- AI calls used the local fallback provider (hashing embeddings, extractive
  answers), so neither run measured LLM latency or cost.
- 90 s and 60 s runs show steady state and ramp-up, but not slow leaks.
  Run longer (`--duration 30m`) before a launch.
- Data volume: the restored dev database (about 1.9k rows) plus 25-30
  students. Dashboard queries are per-user and indexed, but a production-size
  dataset should be re-measured.
- `loadtest_*` users exist only during a run, in the scratch database
  `test_loadtest`. `run_local.py` deletes them and drops the database (both
  runs above did: "Deleted 25/30 loadtest_* users ... test_loadtest
  dropped"). Their uploaded files and vectors are removed by the document
  delete signals.
