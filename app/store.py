"""Redis data model shared by the API and the worker.

An order lives in exactly one place: the queue, the processing list, or the
processed counter. Every move is atomic, so this always holds:

    accepted == processed + queued + processing
"""
import json
import os

import redis
from redis.backoff import NoBackoff
from redis.retry import Retry

QUEUE = "orders:queue"
PROCESSING = "orders:processing"
ACCEPTED = "orders:accepted"
PROCESSED = "orders:processed"
HEARTBEAT = "worker:heartbeat"

OutOfMemory = redis.exceptions.OutOfMemoryError
RedisError = redis.exceptions.RedisError


def connect():
    # No automatic retry: retrying a non-idempotent enqueue could duplicate it.
    return redis.Redis.from_url(
        os.getenv("REDIS_URL", "redis://redis:6379/0"),
        decode_responses=True,
        socket_connect_timeout=1,
        socket_timeout=5,
        retry=Retry(NoBackoff(), 0),
    )


def enqueue(client, order):
    with client.pipeline(transaction=True) as tx:
        tx.lpush(QUEUE, json.dumps(order))
        tx.incr(ACCEPTED)
        tx.execute()


def take(client, timeout=1):
    return client.blmove(QUEUE, PROCESSING, timeout, src="RIGHT", dest="LEFT")


def finish(client, raw):
    with client.pipeline(transaction=True) as tx:
        tx.lrem(PROCESSING, 1, raw)
        tx.incr(PROCESSED)
        tx.execute()


def requeue_unfinished(client):
    """Return interrupted orders to the queue. Assumes a single worker."""
    moved = 0
    while client.lmove(PROCESSING, QUEUE, src="LEFT", dest="RIGHT"):
        moved += 1
    return moved


def beat(client):
    client.set(HEARTBEAT, client.time()[0])


def snapshot(client):
    with client.pipeline(transaction=True) as tx:
        tx.llen(QUEUE)
        tx.llen(PROCESSING)
        tx.get(ACCEPTED)
        tx.get(PROCESSED)
        tx.get(HEARTBEAT)
        tx.time()
        depth, processing, accepted, processed, beat_at, now = tx.execute()
    result = {
        "depth": depth,
        "processing": processing,
        "accepted": int(accepted or 0),
        "processed": int(processed or 0),
    }
    if beat_at is not None:
        result["heartbeat_age"] = max(0, now[0] - int(beat_at))
    return result
