"""根据已披露的同口径年报计算财务指标。"""

from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass
from datetime import date
from math import isfinite
from statistics import mean, pstdev

from invest.analytics.rolling_financial import analyze as rolling_metrics


@dataclass(frozen=True)
class Observation:
    value: float | str
    day: date
    unit: str | None
    sources: tuple[str, ...]


def _date(value):
    try:
        return date.fromisoformat(value)
    except (ValueError, TypeError):
        return None


def _usable(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value)


def _source_list(observations):
    return tuple(dict.fromkeys(source for point in observations if point for source in point.sources))


def _derived(value, day, unit, *observations):
    if _usable(value) and day:
        return Observation(value, day, unit, _source_list(observations))
    return None


class AnnualStatements:
    def __init__(self, pack):
        limit = _date(pack.get("date"))
        self.rows = {}
        for field, entry in pack.get("data", {}).get("financials", {}).items():
            if not isinstance(entry.get("value"), list):
                continue
            observations = {}
            for row in entry["value"]:
                if not isinstance(row, dict) or row.get("period") != "annual":
                    continue
                day = _date(row.get("as_of"))
                reported = _date(row.get("reported_at") or row.get("filed"))
                value = row.get("value")
                sources = row.get("source") or entry.get("source")
                if (day and sources and (not limit or day <= limit and (not reported or reported <= limit))
                        and (_usable(value) or field == "audit_opinion" and isinstance(value, str) and value.strip())):
                    observations[day] = Observation(value, day, row.get("unit") or entry.get("unit"), (sources,))
            self.rows[field] = observations
        anchor = next((self.rows[field] for field in ("revenue", "net_income", "total_assets") if self.rows.get(field)), {})
        self.latest = max(anchor, default=None)
        self.tolerance = 7 if pack.get("market") == "US" else 0

    def get(self, field, day):
        values = self.rows.get(field, {})
        if not day or not values:
            return None
        if day in values:
            return values[day]
        fallback = min(values, key=lambda observed: abs((observed - day).days))
        return values[fallback] if abs((fallback - day).days) <= self.tolerance else None

    def ago(self, day, years):
        if not day:
            return None
        year = day.year - years
        target = day.replace(year=year, day=min(day.day, monthrange(year, day.month)[1]))
        anchors = next((self.rows[field] for field in ("revenue", "net_income", "total_assets") if self.rows.get(field)), {})
        candidates = [observed for observed in anchors if abs((observed - target).days) <= 21]
        return min(candidates, key=lambda observed: abs((observed - target).days), default=target)


def _comparable(*points):
    return all(point is not None and _usable(point.value) and point.unit for point in points) and len(
        {point.unit for point in points}) == 1


def _apply(day, unit, operation, *points):
    if not _comparable(*points):
        return None
    return _derived(operation(*(point.value for point in points)), day, unit, *points)


def _divide(a, b, scale=1):
    return scale * a / b if b > 0 else None


def _ratio(day, numerator, denominator, unit="%"):
    scale = 100 if unit == "%" else 1
    return _apply(day, unit, lambda a, b: _divide(a, b, scale), numerator, denominator)


def _roe(statements, day, previous):
    for profit, equity in (("net_income_parent", "parent_equity"), ("net_income", "shareholders_equity")):
        inputs = (statements.get(profit, day), statements.get(equity, day), statements.get(equity, previous))
        if _comparable(*inputs) and inputs[1].value > 0 and inputs[2].value > 0:
            point = _apply(day, "%", lambda p, a, b: p / mean((a, b)) * 100, *inputs)
            return point, f"{'归母' if profit == 'net_income_parent' else '报表'}净利润 ÷ 期初与期末同口径股东权益均值"
    return None, None


def _ebit(statements, day):
    if value := statements.get("ebit", day):
        return value
    before_tax, interest = (statements.get(field, day) for field in ("pretax_income", "interest_expense"))
    unit = before_tax.unit if before_tax else None
    return _apply(day, unit, lambda a, b: a + b if b >= 0 else None, before_tax, interest)


def _ebitda(statements, day):
    if value := statements.get("ebitda", day):
        return value
    ebit = _ebit(statements, day)
    depreciation = statements.get("depreciation_amortization", day)
    return _apply(day, ebit.unit if ebit else None, lambda a, b: a + b if b >= 0 else None, ebit, depreciation)


def _roic(statements, day, previous):
    def capital(end):
        equity, debt, cash = (statements.get(field, end) for field in
                              ("shareholders_equity", "interest_bearing_debt", "cash"))
        return _apply(end, equity.unit if equity else None,
                      lambda a, b, c: a + b - c if b >= 0 and c >= 0 else None, equity, debt, cash)

    points = (_ebit(statements, day), statements.get("pretax_income", day),
              statements.get("income_tax_expense", day), capital(day), capital(previous))
    return _apply(day, "%", lambda e, p, t, a, b: 100 * e * (1 - t / p) / mean((a, b))
                  if p > 0 and 0 <= t <= p and a > 0 and b > 0 else None, *points)


def _margin(statements, day, field):
    return _ratio(day, statements.get(field, day), statements.get("revenue", day))


def _growth(day, current, previous, years):
    return _apply(day, "%", lambda a, b: 100 * ((a / b) ** (1 / years) - 1)
                  if a > 0 and b > 0 else None, current, previous)


def _metric(label, point=None, reason=None, *, unit=None, formula=None, **extra):
    return {"label": label, "value": point.value if point else None,
            "unit": point.unit if point else unit, "as_of": point.day.isoformat() if point else None,
            "source": " / ".join(point.sources) if point and point.sources else None,
            "reason": None if point else reason,
            **({"formula": formula} if formula else {}), **extra}


def _trend(label, points, formula):
    if not points:
        return _metric(label, reason="可比年报的必要财务字段不足。", unit="%", formula=formula)
    latest = points[0]
    entry = _metric(label, latest, formula=formula)
    entry["value"] = [{"as_of": point.day.isoformat(), "value": point.value, "unit": point.unit,
                       "source": " / ".join(point.sources)} for point in reversed(points)]
    entry["source"] = " / ".join(_source_list(points))
    return entry


def _summary(metrics, key, label, points, formula):
    coverage = {"period_count": len(points), "requested_period_count": 5,
                "periods": [point.day.isoformat() for point in points]}
    day = points[0].day if points else None
    for suffix, name, operation, minimum, unit in (
        ("mean", "均值", mean, 1, "%"), ("volatility", "波动", pstdev, 2, "百分点"),
    ):
        value = _derived(operation(point.value for point in points), day, unit, *points) if len(points) >= minimum else None
        metrics[f"{key}_5y_{suffix}"] = _metric(f"近 5 年{label}{name}", value,
            f"至少需要 {minimum} 个可比年度。", unit=unit, formula=f"{formula}，对窗口内有效年份取{'总体标准差' if suffix == 'volatility' else '算术平均'}。",
            coverage=coverage)


def _flag(label, result, formula, points=(), reason=None):
    observations = [point for point in points if point]
    day = max((point.day for point in observations), default=None)
    return {"label": label, "value": None if result is None else ("触发" if result else "未触发"),
            "status": "数据不足" if result is None else ("触发" if result else "未触发"),
            "unit": None, "as_of": day.isoformat() if day else None,
            "source": " / ".join(_source_list(observations)) or None,
            "reason": (reason or "缺少可比财期的必要字段。") if result is None else None, "formula": formula}


def _red_flags(statements, current, previous, current_cash, prior_cash, goodwill, payout):
    flags = {}
    current_revenue, prior_revenue = (statements.get("revenue", day) for day in (current, previous))
    def yoy(a, b):
        return _apply(current, "%", lambda x, y: 100 * (x / y - 1) if x >= 0 and y > 0 else None, a, b)

    growth_revenue = yoy(current_revenue, prior_revenue)
    for field, label in (("accounts_receivable", "应收增速远超营收"), ("inventory", "存货增速远超营收")):
        a, b = (statements.get(field, day) for day in (current, previous))
        growing = yoy(a, b)
        value = growing.value > 0 and growing.value - growth_revenue.value > 20 if growing and growth_revenue else None
        flags[field] = _flag(label, value, "同比增长为正，且比营收同比增速高 20 个百分点以上。",
                             (a, b, current_revenue, prior_revenue))
    flags["cash_conversion"] = _flag("净现比连续低于 0.8",
        current_cash.value < 0.8 and prior_cash.value < 0.8 if current_cash and prior_cash else None,
        "最近两个连续财年均有正净利润，且经营现金流 ÷ 净利润连续低于 0.8 倍。", (current_cash, prior_cash))
    flags["goodwill"] = _flag("商誉占比过高", goodwill.value > 30 if goodwill else None,
                              "年末商誉超过同期净资产 30%。", (goodwill,))
    parent, recurring = (statements.get(field, current) for field in
                         ("net_income_parent", "net_income_excluding_nonrecurring"))
    nonrecurring = _apply(current, "%", lambda a, b: 100 * abs(a - b) / abs(a) if a != 0 else None, parent, recurring)
    flags["nonrecurring"] = _flag("非经常性损益占比过高", nonrecurring.value > 30 if nonrecurring else None,
                                   "|归母净利润 − 扣非归母净利润| ÷ |归母净利润| 超过 30%。", (parent, recurring))
    debt, prior_debt = (statements.get("interest_bearing_debt", day) for day in (current, previous))
    equity = statements.get("shareholders_equity", current)
    debt_share = _ratio(current, debt, equity)
    debt_change = _apply(current, "%", lambda a, b: 100 * (a / b - 1) if a >= 0 and b > 0 else None, debt, prior_debt)
    new_debt = _comparable(debt, prior_debt) and prior_debt.value == 0 and debt.value >= 0
    rising = debt_change.value > 30 if debt_change else debt.value > 0 if new_debt else None
    material = debt_share.value >= 5 if debt_share and debt_share.value >= 0 else None
    debt_result = False if rising is False or material is False else True if rising and material else None
    flags["debt_growth"] = _flag("有息负债快速上升",
        debt_result, "年末有息负债至少占净资产 5%，且同比增幅超过 30% 或从零变为正值。",
        (debt, prior_debt, equity), "未获同口径债务变动或正净资产，无法判断重要性。")
    flags["debt_growth"]["debt_to_equity_pct"] = debt_share.value if debt_share else None
    if material is False:
        flags["debt_growth"]["note"] = "有息负债占净资产低于 5%，仅提示变动。"
    dividends = statements.get("cash_dividends_paid", current)
    income = statements.get("net_income_parent", current) or statements.get("net_income", current)
    unprofitable = _comparable(dividends, income) and income.value <= 0 and dividends.value >= 0
    flags["dividends"] = _flag("分红率异常",
        payout.value > 100 if payout else dividends.value > 0 if unprofitable else None,
        "已付现金股息超过同财年净利润，或净利润非正仍支付现金股息。", (dividends, income))
    opinion = statements.get("audit_opinion", current)
    audit_result = None
    if opinion:
        text = str(opinion.value).casefold().strip()
        if any(word in text for word in ("非标准", "强调事项", "否定意见", "无法表示", "持续经营重大不确定性",
                                        "disclaimer", "adverse", "emphasis", "material uncertainty")):
            audit_result = True
        elif ("无保留意见" in text or text in {"标准无保留", "标准意见", "无保留"}
              or text.startswith(("unmodified", "unqualified"))):
            audit_result = False
        elif "保留意见" in text or text.startswith(("qualified", "modified")):
            audit_result = True
    flags["audit_opinion"] = _flag("审计意见非标准", audit_result, "标准无保留意见为未触发，修订、带强调事项等非标准意见触发。",
                                    (opinion,), "未取得可识别的本期审计意见。")
    if opinion:
        flags["audit_opinion"]["opinion"] = opinion.value
    return flags


def _piotroski(statements, day, past, earlier, gross, gross_prior):
    def pair(field):
        return statements.get(field, day), statements.get(field, past)

    assets, prior_assets = pair("total_assets")
    older_assets = statements.get("total_assets", earlier)
    profit, old_profit = pair("net_income")
    cfo = statements.get("operating_cash_flow", day)
    roa, old_roa = _ratio(day, profit, prior_assets), _ratio(past, old_profit, older_assets)
    cfo_assets = _ratio(day, cfo, prior_assets)
    avg_assets = _apply(day, assets.unit if assets else None, lambda a, b: mean((a, b)) if min(a, b) > 0 else None,
                        assets, prior_assets)
    avg_prior_assets = _apply(past, prior_assets.unit if prior_assets else None,
                              lambda a, b: mean((a, b)) if min(a, b) > 0 else None, prior_assets, older_assets)
    debt, old_debt = pair("long_term_debt")
    leverage, old_leverage = _ratio(day, debt, avg_assets), _ratio(past, old_debt, avg_prior_assets)
    cash_assets, old_cash_assets = pair("current_assets")
    cash_liabilities, old_cash_liabilities = pair("current_liabilities")
    liquidity, old_liquidity = _ratio(day, cash_assets, cash_liabilities), _ratio(past, old_cash_assets, old_cash_liabilities)
    revenue, old_revenue = pair("revenue")
    turnover, old_turnover = _ratio(day, revenue, avg_assets), _ratio(past, old_revenue, avg_prior_assets)
    issuance = statements.get("equity_issuance", day)

    def greater(a, b):
        return a.value > b.value if _comparable(a, b) else None

    checks = (
        ("roa", "总资产收益率为正", roa.value > 0 if roa else None, (roa,)),
        ("operating_cash", "经营现金流为正", cfo_assets.value > 0 if cfo_assets else None, (cfo_assets,)),
        ("roa_change", "总资产收益率同比改善", greater(roa, old_roa), (roa, old_roa)),
        ("accruals", "经营现金流超过净利润", greater(cfo_assets, roa), (cfo_assets, roa)),
        ("leverage", "长期债务 / 平均总资产下降", greater(old_leverage, leverage), (leverage, old_leverage)),
        ("liquidity", "流动比率改善", greater(liquidity, old_liquidity), (liquidity, old_liquidity)),
        ("equity_issuance", "披露的普通股发行所得现金为零",
         issuance.value == 0 if issuance and issuance.value >= 0 else None, (issuance,)),
        ("gross_margin", "毛利率改善", greater(gross, gross_prior), (gross, gross_prior)),
        ("asset_turnover", "总资产周转率改善", greater(turnover, old_turnover), (turnover, old_turnover)),
    )
    available = sum(value is not None for _, _, value, _ in checks)
    points = sum(value is True for _, _, value, _ in checks)
    evidence = []
    for key, label, outcome, inputs in checks:
        point = _derived(int(outcome), day, "分", *inputs) if outcome is not None else None
        evidence.append({"key": key, **_metric(label, point, "缺少可比较财期或字段。", unit="分")})
    combined = [point for _, _, _, inputs in checks for point in inputs]
    result = _derived(points, day, "分", *combined) if available == len(checks) else None
    return _metric("Piotroski F-Score", result, f"九项中仅 {available} 项可核对，未对缺项计零。",
                   unit="分", formula="9 个财务信号各计 0 或 1 分。ROA 使用报表净利润和期初资产，发行项取已披露普通股发行现金。",
                   signals=evidence, observed_signals=available, observed_points=points)


def analyze(pack: dict) -> dict:
    statements = AnnualStatements(pack)
    current = statements.latest
    periods = [statements.ago(current, year) for year in range(6)]
    previous, earlier = periods[1:3]
    roe_formula = "优先用归母净利润和平均归母权益，成对缺失时用报表净利润和期初、期末平均股东权益"
    roic_formula = "EBIT × (1 − 实际所得税率) ÷ 平均投入资本。投入资本 = 股东权益 + 有息负债 − 现金"
    gross_margin = _margin(statements, current, "gross_profit")
    net_margin = _margin(statements, current, "net_income")
    roe, latest_roe_formula = _roe(statements, current, previous)
    annual_info_metrics = {
        "reported_roe_annual": ("报表披露年报 ROE", statements.get("reported_roe", current), "%", "原始披露值，保留供对照。"),
        "roe_latest": ("年报 ROE", roe, "%", latest_roe_formula or roe_formula),
        "roic_latest": ("年报 ROIC", _roic(statements, current, previous), "%", roic_formula),
        "gross_margin": ("年报毛利率", gross_margin, "%", "毛利 ÷ 营收。"),
        "net_margin": ("年报净利率", net_margin, "%", "报表净利润 ÷ 营收。"),
    }
    metrics = {key: _metric(label, point, "缺少计算所需的同口径年报字段。", unit=unit, formula=formula)
               for key, (label, point, unit, formula) in annual_info_metrics.items()}
    roe_pairs = [_roe(statements, a, b) for a, b in zip(periods, periods[1:])]
    # The comparison window uses one profit/equity definition across all years.
    roe_basis = next((formula for point, formula in roe_pairs if point), None)
    roe_points = [point for point, formula in roe_pairs if point and formula == roe_basis]
    roic_points = [value for a, b in zip(periods, periods[1:]) if (value := _roic(statements, a, b))]
    _summary(metrics, "roe", "ROE", roe_points, roe_basis or roe_formula)
    _summary(metrics, "roic", "ROIC", roic_points, roic_formula)
    for key, label, field in (("gross_margin_trend", "近 5 年毛利率趋势", "gross_profit"),
                              ("net_margin_trend", "近 5 年净利率趋势", "net_income")):
        series = [value for day in periods[:5] if (value := _margin(statements, day, field))]
        metrics[key] = _trend(label, series, "按财年计算同币种利润 ÷ 营收。")
    for key, label, field in (("revenue", "营收", "revenue"), ("net_income", "净利润", "net_income"),
                              ("eps", "基本每股收益", "basic_eps")):
        for years in (3, 5):
            end, start = statements.get(field, current), statements.get(field, periods[years])
            cagr = _growth(current, end, start, years)
            formula = "(期末值 ÷ 期初值)^(1 ÷ 年数) − 1。"
            if field == "basic_eps":
                formula += "使用原来源当期公布的基本每股收益，拆股和送转前后需核对是否已重列。"
            metrics[f"{key}_cagr_{years}y"] = _metric(f"{years} 年{label}复合增速", cagr,
                "需要相隔对应财年、同币种且均为正的年报端点。", unit="%", formula=formula)

    def current_value(field):
        return statements.get(field, current)

    operating, income, capex, revenue = (current_value(field) for field in
                                         ("operating_cash_flow", "net_income", "capital_expenditure", "revenue"))
    free_cash = current_value("free_cash_flow") or _apply(current, operating.unit if operating else None,
                                                         lambda a, b: a - b if b >= 0 else None, operating, capex)
    cash_ratio = _ratio(current, operating, income, "倍")
    prior_ratio = _ratio(previous, statements.get("operating_cash_flow", previous),
                          statements.get("net_income", previous), "倍")
    goodwill = _ratio(current, current_value("goodwill"), current_value("shareholders_equity"))
    payout = _ratio(current, current_value("cash_dividends_paid"), current_value("net_income_parent") or income)
    for field, label, value, unit, formula in (
        ("free_cash_flow", "年报自由现金流", free_cash, None, "经营现金流 − 资本开支。"),
        ("net_cash_ratio", "年报净现比", cash_ratio, "倍", "经营现金流 ÷ 正净利润。"),
        ("capex_intensity", "年报资本开支强度", _ratio(current, capex, revenue), "%", "资本开支 ÷ 营收。"),
        ("asset_liability_ratio", "资产负债率", _ratio(current, current_value("total_liabilities"), current_value("total_assets")), "%", "年末总负债 ÷ 总资产。"),
        ("debt_to_ebitda", "有息负债 / EBITDA", _ratio(current, current_value("interest_bearing_debt"), _ebitda(statements, current), "倍"), "倍", "年末有息负债 ÷ 正 EBITDA。"),
        ("interest_coverage", "利息覆盖倍数", _ratio(current, _ebit(statements, current), current_value("interest_expense"), "倍"), "倍", "EBIT ÷ 正的当期利息费用。"),
        ("goodwill_to_equity", "商誉 / 净资产", goodwill, "%", "年末商誉 ÷ 正的股东权益。"),
        ("payout_ratio", "年报现金股息支付率", payout, "%", "本年度支付的普通股现金股息 ÷ 正的归母净利润，归母口径缺失时用报表净利润。"),
    ):
        metrics[field] = _metric(label, value, "必要字段缺失，或分母不为正、财期或币种不可比。", unit=unit, formula=formula)
    metrics["piotroski_score"] = _piotroski(statements, current, previous, earlier, gross_margin,
                                            _margin(statements, previous, "gross_profit"))
    metrics.update({f"red_flag_{key}": record for key, record in
                    _red_flags(statements, current, previous, cash_ratio, prior_ratio, goodwill, payout).items()})
    metrics.update(rolling_metrics(pack))
    return metrics
