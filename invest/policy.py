"""全组合口径。仅展示当前配置与教学阈值的偏差。"""

from math import isclose

from invest.analytics.common import number
from invest.data import DataError
from invest.data import settings


def limits():
    values = settings("config/risk_limits.json")
    for key in (
        "single_stock_pct",
        "stocks_total_pct",
        "theme_fund_pct",
        "issuer_alert_pct",
        "industry_alert_pct",
        "region_alert_pct",
        "crisis_loss_pct",
    ):
        if number(values.get(key)) is None or not 0 <= values[key] <= 100:
            raise DataError(f"请检查 {key} 的百分数。")
    if any(
        not isinstance(values.get(k), bool) for k in ("allow_borrowing", "allow_leveraged_inverse")
    ):
        raise DataError("缺少杠杆或融资开关。")
    return values


def violations(rows, rules, profile, target=False):
    issues, direct, theme = [], {}, {}
    core, stock_sum = 0, 0
    for row in rows:
        weight = row["weight_pct"]
        symbol = row["symbol"]
        if weight == 0:
            continue
        if row["sleeve"] == "core":
            core += weight
        if row["asset_type"] == "stock":
            if row["sleeve"] != "flexible":
                issues.append(f"{symbol} 个股不能归入核心仓")
            issuer = row.get("issuer") or symbol
            direct[issuer] = direct.get(issuer, 0) + weight
            stock_sum += weight
        if row.get("theme"):
            theme[symbol] = theme.get(symbol, 0) + weight
        if row.get("leveraged_inverse") and not rules.get("allow_leveraged_inverse"):
            issues.append(f"{symbol} 杠杆或反向产品不纳入常规投资")
        if row.get("borrowed") and not rules.get("allow_borrowing"):
            issues.append(f"{symbol} 含融资，情景未覆盖借款成本")
        if target and row["asset_type"] == "cash" and weight > profile.get("long_term_cash_pct", 100):
            issues.append("现金权重超过示例值")
    for issuer, w in direct.items():
        if w > rules["single_stock_pct"] + 1e-8:
            issues.append(f"{issuer} 直接持股 {w:.2f}% 超过总资产单股上限 {rules['single_stock_pct']}%")
    if stock_sum > rules["stocks_total_pct"] + 1e-8:
        issues.append(f"直接个股合计 {stock_sum:.2f}% 超过 {rules['stocks_total_pct']}%")
    for code, w in theme.items():
        if w > rules["theme_fund_pct"] + 1e-8:
            issues.append(f"{code} 超过主题基金上限")
    if target and not isclose(core, profile["structure"]["core_funds_pct"], abs_tol=1e-6):
        issues.append("目标未满足核心仓和灵活仓比例")
    return issues


def enforce(rows):
    profile = settings("config/profile.json")
    issues = violations(rows, limits(), profile, True)
    if issues:
        raise DataError("；".join(issues))
