# Redis Incident Lab

**English** · [Português (Brasil)](README.pt-BR.md)

[![Incident drills](https://github.com/GFaria0101/redis-incident-lab/actions/workflows/ci.yml/badge.svg)](https://github.com/GFaria0101/redis-incident-lab/actions/workflows/ci.yml)

**The container is running. The API answers HTTP 202. Why are no orders being processed?**

A reproducible incident lab for a fictional order service. Zabbix watches a Redis queue and the worker behind it, detects three failures caused on purpose, and sends each alert to a webhook. Everything runs locally with Docker. No company code, customer data or paid services.

| Incident | What breaks | What the customer sees | What Zabbix reports |
|---|---|---|---|
| `worker-hung` | The worker freezes, but its container is still up | HTTP 202, then silence | Worker stopped reporting · Order queue is growing |
| `memory-leak` | A service stores sessions without a TTL until Redis is full | HTTP 507 on new orders | Redis memory is almost full · Orders are refused |
| `redis-down` | Redis stops | HTTP 503 on new orders, product reads still work | Redis is down, and only that |

```mermaid
flowchart LR
  T[Synthetic traffic] --> A[Order API]
  A -- queue and cache --> R[(Redis)]
  R --> W[Worker]
  W -- heartbeat --> R
  Z[Zabbix server] -- /stats --> A
  G[Zabbix agent 2] -- Redis plugin --> R
  G -- active checks --> Z
  Z --> D[(PostgreSQL)]
  U[Zabbix web] --> D
  Z -- webhook --> N[Alert receiver]
```

## Run it

**Requirements:** Docker with Compose, and Python 3. Tested on Windows and Linux. The first run downloads container images.

```bash
python lab.py up
python lab.py verify
python lab.py down --volumes
```

`up` generates random passwords in `.env` and configures Zabbix through its API: template, host, triggers, webhook and dashboard. `verify` causes each incident and fails if an alert is missing, an unexpected alert appears, the recovery is not detected, or an accepted order is lost.

### Walk through it manually

1. Open Zabbix at <http://127.0.0.1:8081>. Sign in as `Admin` with the password from `.env`, then open **Dashboards → Redis Incident Lab**.
2. Run `python lab.py break worker-hung` and watch the queue grow. The alerts arrive at <http://127.0.0.1:8083>.
3. Diagnose it with the [runbook](docs/runbook.md) before looking at the answer.
4. Run `python lab.py fix worker-hung` and watch the queue drain.
5. Repeat with `memory-leak` and `redis-down`.

![Zabbix dashboard after the three incidents](docs/dashboard.jpg)

[Runbook](docs/runbook.md) · [Verification evidence](docs/verification.md)

## Design notes

- **Refuse instead of lose.** Redis uses `noeviction`. An eviction policy would silence the memory alert, but Redis could then discard the order queue.
- **Orders move atomically.** `accepted = processed + queued + processing` always holds, and `verify` checks it after every incident. Delivery is at least once: an interrupted order is processed again.
- **A heartbeat, not a container check.** The worker reports from inside its own loop, so a frozen process is detected even while Docker shows it as running.
- **Alert on the cause.** Trigger dependencies keep "orders are refused" silent while "Redis is down" is open. `verify` waits until the symptom is really present before checking that it stayed silent.
- **Separate thresholds to open and close.** For example, memory opens at 85% and closes at 70%, which avoids repeated alerts near the limit.
- **Watch the monitoring too.** An early version missed the Redis outage: name lookups for a stopped container took 4 to 8 seconds, checks timed out, and Zabbix had no data instead of a zero. The lab now fails those lookups quickly, uses active agent checks with a longer timeout, and has an alert for missing data.

**Lab limits:** one worker, one Redis without replication, and no Redis password, since it is reachable only inside the Docker network. Checks run every 5 seconds to keep the exercise short; production would normally use longer intervals.

**References:** [Zabbix agent 2 Redis plugin](https://www.zabbix.com/integrations/redis) · [Zabbix trigger dependencies](https://www.zabbix.com/documentation/7.0/en/manual/config/triggers/dependencies) · [Redis key eviction](https://redis.io/docs/latest/develop/reference/eviction/)
