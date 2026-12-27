"""年度筛查与研究模型。等级仅代表需核查程度。"""

from math import exp, isfinite

from invest.analytics.financial import AnnualStatements
from invest.analytics.valuation import model_type
from invest.data import DataError
from invest.evidence import review
from invest.data import settings
from invest.records import day, num, source

SOURCES = {
    "Beneish M": "Beneish (1999), The Detection of Earnings Manipulation",
    "Dechow F": "Dechow et al. (2011), Predicting Material Accounting Misstatements",
    "Altman Z": "Altman (1968), Financial Ratios, Discriminant Analysis and the Prediction of Corporate Bankruptcy",
}
COEFS = {
    "Beneish M": (
        -4.84,
        dict(
            DSR=0.920,
            GMI=0.528,
            AQI=0.404,
            SGI=0.892,
            DEPI=0.115,
            SGAI=-0.172,
            Accruals=4.679,
            LEVI=-0.327,
        ),
    ),
    "Dechow F": (
        -7.893,
        dict(
            rsst_acc=0.790,
            ch_rec=2.518,
            ch_inv=1.191,
            soft_assets=1.979,
            ch_cs=0.171,
            ch_roa=-0.932,
            issue=1.029,
        ),
    ),
    "Altman Z": (0, dict(WC_TA=1.2, RE_TA=1.4, EBIT_TA=3.3, MVE_TL=0.6, Sales_TA=1.0)),
}


def models(inputs, date, financial, industry):
    result = {}
    for name, (intercept, coef) in COEFS.items():
        m = inputs.get(name, {})
        msg = None
        if financial or (name == "Altman Z" and industry != "制造"):
            msg = "不适用"
        elif (
            not m
            or any(k not in m.get("ratios", {}) for k in coef)
            or (name == "Dechow F" and not m.get("sample_base_rate"))
        ):
            msg = "数据不足，缺可比模型分项"
        elif day(m["available"]) > date:
            msg = "超过资料截止日"
        else:
            source(m["url"])
            ratios = m["ratios"]
            val = intercept + sum(num(ratios[k]) * c for k, c in coef.items())
            if name == "Dechow F":
                if ratios["issue"] not in (0, 1):
                    raise DataError("issue 仅支持0或1。")
                prior = num(m.get("sample_base_rate"), 0, 1)
                if not 0 < prior < 1:
                    raise DataError("需核实Dechow原样本基准率。")
                source(m.get("sample_source"))
                val = 1 / (1 + exp(-max(-700, min(700, val)))) / prior
            if not isfinite(val):
                raise DataError("模型超出计算范围。")
        result[name] = {
            "source": SOURCES[name],
            "value": None if msg else val,
            "reason": msg or "研究试算，未经本地校准，不作风险定级",
            "coefficients": coef,
            "intercept": intercept,
            "inputs": m if not msg else None,
        }
    return result


def extra(pack):
    st = AnnualStatements(pack)
    current = st.latest
    prev = st.ago(current, 1)
    rules = settings("config/fraud_checks.json")["thresholds"]
    out = {}
    financial = model_type(pack) == "PB-ROE"

    def check(key, label, expr, threshold, op=">"):
        inputs = {}

        def get(field, prior=False):
            point = st.get(field, prev if prior else current)
            if not point or not point.unit or not point.sources:
                raise ValueError
            inputs[field + ("_prior" if prior else "")] = dict(
                value=point.value, date=point.day.isoformat(), unit=point.unit, source=point.sources
            )
            return point.value

        def ratio(a, b):
            if b <= 0:
                raise ValueError
            return a / b

        v = None
        try:
            if not financial:
                raw = expr(get, ratio)
                if len({p["unit"] for p in inputs.values()}) == 1 and isfinite(raw):
                    v = raw
        except (ValueError, TypeError, ZeroDivisionError):
            pass
        flag = None if v is None else (v > threshold if op == ">" else v < threshold)
        state = "不适用" if financial else "数据不足" if flag is None else "触发" if flag else "未触发"
        out[key] = dict(
            label=label,
            value=state,
            as_of=current.isoformat() if current else None,
            source="同口径年报，字段见 JSON",
            observed=v,
            inputs=inputs,
            formula=f"内部观察线 {op} {threshold:g}，实际 " + ("未获取到" if v is None else f"{v:.4f}"),
        )

    check(
        "both",
        "现金及有息债务占资产比的较小值",
        lambda f, r: r(min(f("cash"), f("interest_bearing_debt")), f("total_assets")),
        rules["cash_debt"],
    )
    check(
        "accrual",
        "利润减经营现金流占总资产",
        lambda f, r: r(f("net_income") - f("operating_cash_flow"), f("total_assets")),
        rules["accrual"],
    )
    check(
        "margins",
        "毛利率同比升幅",
        lambda f, r: r(f("gross_profit"), f("revenue")) - r(f("gross_profit", 1), f("revenue", 1)),
        rules["margin"],
    )
    check(
        "debt",
        "资产负债率",
        lambda f, r: r(f("total_liabilities"), f("total_assets")),
        rules["leverage"],
    )
    check(
        "days",
        "期末应收占营收折算天数同比增加",
        lambda f, r: 365
        * (r(f("accounts_receivable"), f("revenue")) - r(f("accounts_receivable", 1), f("revenue", 1))),
        rules["receivable_days_change"],
    )
    check(
        "current",
        "流动资产除以流动负债",
        lambda f, r: r(f("current_assets"), f("current_liabilities")),
        rules["turnover"],
        "<",
    )
    check(
        "cover",
        "息税前利润对利息支出的覆盖倍数",
        lambda f, r: r(f("ebit"), abs(f("interest_expense"))),
        rules["cover"],
        "<",
    )
    check(
        "diverge",
        "净利润上升同时经营现金流下降",
        lambda f, r: int(
            f("net_income") > f("net_income", 1)
            and f("operating_cash_flow") < f("operating_cash_flow", 1)
        ),
        0,
    )
    check(
        "fcf",
        "连续两年经营净流入减资本开支为负",
        lambda f, r: max(f("operating_cash_flow", i) - abs(f("capital_expenditure", i)) for i in (0, 1)),
        0,
        "<",
    )
    return out


def screen(pack, financials, data=None):
    data = data or {"mode": "actual", "as_of": pack["date"]}
    cfg = settings("config/fraud_checks.json")
    group = data.get("sector", "通用")
    if group not in cfg["sector"]:
        raise DataError("未知行业，请查 config/fraud_checks.json。")
    kind = model_type(pack)
    is_financial = kind == "PB-ROE" or group in ("银行", "保险", "证券")
    checks = {k: dict(v) for k, v in financials.items() if k.startswith("red_flag_")} | extra(pack)
    for key, item in checks.items():
        if is_financial and key not in (
            "red_flag_audit_opinion",
            "red_flag_nonrecurring",
            "red_flag_dividends",
        ):
            item.update(value="不适用", status="不适用", formula="金融企业按专项清单复核", observed=None)
    issues = [v["label"] for v in checks.values() if v["value"] == "触发"]
    missing = [v["label"] for v in checks.values() if v["value"] in (None, "数据不足")]
    verification = review(data)
    topics = verification["topics"]
    levels = [t["status"] for t in topics.values()]
    required = dict(cfg["questions"])
    if is_financial and group not in ("银行", "保险", "证券"):
        required["sector"] = "请指定金融子行业"
    for task in cfg["sector"][group]:
        required[task] = task
    pending = {k: v for k, v in required.items() if k not in topics or topics[k]["status"] == "信息不足"}
    if not any(
        x["verified"]
        and x["group"] in ("independent", "bank", "credit", "insurance", "regulator", "manager", "short")
        for t in topics.values()
        for x in t["items"]
    ):
        pending["independent"] = "缺独立原始证据"
    if not group or (
        group == "通用" and not pack.get("data", {}).get("profile", {}).get("industry", {}).get("value")
    ):
        pending["industry"] = "行业未确认，需先排除金融专项口径"
    # 无形资产很少的企业可能不报商誉，境外报表也未必披露扣非利润。
    # 只有关键数值与必查原件的缺项会单独阻止研究结论。
    critical = ("accrual", "debt") if not is_financial else ()
    for key in critical:
        if checks[key]["value"] == "数据不足":
            pending[key] = checks[key]["label"] + " 缺少关键财务数据"
    for key in ("audit", "channel", "related", "investigations"):
        if not any(
            x["verified"] and x["finding"] != "未知" for x in topics.get(key, {}).get("items", [])
        ):
            pending[key] = required[key]
    if "重大风险" in levels:
        grade = "重大风险"
    elif "较高风险" in levels or checks.get("red_flag_audit_opinion", {}).get("value") == "触发":
        grade = "较高风险"
    elif not pack.get("data", {}).get("financials") or pending:
        grade = "信息不足"
    elif issues or missing or "需关注" in levels:
        grade = "需关注"
    else:
        grade = "低风险"
    from invest.analytics.model_inputs import annual_models

    raw = annual_models(data.get("annual_models", []), day(data["as_of"]), data.get("dechow_base"))
    if data.get("models") and data.get("annual_models"):
        raise DataError("原始年报和外部标准分项不能混填。")
    return dict(
        grade=grade,
        issues=issues,
        missing=missing,
        pending=pending,
        checks=checks,
        financial_sector=is_financial,
        verification=verification,
        models=models(data.get("models") or raw, day(data["as_of"]), is_financial, group),
        piotroski=financials.get("piotroski_score", {}).get("value"),
    )


def headline(result):
    return dict(
        label="财务可信度初筛",
        value=result["grade"],
        source="年报及外部证据",
        explanation=f"异常 {len(result['issues'])} 项，自动检查缺项 {len(result['missing'])} 项，待核实事项 {len(result['pending'])} 项。"
        "初筛不能证明造假或排除造假。筛查等级仅代表需要核查的程度。",
    )


def run(data):
    from invest.analytics.financial import analyze
    from invest.evidence import render
    from invest.records import dated, publish

    cutoff = dated(data)
    pack = data["pack"]
    if not isinstance(pack, dict):
        raise DataError("财务输入必须是内嵌对象。")
    if (
        pack.get("mode") != data["mode"]
        or data["symbol"] != pack["code"]
        or pack.get("type") != "stock"
        or model_type(pack) == "基金型证券"
    ):
        raise DataError("请提供同代码的上市公司数据包。")
    if not 0 <= (cutoff - day(pack["date"])).days <= 3:
        raise DataError("请选择截止日前三天内的资料快照。")
    r = screen(pack, analyze(pack), data)
    r["financial_inputs"] = pack["data"].get("financials", {})
    r["criteria"] = settings("config/fraud_checks.json")
    lines = [
        f"**{data['symbol']} · {r['grade']}**",
        headline(r)["explanation"],
        f"财务输入截面 {pack['date']}。",
        "",
        "## 财务初筛",
    ]
    for c in r["checks"].values():
        lines.append(
            f"- {c['label']} · {c['value'] or '数据不足'} · {c.get('formula', '')} {c.get('reason') or ''}（{c.get('as_of') or '无日期'}，{c.get('source') or '未获取到'}）"
        )
    lines.extend(
        [
            "",
            "## 待核查",
            *[f"- {k} · {v}" for k, v in r["pending"].items()],
            "",
            "## 模型（不代表造假概率）",
        ]
    )
    for name, m in r["models"].items():
        lines.append(
            f"- {name}（{m['source']}） · {m['value'] if m['value'] is not None else '—'} · {m['reason']}"
        )
    lines.extend(
        [
            f"- Piotroski 财务质量分 {r['piotroski'] if r['piotroski'] is not None else '未获取到'}",
            "",
            *render(r["verification"]),
        ]
    )
    return publish("audit", data, r, lines, "财务可信度审查", data["symbol"])
