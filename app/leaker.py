"""The defect behind the memory incident: sessions stored without a TTL."""
import time

from app import store

SIZES = (262_144, 16_384, 1_024, 64)

if __name__ == "__main__":
    client, number = store.connect(), 0
    while True:
        for size in SIZES:  # Fall back to smaller values to fill every gap.
            try:
                client.set(f"session:leak:{time.time_ns()}", "x" * size)
                number += 1
                break
            except store.RedisError:
                continue
        time.sleep(0.05)
