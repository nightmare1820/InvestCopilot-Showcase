"""同时审查持仓和目标。所有权重为人民币总资产的百分数。"""

from collections import defaultdict
from itertools import combinations
from math import isclose

from invest.data import DataError
from invest.policy import limits, violations
from invest.data import settings
from invest.records import dated, day, num, publish, source


def weights(parts):
    mapping = {key: w for key, w in parts.items() if num(w, 0, 100) != 0}
    if sum(mapping.values()) > 100.000001:
        raise DataError("穿透权重超过净资产，请检查分母及重复计算。")
    return mapping


def merge(rows, asof, aliases):
    groups = {
        k: defaultdict(float)
        for k in ("issuers", "industries", "regions", "classes", "currencies", "sleeves")
    }
    funds = {}
    missing = []
    alerts = []
    us_tech = foreign = 0
    known_tech = known_fx = 0
    equity = 0
    if len(rows) > 100:
        raise DataError("演练最多支持 100 项资产。")
    for r in rows:
        symbol = r["symbol"]
        weight = r["weight_pct"]
        if not weight:
            continue
        groups["sleeves"][r["sleeve"]] += weight
        groups["currencies"][r.get("currency", "未知")] += weight
        d = r.get("exposure", {})
        direct = r["asset_type"] == "stock"
        if d:
            source(d.get("source"))
            age = (asof - day(d["as_of"])).days
            if "available" not in d:
                raise DataError("请填写披露可见日 available。")
            if not day(d["as_of"]) <= day(d["available"]) <= asof:
                raise DataError(f"{symbol} 含未来披露。")
            if age > 185:
                alerts.append(f"{symbol} 披露距估值日超过185天，需更新。")
        classes = weights({"direct": 100} if direct else d.get("classes", {}))
        if not set(classes) <= ({"direct"} if direct else {"equity", "bond", "cash"}):
            raise DataError("基金只接受 equity / bond / cash 权重。")
        if not direct and not classes:
            missing.append(symbol + " 缺少资产类别，股票和其他风险可能低估")
        if not direct and not all(isinstance(r.get(k), bool) for k in ("theme", "leveraged_inverse")):
            missing.append(symbol + " 主题或杠杆属性")
        if direct:
            issuer = r.get("issuer") or symbol
            issuer = aliases.get(issuer, issuer)
            r["issuer"] = issuer
            issuers = {issuer: 100}
        else:
            issuers = d.get("issuers", {})
            if r.get("fund_positions"):
                raise DataError("请将同一报告期的股票权重填入 exposure.issuers。")
            funds[symbol] = defaultdict(float)
        for k, w in weights(issuers).items():
            key = aliases.get(k, k)
            groups["issuers"][key] += weight * w / 100
            if not direct:
                funds[symbol][key] += w
        if (
            not direct
            and sum(issuers.values()) > classes.get("equity", 100 - classes.get("bond", 0) - classes.get("cash", 0)) + 1e-6
        ):
            raise DataError(f"{symbol} 逐股披露高于股票仓位。")
        equity += weight * (classes.get("direct", 0) + classes.get("equity", 0)) / 100
        for axis, parts in [
            ("classes", classes),
            ("industries", d.get("industries", r.get("industry", {}).get("weights", {}))),
            ("regions", d.get("regions", {})),
        ]:
            for k, w in weights(parts).items():
                groups[axis][k] += weight * w / 100
        if "us_tech" in d:
            us_tech += weight * num(d["us_tech"], 0, 100) / 100
            known_tech += weight
        if "foreign" in d:
            foreign += weight * num(d["foreign"], 0, 100) / 100
            known_fx += weight
    unknown = {
        k: max(0, 100 - sum(group.values()))
        for k, group in groups.items()
        if k in ("classes", "industries", "regions")
    }
    unknown["issuers"] = max(0, equity + unknown["classes"] - sum(groups["issuers"].values()))
    unknown["us_tech"] = max(0, 100 - known_tech)
    unknown["foreign"] = max(0, 100 - known_fx)
    periods = {r.get("exposure", {}).get("as_of") for r in rows if r["symbol"] in funds}
    if len(periods) > 1:
        alerts.append("披露期不一致，重合按各自披露截面估算，不能推断同日实际持仓。")
    overlapping = []
    for a, b in combinations(funds, 2):
        if not funds[a] or not funds[b]:
            missing.append(f"{a} 与 {b} 缺逐股明细或不适用，无法比较重合度")
            continue
        common = set(funds[a]) & set(funds[b])
        overlapping.append(
            dict(
                funds=[a, b],
                companies=sorted(common),
                overlap_pct=sum(min(funds[a][k], funds[b][k]) for k in common),
            )
        )
    return dict(
        groups={k: dict(v) for k, v in groups.items()},
        unknown=unknown,
        overlap=overlapping,
        us_tech=us_tech,
        foreign=foreign,
        alerts=alerts,
        missing=missing,
    )


def analyze(rows, total, asof, aliases, target=False):
    profile = settings("config/profile.json")
    rules = limits()
    config = settings("config/stress_scenarios.json")
    for row in rows:
        if row["asset_type"] not in ("fund", "stock", "etf") or row["sleeve"] not in ("core", "flexible"):
            raise DataError("资产类型或管理仓错误。")
    if not isclose(sum(num(r["weight_pct"], 0, 100) for r in rows), 100, abs_tol=1e-6):
        raise DataError("请核对所有仓位，合计应为100%。")
    result = merge(rows, asof, aliases)
    issues = violations(rows, rules, profile, target)
    g = result["groups"]
    for axis, field in (("issuers", "issuer"), ("industries", "industry"), ("regions", "region")):
        for key, v in g[axis].items():
            if v >= rules[field + "_alert_pct"] - 1e-8:
                result["alerts"].append(f"{key} 已知占比 {v:.2f}%，达到集中度预警线。")
    stress = {}
    for name, moves in config["scenarios"].items():
        move = sum(w * num(moves.get(k, 0), -100) / 100 for k, w in g["classes"].items())
        stress[name] = dict(
            change_pct=move, cny=total * move / 100, unknown_pct=result["unknown"]["classes"]
        )
    for name, c in config["specific"].items():
        axis = c["axis"]
        values = g.get(axis, {})
        key = c.get("key") or max(values, key=values.get, default=None)
        exposure = result[axis] if axis in ("us_tech", "foreign") else values.get(key, 0)
        move = exposure * num(c["shock"], -100) / 100
        stress[name] = dict(
            change_pct=move, cny=total * move / 100, unknown_pct=result["unknown"][axis], focus=key
        )
    crisis = stress["严重危机"]
    if crisis["unknown_pct"] > 1e-6:
        result["missing"].append("资产类别不全，压力情景仅覆盖已知部分")
    if -crisis["change_pct"] > rules["crisis_loss_pct"] + 1e-8:
        issues.append("严重危机假设损失超过示例观察线")
    # 只保留展示所需字段，额外的账户标识和备注不进入报告。
    brief = [{k: r[k] for k in ("symbol", "asset_type", "sleeve", "weight_pct", "market_value")} for r in rows]
    for test in stress.values():
        if test["unknown_pct"] >= 100 - 1e-6:
            test["change_pct"] = test["cny"] = None
    return result | dict(holdings=brief, stress=stress, violations=issues)


def evaluate(data):
    if "snapshot" in data or "plan" in data:
        raise DataError("请直接提供 holdings，假设对照使用 targets。")
    date = dated(data)
    if data.get("base_currency") != "CNY":
        raise DataError("仅接受折算为人民币的市值。")
    if not data.get("amount_source"):
        raise DataError("请记录市值来源 amount_source。")
    aliases = data.get("aliases", {})
    assets = dict(data.get("assets", {}))
    current = {}
    missing = []
    if data["mode"] == "actual" and data.get("all_accounts") is not True:
        missing.append("尚未确认覆盖全部投资账户")
    for item in data["holdings"]:
        code = item["symbol"]
        if not isinstance(code, str) or not code.strip():
            raise DataError("请使用非空的资产别名。")
        if code in current:
            raise DataError("请先汇总同一标的。")
        if item.get("refresh_failed") or (
            item.get("pack_date") and not 0 <= (date - day(item["pack_date"])).days <= 3
        ):
            missing.append(f"{code} 数据过期或刷新失败")
        if item.get("quote") and not 0 <= (date - day(item["quote"]["as_of"])).days <= 3:
            missing.append(f"{code} 报价过期")
        extra = assets.get(code, {})
        if any(
            k in extra and extra[k] != item.get(k)
            for k in ("asset_type", "market_value", "symbol", "sleeve", "currency")
        ):
            raise DataError(f"{code} 不能覆盖市值或基本属性。")
        if any(part.get("mode", data["mode"]) != data["mode"] for part in (item, extra)):
            raise DataError("演练持仓与真实持仓不得混合。")
        merged = item | extra
        if merged.get("exposure") and merged["exposure"].get("mode", data["mode"]) != data["mode"]:
            raise DataError("披露资料模式不符。")
        current[code] = merged
    total = sum(num(r["market_value"], 0) for r in current.values())
    if num(total) <= 0 or (
        data.get("market_value") is not None and not isclose(total, data["market_value"], abs_tol=0.01)
    ):
        raise DataError("总资产与持仓金额不符或为空。")
    for r in current.values():
        r["weight_pct"] = 100 * r["market_value"] / total
    net = num(data.get("contribution_cny", 0), 0)
    if data.get("targets") is None and net:
        raise DataError("新增金额只用于对照情景。")
    num(total + net)
    result = dict(
        total=total,
        post_total=total + net,
        limits=limits(),
        assumptions=settings("config/stress_scenarios.json"),
        current=analyze(list(current.values()), total, date, aliases),
    )
    targets = data.get("targets")
    if targets is not None:
        if current.keys() - targets.keys():
            raise DataError("对照权重必须列明全部已有标的，未分配填 0。")
        proposed = []
        for code, w in targets.items():
            r = current.get(code) or assets[code]
            if code not in current and (r.get("symbol", code) != code or "market_value" in r):
                raise DataError("对照情景的标的属性不一致。")
            if r.get("mode", data["mode"]) != data["mode"]:
                raise DataError("目标与持仓模式不一致。")
            mv = (total + net) * num(w, 0, 100) / 100
            proposed.append(
                r
                | dict(
                    symbol=code,
                    market_value=mv,
                    weight_pct=w,
                )
            )
        result["target"] = analyze(proposed, total + net, date, aliases, True)
    for k in ("current", "target"):
        if k in result:
            result[k]["missing"].extend(missing)
    return result


def render(r):
    labels = {
        "direct": "直接个股",
        "equity": "基金中股票",
        "bond": "债券",
        "cash": "基金内现金",
        "core": "核心仓",
        "flexible": "灵活仓",
    }
    lines = ["各项独立模拟，不预测概率。金额为人民币。未披露部分不计入已知损失，不能据此断定风险合格。"]
    for part, label in (("current", "现有资产"), ("target", "输入的对照情景")):
        if part not in r:
            continue
        block = r[part]
        lines.extend(["", f"## {label}", ""])
        for key, title in (("violations", "超限"), ("alerts", "复核"), ("missing", "未覆盖")):
            lines.extend(f"- **{title}**　{s}" for s in block[key])
        for item in block["holdings"]:
            lines.append(f"- {item['symbol']}　{item['weight_pct']:.2f}%　{item['market_value']:,.2f} 元")
        for k, label in (
            ("issuers", "股票发行人"),
            ("industries", "行业"),
            ("regions", "地区"),
            ("classes", "资产类别"),
            ("currencies", "交易币种"),
            ("sleeves", "管理仓"),
        ):
            lines.extend(
                [
                    "",
                    f"**{label}**　"
                    + (
                        "、".join(f"{labels.get(a, a)} {v:.2f}%" for a, v in block["groups"][k].items())
                        or "未获取到"
                    ),
                ]
            )
            if k in block["unknown"]:
                lines.append(f"未覆盖 {block['unknown'][k]:.2f}%")
        for overlap in block["overlap"]:
            lines.append(
                f"- {' 与 '.join(overlap['funds'])} 披露样本重合下限 {overlap['overlap_pct']:.2f}%"
            )
        lines.extend(["", "|独立假设|已知部分对总额影响|人民币变动|未覆盖占比|", "|---|---:|---:|---:|"])
        for key, test in block["stress"].items():
            if test["unknown_pct"] >= 100 - 1e-6:
                lines.append(f"|{key}|无数据|无数据|100.00%|")
            else:
                lines.append(
                    f"|{key}|{test['change_pct'] + 0:+.2f}%|{test['cny'] + 0:+,.2f}|{test['unknown_pct']:.2f}%|"
                )
    return lines


def run(data):
    r = evaluate(data)
    return publish("risk", data, r, render(r), "基金组合风险")
