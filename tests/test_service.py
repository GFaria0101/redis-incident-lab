"""Fast tests against a real Redis: the atomic moves are what matters here."""
import unittest

import redis

from app import store
from app.api import OrderService


class OrderFlow(unittest.TestCase):
    def setUp(self):
        self.client = store.connect()
        self.client.flushdb()
        self.service = OrderService(self.client)

    def tearDown(self):
        self.client.config_set("maxmemory", 0)

    def assertBalanced(self):
        s = store.snapshot(self.client)
        self.assertEqual(s["accepted"], s["processed"] + s["depth"] + s["processing"])
        return s

    def test_order_moves_through_every_state(self):
        self.assertEqual(self.service.create_order({"product": 1})[0], 202)
        self.assertEqual(self.assertBalanced()["depth"], 1)
        raw = store.take(self.client)
        self.assertEqual(self.assertBalanced()["processing"], 1)
        store.finish(self.client, raw)
        self.assertEqual(self.assertBalanced()["processed"], 1)

    def test_interrupted_order_is_processed_next(self):
        for product in (1, 2):
            self.service.create_order({"product": product})
        interrupted = store.take(self.client)
        self.assertEqual(store.requeue_unfinished(self.client), 1)
        self.assertEqual(store.take(self.client), interrupted)

    def test_invalid_orders_are_refused(self):
        for body in ({"product": 999}, {}, [], None):
            self.assertEqual(self.service.create_order(body)[0], 400)
        self.assertEqual(self.assertBalanced()["accepted"], 0)

    def test_full_memory_refuses_the_whole_order(self):
        self.client.config_set("maxmemory", 1)
        self.assertEqual(self.service.create_order({"product": 1})[0], 507)
        self.assertEqual(self.service.get_product("1")[0], 200)
        self.assertEqual(self.assertBalanced()["accepted"], 0)

    def test_redis_down_refuses_orders_but_serves_products(self):
        service = OrderService(redis.Redis(host="127.0.0.1", port=1))
        self.assertEqual(service.create_order({"product": 1})[0], 503)
        self.assertEqual(service.get_product("1")[0], 200)
        self.assertNotIn("queue", service.stats()[1])

    def test_product_is_cached_with_a_ttl(self):
        self.service.get_product("1")
        self.service.get_product("1")
        self.assertEqual(self.service.counters.read()["cache_hits"], 1)
        self.assertGreater(self.client.ttl("cache:product:1"), 0)


if __name__ == "__main__":
    unittest.main()
