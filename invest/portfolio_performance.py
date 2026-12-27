"""账户人民币估值含当日末外部流水。内部交易按实付或实收金额归因。"""

from collections import defaultdict
from math import exp, sqrt
from statistics import mean, stdev

from invest.data import DataError
from invest.data import settings
from invest.records import dated, day, num, publish


def annual_irr(cash):
    # 仅接受净现金流符号只变更一次的常规情形，避免多根误导。
    rows = sorted((t, v) for t, v in cash.items() if abs(v) > 1e-8)
    if (
        len(rows) < 2
        or rows[0][1] >= 0
        or rows[-1][1] <= 0
        or sum((a[1] > 0) != (b[1] > 0) for a, b in zip(rows, rows[1:])) != 1
    ):
        return None

    def npv(x):
        anchor = rows[0][0] if x >= 0 else rows[-1][0]
        return sum(v * exp(-x * (t - anchor).days / 365) for t, v in rows)

    low, high = -30, 30
    if npv(low) < 0 or npv(high) > 0:
        return None
    for _ in range(100):
        mid = (low + high) / 2
        if npv(mid) > 0:
            low = mid
        else:
            high = mid
    return (exp((low + high) / 2) - 1) * 100


def evaluate(data):
    end = dated(data)
    cfg = settings("config/benchmarks.json")
    if data.get("currency") != cfg["currency"] or not data.get("source"):
        raise DataError("需提供人民币估值及流水来源。")
    snaps = data["snapshots"]
    dates = [day(s["date"]) for s in snaps]
    if len(dates) < 2 or sorted(set(dates)) != dates or dates[-1] != end:
        raise DataError("至少提供两个递增的不重复估值日，末日须等于 as_of。")
    values = [num(s["value"], 0) for s in snaps]
    if values[0] <= 0:
        raise DataError("首日使用首笔入金后的正估值，入金不再列入流水。")
    flows = defaultdict(float)
    transfer = defaultdict(list)
    contribution = defaultdict(float)
    seen = set()
    recorded = defaultdict(float)
    for tx in data.get("transactions", []):
        t = day(tx["date"])
        key = tx["id"]
        if not key or key in seen or not dates[0] < t <= end:
            raise DataError("流水编号重复或超出区间。")
        seen.add(key)
        kind = tx["kind"]
        amt = num(tx["amount"], 0)
        if tx.get("currency", "CNY") != "CNY":
            if not tx.get("fx_source"):
                raise DataError("外币流水须写明实际汇率来源。")
            amt *= num(tx["cny_per_unit"], 1e-12)
        recorded[kind] += amt
        if kind in ("deposit", "withdrawal"):
            if t not in dates:
                raise DataError("每笔外部现金流所在日期都需要期末估值。")
            flows[t] += amt if kind == "deposit" else -amt
        elif kind in ("transfer_in", "transfer_out"):
            transfer[tx["pair"]].append((tx["account"], amt if kind == "transfer_in" else -amt))
        elif kind in ("buy", "sell", "dividend", "fee", "tax", "interest", "fx_cost"):
            sign = 1 if kind in ("sell", "dividend", "interest") else -1
            contribution[tx.get("symbol", "公共费用及利息")] += sign * amt
        else:
            raise DataError(f"未知流水类型 {kind}。")
    for pair, entries in transfer.items():
        if (
            not pair
            or len(entries) != 2
            or entries[0][0] == entries[1][0]
            or abs(sum(v for _, v in entries)) > 0.005
        ):
            raise DataError("内部划转须在不同账户中成对等额，换汇差额单列。")
    if data.get("complete") is not True:
        return dict(final_cny=values[-1], issues=["出入金或估值不全，暂停计算业绩。"], recorded=recorded)
    issues = []
    peak = nav = 1.0
    peak_day = dates[0]
    worst = 0
    trough = peak_day
    high = 1.0
    start = peak_day
    recovery = None
    returns = []
    cash = {dates[0]: -values[0]}
    unit_values = [dict(date=str(start), nav=1.0, value=values[0])]
    for i, t in enumerate(dates[1:], 1):
        if values[i - 1] <= 0 or values[i] - flows[t] < 0:
            raise DataError("请检查净值和期末出入金，中途归零请分段评价。")
        sub = (values[i] - flows[t]) / values[i - 1]
        if sub == 0 and i < len(dates) - 1:
            raise DataError("区间归零后需分段计算。")
        returns.append(sub - 1)
        nav *= sub
        cash[t] = -flows[t]
        if nav >= peak:
            peak = nav
            peak_day = t
        loss = nav / peak - 1
        if loss < worst:
            worst = loss
            start = peak_day
            trough = t
            high = peak
            recovery = None
        if worst < 0 and recovery is None and t > trough and nav >= high:
            recovery = t
        unit_values.append(
            dict(date=str(t), nav=nav, value=values[i], external=flows[t], drawdown_pct=100 * loss)
        )
    cash[end] += values[-1]
    net = values[0] + sum(flows.values())
    pnl = values[-1] - net
    capital = data.get("since_inception") is True and net > 0
    if not capital:
        issues.append("非首笔投入起算或净投入非正，不推算本金亏损比例。")
    principal = max(0, -pnl / net * 100) if capital else None
    if capital and principal >= settings("config/profile.json")["principal_loss_boundary_pct"]:
        issues.append("已触及演练配置的本金亏损观察线。")
    irr = annual_irr(cash)
    if irr is None:
        issues.append("资金流不常规或无唯一可用解，资金加权年化不展示。")
    benchmarks = {}
    for name, label in cfg["series"].items():
        meta = data.get("benchmarks", {}).get(name, {})
        if (
            not meta.get("source")
            or meta.get("currency") != "CNY"
            or meta.get("total_return") is not True
            or any(s.get(name) is None for s in snaps)
        ):
            issues.append(label + " 缺同日人民币含分红口径。")
            continue
        levels = [num(s[name], 1e-12) for s in snaps]
        wealth = values[0]
        for i, t in enumerate(dates[1:], 1):
            wealth = wealth * levels[i] / levels[i - 1] + flows[t]
            if wealth < 0:
                break
        if wealth < 0:
            issues.append(label + " 无法支持相同的取款路径。")
            continue
        ratio = levels[-1] / levels[0]
        benchmarks[name] = dict(
            label=label,
            return_pct=(ratio - 1) * 100,
            excess_pp=(nav - ratio) * 100,
            final_cny=wealth,
            difference_cny=values[-1] - wealth,
        )
    attribution = {}
    if data.get("trades_complete") is True and all("positions" in s for s in (snaps[0], snaps[-1])):
        for snap, sign in [(snaps[0], -1), (snaps[-1], 1)]:
            if sum(num(v, 0) for v in snap["positions"].values()) > snap["value"] + 0.01:
                raise DataError("证券市值超过账户总额。")
            for code, amt in snap["positions"].items():
                contribution[code] += sign * amt
        attribution = dict(contribution)
        attribution["未归因差额（含现金汇兑）"] = pnl - sum(contribution.values())
    else:
        issues.append("缺首末持仓或完整交易明细，暂不归因。")
    sharpe = None
    if (
        data.get("daily") is True
        and len(returns) >= cfg["annual_periods"]
        and max((b - a).days for a, b in zip(dates, dates[1:])) <= 7
        and stdev(returns) > 0
    ):
        n = cfg["annual_periods"]
        sharpe = (mean(returns) - cfg["risk_free_pct"] / 100 / n) * sqrt(n) / stdev(returns)
    else:
        issues.append("未满足完整日频观察年要求或波动为零，夏普比率未计算。")
    return dict(
        final_cny=values[-1],
        net_invested_cny=net if capital else None,
        period_base_plus_flows_cny=net,
        pnl_cny=pnl,
        principal_loss_pct=principal,
        twr_pct=(nav - 1) * 100,
        irr_pct=irr,
        drawdown_pct=worst * 100,
        high_date=str(start),
        trough_date=str(trough),
        recovered_on=str(recovery) if recovery else None,
        recovery_days=(recovery - start).days if recovery else None,
        sharpe=sharpe,
        benchmarks=benchmarks,
        history=unit_values,
        attribution=attribution,
        issues=issues,
        recorded=recorded,
        config=cfg,
    )


def run(data):
    r = evaluate(data)
    lines = ["人民币口径。先计算当日收益，再计入日末外部资金。回撤限于所给估值日。"]
    if "twr_pct" not in r:
        return publish("performance", data, r, lines + r["issues"], "资料不足")
    for key, title in {
        "final_cny": "期末资产 元",
        "net_invested_cny": "累计净投入 元",
        "pnl_cny": "区间损益 元",
        "principal_loss_pct": "本金亏损 %",
        "twr_pct": "时间加权累计收益 %",
        "irr_pct": "资金加权年化 %",
        "drawdown_pct": "最大回撤 %",
        "high_date": "高点",
        "trough_date": "低点",
        "recovered_on": "恢复日期",
        "recovery_days": "从高点到恢复的天数",
        "sharpe": "夏普比率",
    }.items():
        val = r.get(key)
        lines.append(
            f"- {title}　"
            + (f"{val:,.2f}" if isinstance(val, (int, float)) else val or "未获取到或尚未恢复")
        )
    for row in r.get("benchmarks", {}).values():
        lines.append(
            f"- {row['label']}　累计收益 {row['return_pct']:.2f}%，组合超额 {row['excess_pp']:+.2f} 个百分点，同现金流期末差额 {row['difference_cny']:+,.2f} 元。"
        )
    lines.extend(f"- {key} 贡献 {v:+,.2f} 元" for key, v in r.get("attribution", {}).items())
    lines.extend(f"- {x}" for x in r["issues"])
    return publish("performance", data, r, lines, "投资业绩与归因")
