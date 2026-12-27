"""Processes orders one at a time, with at-least-once delivery."""
import time

from app import store

WORK_SECONDS = 0.02


def run(client):
    needs_recovery = True
    while True:
        try:
            if needs_recovery:
                moved = store.requeue_unfinished(client)
                print(f"worker ready, requeued={moved}", flush=True)
                needs_recovery = False
            store.beat(client)
            raw = store.take(client)
            if raw:
                time.sleep(WORK_SECONDS)
                store.finish(client, raw)
        except store.RedisError as error:
            print(f"redis error: {type(error).__name__}: {error}", flush=True)
            needs_recovery = True
            time.sleep(1)


if __name__ == "__main__":
    run(store.connect())
