"""分析指标的基础格式与金融数值输入处理。"""

from datetime import date
from math import isfinite


def number(value):
    if isinstance(value, (float, int)) and not isinstance(value, bool) and isfinite(value):
        return float(value)
    return None


def day(value):
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def years_before(stamp, years):
    try:
        return stamp.replace(year=stamp.year - years)
    except ValueError:
        return stamp.replace(year=stamp.year - years, day=28)


def field(pack, category, key):
    return pack.get("data", {}).get(category, {}).get(key, {}) or {}


def metric(label, value=None, unit=None, as_of=None, source=None, reason=None, **details):
    result = {"label": label, "value": value, "unit": unit, "as_of": as_of, "source": source,
              "reason": reason if value is None else None}
    return result | details


def annual_latest(pack, key, *, not_after=None):
    entry = field(pack, "financials", key)
    candidates = [row for row in (entry.get("value") or [])
                  if row.get("period") == "annual" and day(row.get("as_of"))
                  and (not_after is None or (day(row["as_of"]) <= not_after
                       and (not (filed := day(row.get("reported_at") or row.get("filed"))) or filed <= not_after)))
                  and number(row.get("value")) is not None]
    if not candidates:
        return {}
    latest = max(candidates, key=lambda row: row["as_of"])
    return {"source": entry.get("source"), "unit": entry.get("unit")} | latest


def sources(*entries):
    return " / ".join(dict.fromkeys(entry["source"] for entry in entries if entry.get("source"))) or None
