"""Fictional order API: accepts orders into a Redis queue and caches products."""
import json
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from app import store

PRODUCTS = {str(i): {"id": i, "name": f"Product {i}"} for i in range(1, 21)}


class Counters:
    def __init__(self):
        self._lock = threading.Lock()
        self._values = {
            "accepted": 0, "rejected_memory": 0, "rejected_unavailable": 0,
            "cache_hits": 0, "cache_misses": 0,
        }

    def add(self, name):
        with self._lock:
            self._values[name] += 1

    def read(self):
        with self._lock:
            return dict(self._values)


class OrderService:
    def __init__(self, client):
        self.client = client
        self.counters = Counters()

    def create_order(self, body):
        if not isinstance(body, dict) or str(body.get("product")) not in PRODUCTS:
            return 400, {"error": "unknown product"}
        order = {"id": uuid.uuid4().hex, "product": str(body["product"])}
        try:
            store.enqueue(self.client, order)
        except store.OutOfMemory:
            self.counters.add("rejected_memory")
            return 507, {"error": "order store is full"}
        except store.RedisError:
            self.counters.add("rejected_unavailable")
            return 503, {"error": "order store is unavailable"}
        self.counters.add("accepted")
        return 202, {"id": order["id"], "status": "queued"}

    def get_product(self, product_id):
        """Cache-aside. A broken cache makes this slower, never unavailable."""
        if product_id not in PRODUCTS:
            return 404, {"error": "not found"}
        key = f"cache:product:{product_id}"
        try:
            cached = self.client.get(key)
        except store.RedisError:
            cached = None
        if cached:
            self.counters.add("cache_hits")
            return 200, json.loads(cached)
        self.counters.add("cache_misses")
        product = PRODUCTS[product_id]
        try:
            self.client.set(key, json.dumps(product), ex=30)
        except store.RedisError:
            pass
        return 200, product

    def stats(self):
        result = {"api": self.counters.read()}
        try:
            result["queue"] = store.snapshot(self.client)
        except store.RedisError:
            pass  # Missing values are discarded by Zabbix, not stored as zero.
        return 200, result


def make_handler(service):
    class Handler(BaseHTTPRequestHandler):
        def reply(self, result):
            status, body = result
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == "/health":
                self.reply((200, {"status": "alive"}))
            elif self.path == "/stats":
                self.reply(service.stats())
            elif self.path.startswith("/products/"):
                self.reply(service.get_product(self.path.rsplit("/", 1)[1]))
            else:
                self.reply((404, {"error": "not found"}))

        def do_POST(self):
            try:
                length = int(self.headers.get("Content-Length", 0))
                if not 0 <= length <= 10_000:
                    raise ValueError
                body = json.loads(self.rfile.read(length))
            except ValueError:
                self.close_connection = True
                return self.reply((400, {"error": "invalid JSON body"}))
            if self.path == "/orders":
                self.reply(service.create_order(body))
            else:
                self.reply((404, {"error": "not found"}))

        def log_message(self, *args):
            pass

    return Handler


if __name__ == "__main__":
    ThreadingHTTPServer(("", 8080), make_handler(OrderService(store.connect()))).serve_forever()
