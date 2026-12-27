"""Configures Zabbix from code. Safe to run again."""
import os
import time
from pathlib import Path

from zabbix.client import Zabbix, ZabbixError

HERE = Path(__file__).parent
HOST = "orders-redis"
GROUP = "Redis Incident Lab"
TEMPLATE = "Redis Incident Lab"


def wait_for_api(zbx, timeout=240):
    deadline = time.monotonic() + timeout
    while True:
        try:
            return zbx("apiinfo.version", {})
        except (OSError, ValueError, ZabbixError):
            if time.monotonic() > deadline:
                raise
            time.sleep(2)


def sign_in(zbx, password):
    """Replace the well-known default password on the first run."""
    try:
        zbx.login(password)
    except ZabbixError:
        zbx.login("zabbix")
        user = zbx("user.get", {"filter": {"username": "Admin"}, "output": ["userid"]})[0]
        zbx("user.update", {"userid": user["userid"], "current_passwd": "zabbix", "passwd": password})
        zbx.login(password)


def ensure(zbx, entity, id_field, unique, data):
    """Create the object, or update it when one with the same name exists."""
    found = zbx(f"{entity}.get", {"filter": unique, "output": [id_field]})
    if found:
        zbx(f"{entity}.update", {id_field: found[0][id_field], **data})
        return found[0][id_field]
    return zbx(f"{entity}.create", {**unique, **data})[f"{id_field}s"][0]


def import_template(zbx):
    both = {"createMissing": True, "updateExisting": True}
    zbx("configuration.import", {
        "format": "yaml",
        "source": (HERE / "template.yaml").read_text(encoding="utf-8"),
        "rules": {"template_groups": both, "templates": both, "items": both, "triggers": both},
    })
    return zbx("template.get", {"filter": {"host": TEMPLATE}, "output": ["templateid"]})[0]["templateid"]


def ensure_host(zbx, group, template):
    found = zbx("host.get", {"filter": {"host": HOST}, "output": ["hostid"]})
    if found:
        return found[0]["hostid"]
    return zbx("host.create", {
        "host": HOST,
        "groups": [{"groupid": group}],
        "templates": [{"templateid": template}],
        "interfaces": [{"type": 1, "main": 1, "useip": 0, "ip": "", "dns": "zabbix-agent", "port": "10050"}],
    })["hostids"][0]


def ensure_notifications(zbx, group):
    media = ensure(zbx, "mediatype", "mediatypeid", {"name": "Lab webhook"}, {
        "type": 4,
        "status": 0,  # Zabbix creates media types disabled.
        "script": (HERE / "webhook.js").read_text(encoding="utf-8"),
        "parameters": [
            {"name": "url", "value": "http://alerts:8080/"},
            {"name": "alert", "value": "{EVENT.NAME}"},
            {"name": "event_id", "value": "{EVENT.ID}"},
            {"name": "event_value", "value": "{EVENT.VALUE}"},
            {"name": "severity", "value": "{EVENT.SEVERITY}"},
            {"name": "host", "value": "{HOST.NAME}"},
        ],
        "message_templates": [
            {"eventsource": 0, "recovery": 0, "subject": "{EVENT.NAME}", "message": "{EVENT.NAME}"},
            {"eventsource": 0, "recovery": 1, "subject": "{EVENT.NAME}", "message": "{EVENT.NAME}"},
        ],
    })
    user = zbx("user.get", {"filter": {"username": "Admin"}, "output": ["userid"]})[0]["userid"]
    zbx("user.update", {"userid": user, "medias": [{"mediatypeid": media, "sendto": "lab"}]})
    notify = [{
        "operationtype": 0,
        "opmessage": {"default_msg": 1, "mediatypeid": media},
        "opmessage_usr": [{"userid": user}],
    }]
    details = {
        "filter": {"evaltype": 0, "conditions": [{"conditiontype": 0, "operator": 0, "value": group}]},
        "operations": notify,
        "recovery_operations": notify,
    }
    found = zbx("action.get", {"filter": {"name": "Notify lab webhook"}, "output": ["actionid"]})
    if found:
        zbx("action.update", {"actionid": found[0]["actionid"], **details})
    else:
        zbx("action.create", {"name": "Notify lab webhook", "eventsource": 0, **details})


def graph(name, x, y, items):
    fields = [{"type": 0, "name": "legend_statistic", "value": 1}, {"type": 0, "name": "righty", "value": 0}]
    for n, (item, color) in enumerate(items):
        fields += [
            {"type": 1, "name": f"ds.{n}.hosts.0", "value": HOST},
            {"type": 1, "name": f"ds.{n}.items.0", "value": item},
            {"type": 1, "name": f"ds.{n}.color", "value": color},
            {"type": 0, "name": f"ds.{n}.width", "value": 2},
        ]
    return {"type": "svggraph", "name": name, "x": x, "y": y, "width": 36, "height": 5, "fields": fields}


def ensure_dashboard(zbx, group):
    ensure(zbx, "dashboard", "dashboardid", {"name": "Redis Incident Lab"}, {
        "display_period": 30,
        "auto_start": 0,
        "pages": [{"widgets": [
            {"type": "problems", "name": "Problems", "x": 0, "y": 0, "width": 72, "height": 5, "fields": [
                {"type": 2, "name": "groupids.0", "value": group},
                {"type": 0, "name": "show", "value": 1},  # recent problems, resolved ones included
            ]},
            graph("Orders waiting", 0, 5, [("Orders: queue depth", "1F77B4")]),
            graph("Seconds since the worker reported", 36, 5, [("Worker: heartbeat age", "FF7F0E")]),
            graph("Redis memory used (%)", 0, 10, [("Redis: memory used, %", "9467BD")]),
            graph("Orders per second", 36, 10, [
                ("Orders: accepted per second", "2CA02C"),
                ("Orders: refused, memory full", "D62728"),
                ("Orders: refused, Redis unavailable", "8C564B"),
            ]),
        ]}],
    })


def main():
    zbx = Zabbix(os.environ["ZABBIX_URL"])
    print("Zabbix API", wait_for_api(zbx))
    sign_in(zbx, os.environ["ZABBIX_ADMIN_PASSWORD"])
    group = ensure(zbx, "hostgroup", "groupid", {"name": GROUP}, {"name": GROUP})
    template = import_template(zbx)
    ensure_host(zbx, group, template)
    ensure_notifications(zbx, group)
    ensure_dashboard(zbx, group)
    # The bundled host expects an agent inside the server container.
    for host in zbx("host.get", {"filter": {"host": "Zabbix server"}, "output": ["hostid"]}):
        zbx("host.update", {"hostid": host["hostid"], "status": 1})
    print("Provisioned")


if __name__ == "__main__":
    main()
