"""证据按原始出处去重，按截至日屏蔽未来材料。"""

from collections import defaultdict
from urllib.parse import urlsplit

from invest.data import DataError
from invest.data import settings
from invest.records import dated, day, publish, source


def review(data):
    cfg = settings("config/research_sources.json")
    cutoff = dated(data)
    groups = defaultdict(list)
    seen = set()
    skipped = 0
    rows_by_quality = sorted(
        data.get("evidence", []),
        key=lambda e: (
            e.get("original") is not True,
            e.get("group") in ("media", "issuer"),
            e.get("grade", "E"),
        ),
    )
    for e in rows_by_quality:
        if day(e["date"]) > cutoff or day(e.get("available", e["date"])) > cutoff:
            skipped += 1
            continue
        if (
            e["grade"] not in cfg["grades"]
            or e["group"] not in cfg["groups"]
            or e["finding"] not in ("正常", "关注", "严重", "相反", "未知")
        ):
            raise DataError("证据等级、类型或核查状态有误。")
        url = source(e["url"])
        origin = e.get("origin") or urlsplit(url)._replace(fragment="").geturl()
        if not all(str(e.get(k) or "").strip() for k in ("topic", "author", "claim", "locator")):
            raise DataError("须提供证据主题、作者、内容、页码或定位。")
        key = (e["topic"], origin)
        if key in seen:
            if any(
                old["origin"] == origin and old["finding"] != e["finding"] for old in groups[e["topic"]]
            ):
                raise DataError("同一原始资料对同一问题记录相互矛盾，请拆分主题核实。")
            continue
        seen.add(key)
        strong = (
            e["grade"] in ("A", "B")
            and e["group"] not in ("media", "issuer")
            and e.get("original") is True
        )
        public = {k: e[k] for k in ("author", "url", "date", "locator", "grade", "finding", "claim",
                                     "interest", "alternative", "next", "group") if k in e}
        groups[e["topic"]].append(public | dict(origin=origin, verified=strong, confirmed=e.get("confirmed") is True))
    facts = {}
    for topic, rows in groups.items():
        vals = {e["finding"] for e in rows if e["verified"]}
        confirmed = any(
            e["verified"]
            and e["grade"] == "A"
            and e["finding"] == "严重"
            and e["group"] in ("regulator", "auditor")
            and e.get("confirmed") is True
            for e in rows
        )
        status = (
            "重大风险"
            if confirmed
            else "较高风险"
            if "严重" in vals
            else "需关注"
            if (
                vals.intersection({"关注", "相反"})
                or any(e["finding"] in ("严重", "相反", "关注") for e in rows)
            )
            else "已核查"
            if "正常" in vals
            else "信息不足"
        )
        facts[topic] = dict(status=status, items=rows, conflict=len(vals - {"未知"}) > 1)
    return dict(topics=facts, excluded_future=skipped, origins=len({o for _, o in seen}))


def render(result):
    lines = [
        f"登记出处（去重后）{result['origins']}，已排除截止日后的记录 {result['excluded_future']}。来源等级由研究人核查填写，程序不鉴定原件。"
    ]
    for topic, row in result["topics"].items():
        lines.extend(["", f"### {topic} · {row['status']}" + (" · 存在分歧" if row["conflict"] else "")])
        for e in row["items"]:
            lines.append(
                f"- [{e['author']}]({e['url']}) · {e['date']} · {e['locator']} · {e['grade']} · {e['finding']} · {e['claim']}。利益关系 {e.get('interest', '未获取到')}，替代解释 {e.get('alternative', '未获取到')}，后续 {e.get('next', '待核')}。"
            )
    return lines


def run(data):
    r = review(data)
    return publish("evidence", data, r, render(r), "机构和外部证据核查", data["symbol"])
