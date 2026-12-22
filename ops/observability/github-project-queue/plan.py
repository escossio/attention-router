"""Generate Zabbix API objects; no network or writes to Zabbix."""
import argparse
import json
from pathlib import Path

SLOTS = 16
KEY = "github.project.queue.snapshot"
TAG = [{"tag": "project_queue_alert", "value": "1"}]


def master(hostid):
    return {
        "hostid": hostid, "name": "GitHub Projects: queue snapshot", "key_": KEY,
        "type": 21, "value_type": 4, "delay": "60s", "history": "30d",
        "timeout": "45s", "status": 1,
        "params": Path(__file__).with_name("collector.js").read_text(),
        "parameters": [{"name": name, "value": macro} for name, macro in [
            ("github_token", "{$GHPROJECT.READ.TOKEN}"),
            ("zabbix_token", "{$GHPROJECT.ZABBIX.READ.TOKEN}"),
            ("zabbix_url", "{$GHPROJECT.ZABBIX.API}"),
            ("itemid", "{$GHPROJECT.SNAPSHOT.ITEMID}"),
            ("owner", "{$GHPROJECT.OWNER}"),
            ("number", "{$GHPROJECT.NUMBER}"),
        ]],
    }


def dependents(hostid, masterid):
    def item(key, name, script):
        return {"hostid": hostid, "master_itemid": masterid, "key_": key,
                "name": name, "type": 18, "value_type": 4, "history": "30d",
                "status": 0, "preprocessing": [{"type": 21, "params": script}]}

    result = []
    for i in range(SLOTS):
        js = (
            f"var e=JSON.parse(value).events[{i}];"
            "return e ? e.kind+' | #'+e.issue+' | '+e.from+' -> '+e.to+"
            "' | observado '+e.observed_at+' | '+e.url : '';"
        )
        result.append(item(f"github.project.queue.event[{i}]", f"Queue event slot {i}", js))
    result.append(item("github.project.queue.overflow", "Queue burst overflow",
                       f"var e=JSON.parse(value).events; return e.length>{SLOTS}"
                       f" ? 'Excedente: '+(e.length-{SLOTS})+' evento(s); consultar histórico do snapshot.' : '';"))
    return result


def triggers(hostname):
    result = []
    for key in [f"github.project.queue.event[{i}]" for i in range(SLOTS)] + ["github.project.queue.overflow"]:
        result.append({"description": "GitHub Projects: {ITEM.VALUE1}",
                       "expression": f"length(last(/{hostname}/{key}))>0",
                       "priority": 2, "type": 1, "status": 1, "tags": TAG})
    result.append({"description": "GitHub Projects: coleta indisponível há 5 min",
                   "expression": f"nodata(/{hostname}/{KEY},5m)=1",
                   "priority": 3, "type": 0, "status": 1, "tags": TAG})
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hostid", required=True)
    parser.add_argument("--hostname", required=True)
    parser.add_argument("--masterid")
    args = parser.parse_args()
    if args.masterid:
        result = {"item.create": dependents(args.hostid, args.masterid),
                  "trigger.create": triggers(args.hostname)}
    else:
        result = {"item.create": master(args.hostid)}
    print(json.dumps(result, ensure_ascii=False, indent=2))
