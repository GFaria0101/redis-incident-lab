"""Steady synthetic traffic: about 10 orders and 10 product reads per second."""
import json
import random
import time
import urllib.error
import urllib.request

API = "http://api:8080"


def call(path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    try:
        with urllib.request.urlopen(urllib.request.Request(API + path, data), timeout=6) as r:
            r.read()
    except (urllib.error.URLError, OSError):
        pass  # The API counts its own rejections; Zabbix reads them there.


if __name__ == "__main__":
    while True:
        started = time.monotonic()
        call("/orders", {"product": random.randint(1, 20)})
        call(f"/products/{random.randint(1, 20)}")
        time.sleep(max(0, 0.1 - (time.monotonic() - started)))
