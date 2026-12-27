"""手动执行，扫描已有公告和经核实的事件，绝不创建计划任务。"""

from invest.data import DataError
from invest.data import settings
from invest.records import dated, day, publish, source


def scan(data):
    cutoff = dated(data)
    config = settings("config/alerts.json")
    events = list(data.get("events", []))
    gaps = []
    if "packs" in data or "records" in data:
        raise DataError("仅接受内嵌的 events 列表。")
    seen = set()
    out = []
    for event in events:
        t = event.get("date") or event.get("as_of")
        if not t or not event.get("url") or not event.get("title"):
            gaps.append(event.get("symbol", "未知") + " 公告缺日期、链接或标题")
            continue
        if day(t) > cutoff or day(t) < day(data["since"]):
            continue
        link = source(event["url"])
        key = (event["symbol"], link)
        if key in seen:
            continue
        seen.add(key)
        title = event["title"].casefold()
        level = next(
            (
                label
                for label, words in config["keywords"].items()
                if any(str(w).casefold() in title for w in words)
            ),
            None,
        )
        if level:
            out.append(dict(symbol=key[0], title=event["title"], date=t, url=link, level=level))
    if not events:
        gaps.append("未提供可扫描的公告或事件")
    out.sort(key=lambda row: list(config["keywords"]).index(row["level"]))
    return dict(events=out, gaps=gaps, scanned=len(seen))


def run(data):
    if day(data["since"]) > dated(data):
        raise DataError("事件起始日不能晚于截止日。")
    r = scan(data)
    lines = ["仅对输入材料进行标题筛查，需核查原文和后续回应。没有命中不代表没有风险。", *r["gaps"]]
    lines.extend(
        f"- {e['level']} · {e['symbol']} · {e['date']} · [{e['title']}]({e['url']})" for e in r["events"]
    )
    return publish("alerts", data, r, lines, "重大事件线索")
