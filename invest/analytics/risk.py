"""用已收录的每日价格计算走势与市场风险。"""

from datetime import date
import math
from statistics import covariance, fmean, stdev, variance


YEARS = (1, 3, 5)
TRADING_DAYS = 252
CALENDAR_DAYS = 365.2425
MAX_GAP_DAYS = 15
MIN_DAILY_OBSERVATIONS = 200


def metric(label, value, unit, as_of=None, source=None, reason=None, **details):
    return {
        "label": label, "value": value, "unit": unit, "as_of": as_of,
        "source": source, "reason": reason, **details,
    }


def number(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
        return value
    return None


def entry(pack, category, key):
    field = pack.get("data", {}).get(category, {}).get(key, {})
    return field if isinstance(field, dict) else {}


def value(pack, category, key):
    return entry(pack, category, key).get("value")


def read_series(pack, category, key):
    field = entry(pack, category, key)
    points = {}
    for row in field.get("value") or ():
        if not isinstance(row, dict):
            continue
        amount = number(row.get("value"))
        if amount is None or amount <= 0:
            continue
        try:
            day = date.fromisoformat(row.get("as_of"))
        except (TypeError, ValueError):
            continue
        points[day] = amount
    return sorted(points.items()), field


def years_earlier(day, years):
    try:
        return day.replace(year=day.year - years)
    except ValueError:
        return day.replace(year=day.year - years, day=28)


def horizon(points, years):
    if not points:
        return [], "没有可用的历史序列。"
    anchor = years_earlier(points[-1][0], years)
    start = next((index for index in range(len(points) - 1, -1, -1) if points[index][0] <= anchor), None)
    if start is None or (anchor - points[start][0]).days > MAX_GAP_DAYS:
        coverage = (points[-1][0] - points[0][0]).days / CALENDAR_DAYS
        return [], f"序列不足以匹配 {years} 年前的起点，目前跨度约 {coverage:.2f} 年。"
    return points[start:], None


def daily_coverage(points, years):
    if not points:
        return False
    return (len(points) - 1 >= MIN_DAILY_OBSERVATIONS * years
            and all((day - prior).days <= MAX_GAP_DAYS for (prior, _), (day, _) in zip(points, points[1:])))


def daily_returns(points):
    return [amount / prior - 1 for (_, prior), (_, amount) in zip(points, points[1:])]


def annualized_return(points):
    elapsed = (points[-1][0] - points[0][0]).days / CALENDAR_DAYS
    return (points[-1][1] / points[0][1]) ** (1 / elapsed) - 1


def max_drawdown(points):
    peak = points[0][1]
    result = 0.0
    for _, amount in points:
        peak = max(peak, amount)
        result = min(result, amount / peak - 1)
    return result


def volatility(returns):
    return stdev(returns) * math.sqrt(TRADING_DAYS)


def aligned_horizon(asset, benchmark, years):
    index = dict(benchmark)
    pairs = [(day, price, index[day]) for day, price in asset if day in index]
    local, reason = horizon([(day, amount) for day, amount, _ in pairs], years)
    comparable = [(day, index[day]) for day, _ in local]
    if asset and pairs and (asset[-1][0] - pairs[-1][0]).days > MAX_GAP_DAYS:
        reason = "基准最新共同观测日落后标的超过 15 天。"
    if not reason and not daily_coverage(local, years):
        reason = "共同交易日不足，或序列有超过 15 天的观测间隔。"
    return local, comparable, reason


def _risk_horizon(points, benchmark, series, index_series, years):
    values = {}
    local, reason = horizon(points, years)
    series_source = series.get("source")
    as_of = points[-1][0].isoformat() if points else None
    if local and not daily_coverage(local, years):
        reason = "日频观测不足，或历史有超过 15 天的观测间隔。"
    stats = (
        ("annualized_volatility", "年化波动率", lambda: 100 * volatility(daily_returns(local))),
        ("max_drawdown", "最大回撤", lambda: 100 * max_drawdown(local)),
    )
    for key, label, compute in stats:
        values[f"{key}_{years}y"] = metric(
            f"{years} 年{label}", None if reason else compute(), "%", as_of, series_source, reason,
        )
    paired, index, reason = aligned_horizon(points, benchmark, years)
    beta = None
    if not reason:
        relative_returns = daily_returns(index)
        index_variance = variance(relative_returns)
        if index_variance > 0:
            beta = covariance(daily_returns(paired), relative_returns) / index_variance
        else:
            reason = "市场指数日收益方差为零。"
    comparison_source = " / ".join(filter(None, (series_source, index_series.get("source")))) or None
    values[f"beta_{years}y"] = metric(
        f"{years} 年市场 Beta", beta, "倍", paired[-1][0].isoformat() if paired else None,
        comparison_source, reason, observations=len(paired) - 1 if paired else 0,
    )
    return values


def analyze(pack):
    points, series = read_series(pack, "quotes", "price_history")
    benchmark, index_series = read_series(pack, "quotes", "benchmark_history")
    values = {}
    for years in YEARS:
        values.update(_risk_horizon(points, benchmark, series, index_series, years))

    recent = points[-200:]
    available = len(recent) == 200 and all(
        (day - prior).days <= MAX_GAP_DAYS for (prior, _), (day, _) in zip(recent, recent[1:])
    )
    average = fmean(amount for _, amount in recent) if available else None
    as_of = points[-1][0].isoformat() if points else None
    reason = None if available else "缺少 200 个连续交易日的复权收盘观测。"
    values["ma200"] = metric("200 日均线（复权）", average, series.get("unit"), as_of, series.get("source"), reason)
    values["distance_to_ma200"] = metric(
        "价格相对 200 日均线", (points[-1][1] / average - 1) * 100 if average else None,
        "%", as_of, series.get("source"), reason,
    )
    return values
