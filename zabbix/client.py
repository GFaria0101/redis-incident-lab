"""Minimal Zabbix JSON-RPC client (standard library only)."""
import json
import urllib.request


class ZabbixError(Exception):
    pass


class Zabbix:
    def __init__(self, url):
        self.url, self.token = url, None

    def __call__(self, method, params):
        headers = {"Content-Type": "application/json-rpc"}
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        payload = {"jsonrpc": "2.0", "method": method, "params": params, "id": 1}
        request = urllib.request.Request(self.url, json.dumps(payload).encode(), headers)
        with urllib.request.urlopen(request, timeout=30) as response:
            body = json.load(response)
        if "error" in body:
            raise ZabbixError(f"{method}: {body['error']['data']}")
        return body["result"]

    def login(self, password):
        self.token = None
        self.token = self("user.login", {"username": "Admin", "password": password})
