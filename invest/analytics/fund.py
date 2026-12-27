"""基金的绩效、跟踪、费用、任期、规模与持仓指标。"""

from datetime import date
import math
from statistics import fmean

from invest.analytics.risk import (
    TRADING_DAYS, YEARS, aligned_horizon, annualized_return, daily_coverage, daily_returns,
    entry, horizon, max_drawdown, metric, number, read_series, value, volatility, years_earlier,
)
from invest.data import DataError
from invest.records import day, dated, num, publish


def _fund_performance(points, field, benchmark, index_field, years, risk_free):
    period, reason = horizon(points, years)
    as_of = points[-1][0].isoformat() if points else None
    source = field.get("source")
    annual = annualized_return(period) if period else None
    risk_reason = reason
    if period and not daily_coverage(period, years):
        risk_reason = "日频净值观测不足，或历史有超过 15 天的观测间隔。"
    daily = daily_returns(period) if not risk_reason else []
    vol = volatility(daily) if daily else None
    drawdown = max_drawdown(period) if daily else None
    rf_decimal = (1 + risk_free / 100) ** (1 / TRADING_DAYS) - 1 if risk_free is not None and risk_free > -100 else None
    sharpe = ((fmean(daily) - rf_decimal) * TRADING_DAYS / vol
              if rf_decimal is not None and vol else None)
    calmar = annual / abs(drawdown) if annual is not None and drawdown else None
    sharpe_reason = risk_reason or ("净值日收益方差为零或无风险利率配置无效。" if sharpe is None else None)
    calmar_reason = risk_reason or ("样本无回撤，分母为零。" if calmar is None else None)
    metrics = {
        f"annualized_return_{years}y": metric(
            f"{years} 年年化收益", annual * 100 if annual is not None else None, "%", as_of, source, reason,
            method="输入的复权净值，按实际经过天数几何年化。",
        ),
        f"annualized_volatility_{years}y": metric(
            f"{years} 年年化波动率", vol * 100 if vol is not None else None, "%", as_of, source, risk_reason,
        ),
        f"max_drawdown_{years}y": metric(
            f"{years} 年最大回撤", drawdown * 100 if drawdown is not None else None, "%", as_of, source, risk_reason,
        ),
        f"sharpe_{years}y": metric(
            f"{years} 年夏普比率", sharpe, "倍", as_of, source, sharpe_reason,
            risk_free_rate_pct=risk_free,
            method="日均超额收益按 252 日年化，再除以年化波动率。",
        ),
        f"calmar_{years}y": metric(
            f"{years} 年卡玛比率", calmar, "倍", as_of, source, calmar_reason,
            method="几何年化收益除以最大回撤绝对值。",
        ),
    }
    aligned, index, relative_reason = aligned_horizon(points, benchmark, years)
    if not benchmark:
        relative_reason = "没有该基金跟踪指数的可匹配日线。"
    index_end = aligned[-1][0].isoformat() if aligned else None
    sources = " / ".join(filter(None, (source, index_field.get("source")))) or None
    error = excess = None
    if not relative_reason:
        differences = [
            fund_ret - index_ret for fund_ret, index_ret in zip(daily_returns(aligned), daily_returns(index))
        ]
        error = 100 * volatility(differences)
        excess = 100 * (annualized_return(aligned) - annualized_return(index))
    metrics[f"tracking_error_{years}y"] = metric(
        f"{years} 年跟踪误差", error, "%", index_end, sources, relative_reason,
        method="共同日期区间的基金与对照序列收益差的样本标准差，按 252 日年化。",
    )
    metrics[f"benchmark_excess_return_{years}y"] = metric(
        f"{years} 年相对指数年化超额", excess, "百分点", index_end, sources, relative_reason,
        method="相同首末日期年化后相减，需核实分红口径。",
    )
    return metrics


def _fee_metric(pack, keys, label, reason):
    fees = [entry(pack, "profile", key) for key in keys]
    values = [number(field.get("value")) for field in fees]
    complete = all(amount is not None and amount >= 0 for amount in values)
    sources = " / ".join(dict.fromkeys(field["source"] for field in fees if field.get("source"))) or None
    dates = [field["as_of"] for field in fees if field.get("as_of")]
    return metric(
        label, math.fsum(values) if complete else None, "%/年", min(dates) if dates else None, sources,
        None if complete else reason,
        method="相加已披露的经常性费率。申购、赎回与交易执行费用另计。",
    )


def _managers(pack):
    field = entry(pack, "profile", "managers")
    team = field.get("value") or []
    durations = [number(manager.get("tenure_years")) for manager in team if isinstance(manager, dict)]
    tenure = min(durations) if durations and all(item is not None and item >= 0 for item in durations) else None
    changes = entry(pack, "profile", "manager_changes")
    terms = changes.get("value") or []
    return {
        "manager_tenure_years": metric(
            "现任经理最短连续任期", tenure, "年", field.get("as_of"), field.get("source"),
            None if tenure is not None else "当前经理名单或连续任职年限未完整披露。",
            method="按每位现任经理当前连续任期计算，取最短任期。",
        ),
        "manager_changes": metric(
            "历任经理变更记录", terms or None, None, changes.get("as_of"), changes.get("source"),
            None if terms else "未取得包含任职区间的历任基金经理记录。",
        ),
    }


def _scale(pack):
    points, field = read_series(pack, "profile", "scale_history")
    change = (points[-1][1] / points[-2][1] - 1) * 100 if len(points) >= 2 else None
    result = {
        "scale_change_pct": metric(
            "规模较前一期变化", change, "%", points[-1][0].isoformat() if points else None,
            field.get("source"), None if change is not None else "少于两期可核验的基金净资产规模。",
            prior_date=points[-2][0].isoformat() if len(points) >= 2 else None,
        ),
        "scale_trend": metric(
            "净资产规模序列", field.get("value"), field.get("unit"), field.get("as_of"), field.get("source"),
            None if points else "未取得报告期基金净资产规模序列。",
        ),
    }
    return result


def _holdings(pack):
    holdings = entry(pack, "holdings", "top_holdings")
    rows = holdings.get("value") or []
    records = [row for row in rows if isinstance(row, dict)]
    weights = [number(row.get("weight_pct")) for row in records]
    unique = {row.get("code") for row in records if row.get("code")}
    complete = (len(records) == 10 and len(unique) == 10 and
                all(weight is not None and weight >= 0 for weight in weights) and
                math.fsum(weights) <= 100.000001 and
                len({row.get("as_of") for row in records}) == 1 and all(row.get("as_of") for row in records))
    indices = entry(pack, "profile", "tracked_index")
    style = indices.get("value")
    return {
        "top10_weight": metric(
            "前十大披露持仓占净值", math.fsum(weights) if complete else None, "%", holdings.get("as_of"),
            holdings.get("source"), None if complete else "未取得同一报告期内可核对的十项持仓权重。",
            method="汇总同一报告期已披露的前十项持仓权重，分母为基金净资产。",
        ),
        "style": metric(
            "自填跟踪标记", style, None, indices.get("as_of"), indices.get("source"),
            None if style else "缺少可用于识别规模或价值成长风格的跟踪指数或持仓特征。",
            method="仅展示输入的名称。",
        ),
    }


def analyze(pack, settings=None):
    points, field = read_series(pack, "quotes", "adjusted_nav_history")
    benchmark, index_field = read_series(pack, "quotes", "benchmark_history")
    risk_free = number((settings or {}).get("risk_free_rate_pct", 0.0))
    values = {}
    for years in YEARS:
        values.update(_fund_performance(points, field, benchmark, index_field, years, risk_free))
    values["management_custody_fee"] = _fee_metric(
        pack, ("management_fee", "custody_fee"), "管理费与托管费合计", "管理费或托管费率缺失。",
    )
    values["recurring_fee_subtotal"] = _fee_metric(
        pack, ("management_fee", "custody_fee", "sales_service_fee"), "公开经常性费率合计",
        "管理、托管或销售服务费率未完整披露。可查看已取得的管理与托管费小计。",
    )
    detail = entry(pack, "profile", "disclosed_expense_ratio")
    expense = number(detail.get("value"))
    values["all_in_fee"] = metric(
        "基金运作综合费率（年化）", expense, "%/年", detail.get("as_of"), detail.get("source"),
        None if expense is not None else "未取得产品资料概要中的综合费率。已披露费率小计单独列示。",
        method="取产品资料概要披露估算。费用项目和测算期见该概要。",
    )
    values.update(_managers(pack))
    values.update(_scale(pack))
    values.update(_holdings(pack))
    return values

def run(data):
    cutoff = dated(data)
    if not data.get("symbol") or not data.get("data"):
        raise DataError("请填写基金别名和资料。")
    for section in data["data"].values():
        for item in section.values():
            if not item.get("source") or day(item["as_of"]) > cutoff:
                raise DataError("来源缺失或字段日期晚于截止日。")
            for row in item.get("value") if isinstance(item.get("value"), list) else []:
                if row.get("as_of") and day(row["as_of"]) > day(item["as_of"]):
                    raise DataError("明细晚于字段截止日。")
    for key in ("adjusted_nav_history", "benchmark_history"):
        points = entry(data, "quotes", key).get("value", [])
        days = [day(v["as_of"]) for v in points]
        if days != sorted(set(days)) or any(num(v["value"]) <= 0 for v in points):
            raise DataError("净值和指数必须为正，日期需严格递增。")
    for key in ("management_fee", "custody_fee", "sales_service_fee", "disclosed_expense_ratio"):
        if value(data, "profile", key) is not None:
            num(value(data, "profile", key), 0, 100)
    metrics = analyze(data, {"risk_free_rate_pct": num(data.get("risk_free_rate_pct", 0), -99, 100)})
    lines = [
        str(data["symbol"]) + " · 年化费用按输入的份额类别计算。",
        "综合费率和分项可能重叠，不能相加。净值通常已反映运作费用，未模拟申购和赎回费用。",
        "缺失项不按零计算。历史收益不代表未来收益。"
    ]
    for item in metrics.values():
        v = item["value"]
        text = f"{v:.3f} {item['unit'] or ''}" if isinstance(v, (float, int)) else v
        lines.append(f"- {item['label']}　{text if v is not None else item['reason']}")
    return publish("fund", data, {"metrics": metrics}, lines, "基金资料与历史风险")
