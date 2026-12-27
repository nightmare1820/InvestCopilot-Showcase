"""按可确认的披露财期计算滚动财务指标。"""

from __future__ import annotations

from calendar import monthrange
from dataclasses import dataclass
from datetime import date, timedelta
from math import fsum

from invest.analytics.common import day, metric, number


FIELDS = {
    "revenue": "营收", "net_income": "净利润", "net_income_parent": "归母净利润",
    "operating_cash_flow": "经营现金流", "free_cash_flow": "自由现金流",
}
_PERIODS = {"year_to_date": 0, "quarterly": 1, "half_year": 2, "annual": 3}
_MONTHS = {"quarterly": 3, "half_year": 6, "year_to_date": 9, "annual": 12}


@dataclass(frozen=True)
class Flow:
    end: date
    period: str
    half: str | None
    amount: float
    unit: str
    source: str
    published: date | None
    url: str | None
    start: date | None
    formula: str | None
    scope: str | None

    def evidence(self, coefficient=1):
        return {
            "as_of": self.end.isoformat(), "period": self.period, "half": self.half,
            "reported_at": self.published.isoformat() if self.published else None,
            "source": self.source, "url": self.url, "value": self.amount, "unit": self.unit,
            "coefficient": coefficient, "start": self.start.isoformat() if self.start else None,
            "formula": self.formula, "scope": self.scope,
        }


def _month(end, offset):
    year, month = divmod(end.year * 12 + end.month - 1 + offset, 12)
    return date(year, month + 1, min(end.day, monthrange(year, month + 1)[1]))


def _near(first, second, days):
    return abs((first - second).days) <= days


def _flows(pack):
    cutoff = day(pack.get("date"))
    entries = pack.get("data", {}).get("financials", {})
    result = {}
    for key in (*FIELDS, "capital_expenditure"):
        entry = entries.get(key, {})
        rows = entry.get("value")
        observations = {}
        for row in rows if isinstance(rows, list) else ():
            if not isinstance(row, dict):
                continue
            period, half = row.get("period"), row.get("half")
            if period not in _PERIODS or period == "half_year" and half not in {"H1", "H2"}:
                continue
            if period == "year_to_date" and row.get("months") != 9:
                continue
            end, published = day(row.get("as_of")), day(row.get("reported_at") or row.get("filed"))
            start, amount = day(row.get("start")), number(row.get("value"))
            unit, source = row.get("unit") or entry.get("unit"), row.get("source") or entry.get("source")
            if not end or amount is None or not unit or not source or cutoff and (end > cutoff or published and published > cutoff):
                continue
            if start and not _near(end, _month(start, _MONTHS[period]), 19):
                continue
            key_ = (end, period, half)
            old = observations.get(key_)
            if old is None or published and (not old.published or published > old.published):
                observations[key_] = Flow(end, period, half, amount, unit, source, published, row.get("source_url"),
                                          start, row.get("formula"), row.get("basis"))
        result[key] = observations
    return result


def _match(observations, end, period, half=None, tolerance=0):
    valid = [flow for (day_, kind, half_), flow in observations.items()
             if kind == period and half_ == half and _near(day_, end, tolerance)]
    return min(valid, key=lambda flow: abs((flow.end - end).days), default=None)


def _compatible(*flows):
    return all(flows) and len({flow.unit for flow in flows}) == 1 and len(
        {flow.scope for flow in flows}) == 1


def _timeline(series):
    return max((period for rows in series.values() for period in rows),
               key=lambda item: (item[0], _PERIODS[item[1]]), default=None)


def _matched_interim(observations, end, period, half, tolerance):
    latest = _match(observations, end, period, half, tolerance)
    baseline = _match(observations, _month(end, -_MONTHS[period]), "annual", tolerance=21)
    prior = _match(observations, _month(end, -12), period, half, tolerance=21)
    if _compatible(latest, baseline, prior) and (
            not latest.start or 0 < (latest.start - baseline.end).days <= 9) and (
            not prior.start or not baseline.start or _near(prior.start, baseline.start, 7)):
        return [(baseline, 1), (latest, 1), (prior, -1)]
    return []


def _parts(observations, end, tolerance=0):
    if annual := _match(observations, end, "annual", tolerance=tolerance):
        return "annual", [(annual, 1)]
    if half_parts := _matched_interim(observations, end, "half_year", "H1", tolerance):
        return "annual_plus_matched_interim", half_parts
    latest_quarter = _match(observations, end, "quarterly", tolerance=tolerance)
    if latest_quarter:
        # Pick the newest points consecutively, not four arbitrary dates in the window.
        quarters = sorted((flow for flow in observations.values() if flow.period == "quarterly"
                           and flow.end <= end + timedelta(days=tolerance)),
                          key=lambda flow: flow.end, reverse=True)[:4]
        if (len(quarters) == 4 and _compatible(*quarters)
                and all(_near(flow.end, _month(end, -3 * i), 21) for i, flow in enumerate(quarters))
                and all(not newer.start or 0 < (newer.start - older.end).days <= 9
                        for newer, older in zip(quarters, quarters[1:]))):
            return "four_quarters", [(flow, 1) for flow in reversed(quarters)]
    if ytd_parts := _matched_interim(observations, end, "year_to_date", None, tolerance):
        return "annual_plus_matched_interim", ytd_parts
    return None, []


_FORMULAS = {
    "four_quarters": "四个连续真实单季相加。",
    "annual": "报告期截至最近财年末，直接用同一财年的全年值。",
    "annual_plus_matched_interim": "最近财年全年 + 本年累计报告期 − 上年同期累计报告期。",
}


def _result(label, basis, parts, end):
    if not parts:
        return metric(label, None, as_of=end.isoformat() if end else None,
                      reason="最新财期缺少同口径年度、四个连续单季或所需的两期半年数据。",
                      basis=None, reported_at=None, inputs=[])
    flows = [flow for flow, _ in parts]
    publication = max((flow.published for flow in flows), default=None) if all(flow.published for flow in flows) else None
    return metric(label, fsum(flow.amount * coefficient for flow, coefficient in parts), flows[0].unit,
                  max(flow.end for flow in flows).isoformat(), " / ".join(dict.fromkeys(flow.source for flow in flows)),
                  formula=_FORMULAS[basis], basis=basis, reported_at=publication.isoformat() if publication else None,
                  inputs=[flow.evidence(coefficient) for flow, coefficient in parts])


def _yoy(label, current, last, end, *, basis):
    current_amount, last_amount = number(current.get("value")), number(last.get("value"))
    valid = (current_amount is not None and last_amount is not None and last_amount > 0
             and current.get("unit") and current["unit"] == last.get("unit"))
    published = [row.get("reported_at") for row in (current, last)]
    return metric(label, 100 * (current_amount / last_amount - 1) if valid else None, "%",
                  end.isoformat() if end else None,
                  " / ".join(dict.fromkeys(text for row in (current, last) if (text := row.get("source")))) or None,
                  "需要同口径、同币种的去年同期数据，且同比基数为正。",
                  formula="（本期 ÷ 上年同期 − 1）× 100%。", basis=basis,
                  compared_as_of=last.get("as_of"), comparable=bool(valid),
                  reported_at=max(published) if all(published) else None,
                  inputs=[current, last] if current or last else [])


def analyze(pack):
    fields = _flows(pack)
    timeline = _timeline(fields)
    end, period, half = timeline or (None, None, None)
    tolerance = 7 if pack.get("market") == "US" else 0
    latest_half = max((flow.end for points in fields.values() for flow in points.values() if flow.half == "H1"),
                      default=None)
    results = {}
    for field, name in FIELDS.items():
        observations = fields[field]
        basis, parts = _parts(observations, end, tolerance) if end else (None, [])
        results[f"ttm_{field}"] = rolling = _result(f"滚动 12 个月{name}", basis, parts, end)
        current = _match(observations, end, period, half, tolerance) if end else None
        older = _match(observations, _month(end, -12), period, half, tolerance=21) if end else None
        comparable = _compatible(current, older)
        label = f"最新报告期{name}同比"
        results[f"{field}_latest_yoy"] = _yoy(label, current.evidence() if current else {},
                                              older.evidence() if comparable else {}, end, basis=half or period)
        end_matches = [point.end for point in observations.values() if end and _near(point.end, _month(end, -12), 21)]
        older_end = min(end_matches, key=lambda value: abs((value - _month(end, -12)).days), default=None)
        old_basis, old_parts = _parts(observations, older_end, tolerance) if older_end else (None, [])
        old_scope = {flow.scope for flow, _ in old_parts}
        scope = {flow.scope for flow, _ in parts}
        older_rolling = (_result(label, old_basis, old_parts, older_end)
                         if old_parts and len(scope | old_scope) <= 1 else {})
        results[f"ttm_{field}_yoy"] = _yoy(f"滚动 12 个月{name}同比", rolling, older_rolling, end, basis=basis)
        if end and latest_half and latest_half != end:
            ref_basis, ref_parts = _parts(observations, latest_half)
            if ref_parts:
                rolling["half_year_reference"] = _result(f"最近上半年对应的滚动 12 个月{name}", ref_basis, ref_parts, latest_half)
    return results
