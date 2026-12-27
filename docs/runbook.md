# Runbook

Start with the alert name. Run the commands from the repository root.

## Worker stopped reporting / Order queue is growing

**Impact:** customers get HTTP 202, but their orders are not processed.

1. Compare the container state with the heartbeat. A paused or stuck worker is not the same as a stopped one.
   ```bash
   docker compose ps -a worker
   docker compose logs --tail 20 worker
   python lab.py status
   ```
2. `heartbeat_age` rising and `depth` rising: the worker is stuck. `heartbeat_age` near zero and `depth` rising: the worker is alive but too slow for the traffic.
3. Recover with `python lab.py fix worker-hung`. In a real case, `docker compose restart worker` is also safe: on startup, the worker returns interrupted orders to the queue.
4. Confirm that `depth` returns to about zero.

## Redis memory is almost full / Orders are refused because Redis memory is full

**Impact:** new orders get HTTP 507. The worker also stops, because moving an order between lists is refused when memory is full.

1. Find what is using the memory:
   ```bash
   docker compose exec redis redis-cli info memory
   docker compose exec redis redis-cli --bigkeys
   docker compose exec redis redis-cli --scan --pattern "session:*" --count 100
   ```
2. Check whether the suspicious keys expire. `-1` means they never do:
   ```bash
   docker compose exec redis redis-cli ttl KEY
   ```
3. Stop the source **before** deleting keys, or memory fills again. `python lab.py fix memory-leak` stops the leaking service and then removes only `session:leak:*`, using `UNLINK` so Redis is not blocked.
4. Never use `FLUSHALL` here: the order queue is in the same Redis.
5. Do not switch to an `allkeys-*` eviction policy to silence the alert. Redis could then evict the order queue itself.

## Redis is down

**Impact:** new orders get HTTP 503. Product reads continue without the cache.

1. Check the state and the last log lines:
   ```bash
   docker compose ps -a redis
   docker compose logs --tail 30 redis
   ```
2. Recover with `python lab.py fix redis-down`.
3. Confirm that `accepted = processed + depth + processing` in `python lab.py status`.

"Orders are refused because Redis is unavailable" does not open during this incident: it depends on "Redis is down". If it opens alone, the API cannot reach a Redis that Zabbix can reach, so look at the network or at the API configuration.

## Zabbix is not receiving Redis data

**Impact:** nobody knows whether Redis is healthy. Treat "Redis is down" as unreliable until this closes.

1. Check the agent, then ask it directly:
   ```bash
   docker compose ps -a zabbix-agent
   docker compose exec zabbix-agent zabbix_agent2 -t 'redis.ping["tcp://redis:6379"]'
   ```
2. A slow answer matters as much as a missing one: checks that take longer than their timeout return no value, not zero.
