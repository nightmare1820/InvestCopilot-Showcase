"""债券基金披露检查，列明未知项，不推断保本。"""

from invest.records import dated, day, num, publish, source

FIELDS = {
    "credit": "信用等级分布及低评级占比",
    "duration": "修正久期（年）",
    "maturity": "平均剩余期限（年）",
    "leverage_pct": "总资产占净资产百分比",
    "convertible_pct": "转债占比 %",
    "stock_pct": "股票占比 %",
    "drawdown_pct": "历史最大回撤 %",
    "recovery": "恢复时间及观察区间",
    "liquidity": "规模、赎回限制及流动性",
    "fee_pct": "年化综合费率 %",
    "manager": "管理人变动及策略",
}


def evaluate(data):
    cutoff = dated(data)
    missing = []
    watch = []
    valid = {}
    for key, title in FIELDS.items():
        item = data.get("fields", {}).get(key)
        if not item or item.get("value") in ("", None) or day(item["date"]) > cutoff:
            missing.append(title)
            continue
        source(item["url"])
        value = item["value"]
        if key == "drawdown_pct":
            num(value, -100, 0)
        elif key.endswith("_pct") or key in ("duration", "maturity"):
            num(value, 0)
        if key in ("stock_pct", "convertible_pct") and value > 0:
            watch.append("存在权益相关资产，核对基金合同及实际持仓。")
        if key == "leverage_pct" and value > 100:
            watch.append("总资产超过净资产，需核对融资成本及流动性。")
        valid[key] = {name: item[name] for name in ("value", "url", "date")}
    shock = num(data.get("yield_change_bp", 100), -10000, 10000)
    impact = -valid["duration"]["value"] * shock / 100 if "duration" in valid else None
    return dict(
        fields=valid,
        missing=missing,
        watch=list(dict.fromkeys(watch)),
        yield_change_bp=shock,
        price_impact_pct=impact,
    )


def run(data):
    r = evaluate(data)
    lines = ["债券基金存在利率、信用和流动性风险。", *r["watch"]]
    for k, title in FIELDS.items():
        item = r["fields"].get(k)
        lines.append(
            f"- {title}　"
            + (f"[{item['value']}]({item['url']})（{item['date']}）" if item else "未获取到")
        )
    if r["price_impact_pct"] is not None:
        lines.append(
            f"收益率平行变动 {r['yield_change_bp']} 个基点时，按修正久期粗估价格变化 {r['price_impact_pct']:.2f}%。100个基点为1个百分点。未计票息、凸性、信用利差及持仓变化。"
        )
    return publish("bond", data, r, lines, "债券基金专项核查", data["symbol"])
