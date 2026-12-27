#!/usr/bin/env python3
"""Runs the lab. Needs only Python 3 and Docker Compose.

  python lab.py up                     start and configure everything
  python lab.py status                 open problems and queue state
  python lab.py break INCIDENT         cause an incident
  python lab.py fix INCIDENT           apply its recovery
  python lab.py verify [INCIDENT ...]  prove detection and recovery
  python lab.py down [--volumes]       stop (and optionally erase) the lab

Incidents: worker-hung, memory-leak, redis-down
"""
import json
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from zabbix.client import Zabbix

ROOT = Path(__file__).resolve().parent
PURGE = "redis-cli --scan --pattern 'session:leak:*' | xargs -r -n 100 redis-cli unlink"
SUPPRESSED = "Orders are refused because Redis is unavailable"

INCIDENTS = {
    "worker-hung": {
        "break": [["pause", "worker"]],
        "fix": [["unpause", "worker"]],
        "alerts": ["Worker stopped reporting", "Order queue is growing"],
        "order_status": 202,
    },
    "memory-leak": {
        "break": [["up", "-d", "--no-deps", "leaker"]],
        "fix": [["rm", "-sf", "leaker"], ["exec", "-T", "redis", "sh", "-c", PURGE]],
        "alerts": ["Redis memory is almost full", "Orders are refused because Redis memory is full"],
        "order_status": 507,
    },
    "redis-down": {
        "break": [["stop", "redis"]],
        "fix": [["start", "redis"]],
        "alerts": ["Redis is down"],
        "order_status": 503,
    },
}


def load_env():
    path = ROOT / ".env"
    if not path.exists():
        lines = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
        lines = [x + secrets.token_urlsafe(18) if x.endswith("PASSWORD=") else x for x in lines]
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    pairs = (x.split("=", 1) for x in path.read_text(encoding="utf-8").splitlines() if "=" in x and x[0] != "#")
    return dict(pairs)


def compose(*args, quiet=False):
    subprocess.run(["docker", "compose", *args], cwd=ROOT, check=True, capture_output=quiet)


def http(url, body=None):
    data = json.dumps(body).encode() if body is not None else None
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data), timeout=10) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, json.load(error)


def wait_until(what, check, timeout=120):
    started = time.monotonic()
    while True:
        try:
            if check():
                return time.monotonic() - started
        except OSError:
            pass
        if time.monotonic() - started > timeout:
            raise SystemExit(f"FAILED: timed out after {timeout}s waiting for {what}")
        time.sleep(1)


class Lab:
    def __init__(self):
        env = load_env()
        self.zabbix_url = f"http://127.0.0.1:{env['ZABBIX_PORT']}"
        self.api = f"http://127.0.0.1:{env['API_PORT']}"
        self.alerts = f"http://127.0.0.1:{env['ALERTS_PORT']}"
        self.password = env["ZABBIX_ADMIN_PASSWORD"]
        self._zabbix = None

    @property
    def zabbix(self):
        if not self._zabbix:
            self._zabbix = Zabbix(f"{self.zabbix_url}/api_jsonrpc.php")
            self._zabbix.login(self.password)
        return self._zabbix

    def problems(self):
        host = self.zabbix("host.get", {"filter": {"host": "orders-redis"}, "output": ["hostid"]})[0]["hostid"]
        found = self.zabbix("problem.get", {"output": ["name"], "source": 0, "object": 0, "hostids": host})
        return sorted(p["name"] for p in found)

    def stats(self):
        return http(f"{self.api}/stats")[1]

    def received(self, since, status):
        return {a["alert"] for a in http(self.alerts)[1] if a["received_at"] >= since and a["status"] == status}

    def monitoring_is_fresh(self):
        """Only collected values count: calculated items can look new with old data."""
        items = self.zabbix("item.get", {
            "host": "orders-redis", "output": ["name", "lastclock", "state"],
            "filter": {"name": ["Redis: ping", "Redis: memory used", "Orders: queue depth",
                                "Orders: refused, memory full"]},
        })
        return len(items) == 4 and all(i["state"] == "0" and time.time() - int(i["lastclock"]) < 12 for i in items)

    def up(self):
        compose("up", "-d", "--build")
        compose("--profile", "tools", "run", "--rm", "provision")
        wait_until("the first measurements", self.monitoring_is_fresh)
        print(f"\nZabbix  {self.zabbix_url}  (user Admin, password in .env)\nAPI     {self.api}/stats\nAlerts  {self.alerts}")

    def status(self):
        print("Open problems:", ", ".join(self.problems()) or "none")
        print(json.dumps(self.stats(), indent=2))

    def run(self, incident, step):
        for command in INCIDENTS[incident][step]:
            compose(*command, quiet=True)

    def verify(self, incident):
        spec = INCIDENTS[incident]
        expected = set(spec["alerts"])
        print(f"\n== {incident}")
        try:
            wait_until("a healthy start", lambda: self.monitoring_is_fresh() and not self.problems())
        except SystemExit:
            print("fresh data:", self.monitoring_is_fresh(), "| open problems:", self.problems())
            raise
        before, since = self.stats(), time.time()
        report = {"incident": incident, "alerts": sorted(expected)}
        try:
            self.run(incident, "break")
            started = time.monotonic()
            wait_until(f"alerts {sorted(expected)}", lambda: expected <= set(self.problems()))
            report["detected_s"] = round(time.monotonic() - started)
            wait_until("PROBLEM webhooks", lambda: expected <= self.received(since, "PROBLEM"))
            print(f"detected in {report['detected_s']}s: {', '.join(sorted(expected))}")

            status, _ = http(f"{self.api}/orders", {"product": 1})
            check(status == spec["order_status"], f"new orders answer HTTP {status}")
            check(http(f"{self.api}/products/1")[0] == 200, "product reads still answer HTTP 200")
            if incident == "redis-down":
                self.check_suppression()
        finally:
            self.run(incident, "fix")
        started = time.monotonic()
        wait_until("all problems to close", lambda: not self.problems())
        report["resolved_s"] = round(time.monotonic() - started)
        wait_until("RESOLVED webhooks", lambda: expected <= self.received(since, "RESOLVED"))
        print(f"resolved {report['resolved_s']}s after the fix")

        extra = self.received(since, "PROBLEM") - expected
        check(not extra, f"no unexpected alerts {sorted(extra) or ''}".strip())
        self.check_no_loss(before)
        return report

    def check_suppression(self):
        """The symptom must be true for longer than its trigger needs, yet stay silent."""
        def symptom_is_true():
            item = self.zabbix("item.get", {
                "host": "orders-redis", "output": ["itemid"], "filter": {"key_": "orders.refused.unavailable"}})[0]
            values = self.zabbix("history.get", {
                "itemids": item["itemid"], "history": 0, "time_from": int(time.time()) - 60, "output": ["value"]})
            return len(values) >= 11 and all(float(v["value"]) > 0 for v in values)
        wait_until("the dependent symptom", symptom_is_true)
        check(SUPPRESSED not in self.problems(), "the dependent alert stayed suppressed")

    def check_no_loss(self, before):
        # Read the API counter first: Redis may only be ahead of it, never behind.
        local = self.stats()["api"]["accepted"] - before["api"]["accepted"]
        after = self.stats()["queue"]
        stored = after["accepted"] - before["queue"]["accepted"]
        check(stored >= local > 0, f"every accepted order is in Redis ({local} accepted by the API)")
        check(after["accepted"] == after["processed"] + after["depth"] + after["processing"],
              "accepted = processed + queued + processing")


def check(ok, message):
    if not ok:
        raise SystemExit(f"FAILED: {message}")
    print(f"ok: {message}")


def main(args):
    command, rest = (args[0], args[1:]) if args else ("help", [])
    if command == "down":
        load_env()
        return compose("--profile", "incident", "--profile", "tools", "down", *rest)
    if command in ("break", "fix", "verify"):
        unknown = [x for x in rest if x not in INCIDENTS]
        if unknown or (command != "verify" and len(rest) != 1):
            raise SystemExit(__doc__)
    lab = Lab()
    if command == "up":
        lab.up()
    elif command == "status":
        lab.status()
    elif command in ("break", "fix"):
        lab.run(rest[0], command)
        print(f"{command} {rest[0]}: done")
    elif command == "verify":
        reports = [lab.verify(name) for name in rest or INCIDENTS]
        (ROOT / "reports").mkdir(exist_ok=True)
        (ROOT / "reports" / "latest.json").write_text(json.dumps(reports, indent=2) + "\n", encoding="utf-8")
        print("\nPASSED:", ", ".join(r["incident"] for r in reports))
    else:
        raise SystemExit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
