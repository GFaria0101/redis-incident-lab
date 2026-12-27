# Verification evidence

Measured on 2026-12-27 with `python lab.py verify`, on a new installation (empty volumes). Windows 11, Docker 29.10.1, Zabbix 7.0.33, Redis 7.4.

| Incident | Detected after | Closed after the fix | New orders during the incident | Accepted orders lost |
|---|---|---|---|---|
| `worker-hung` | 25 s | 20 s | HTTP 202 | 0 of 452 |
| `memory-leak` | 24 s | 17 s | HTTP 507 | 0 of 296 |
| `redis-down` | 19 s | 9 s | HTTP 503 | 0 of 96 |

Times come from a single run and vary by a few seconds: checks run every 5 seconds and triggers need 10 to 15 seconds of evidence. "Detected" means every expected alert for that incident was open.

For each incident, the script also confirmed that:

- the webhook received every expected `PROBLEM` and `RESOLVED` message, and no unexpected alert;
- product reads kept answering HTTP 200;
- `accepted = processed + queued + processing`.

During `redis-down`, "Orders are refused because Redis is unavailable" stayed silent after its condition had been true for longer than the trigger requires.

The Redis stop is a clean shutdown. A sudden power loss is not tested; with the default `appendfsync everysec`, Redis could lose about one second of writes.

![Zabbix dashboard after the three incidents](dashboard.jpg)

## Continuous integration

GitHub Actions runs the tests and each incident on a new Linux installation. [This run](https://github.com/GFaria0101/redis-incident-lab/actions/runs/52184254214) passed all three.

## Not verified

- macOS has not been tested.
