"""可选三期年报原始字段。口径见 docs/guide.md，拒绝跨单位和缺行补零。"""

from invest.data import DataError
from invest.records import day, num, source


def annual_models(records, cutoff, base=None):
    values = {}
    for row in records:
        if day(row["available"]) > cutoff:
            continue
        end = day(row["period_end"])
        if end > day(row["available"]) or end in values:
            raise DataError("模型年度重复或先于财期结束日公布。")
        source(row["url"])
        values[end] = row
    periods = sorted(values, reverse=True)[:3]
    if not periods:
        return {}
    if (
        any(not 340 <= (a - b).days <= 390 for a, b in zip(periods, periods[1:]))
        or len({values[k]["unit"] for k in periods}) != 1
    ):
        raise DataError("模型输入需连续年报、同报表币种和金额单位。")

    def get(k, i=0):
        return num(values[periods[i]]["fields"][k])

    def div(a, b):
        if b <= 0:
            raise ZeroDivisionError
        return a / b

    def ratio(a, b, i=0):
        return div(get(a, i), get(b, i))

    def delta(k, i=0):
        return get(k, i) - get(k, i + 1)

    def avg(i):
        return (get("assets", i) + get("assets", i + 1)) / 2

    def m():
        def other(i):
            return 1 - div(get("current_assets", i) + get("ppe", i), get("assets", i))

        def leverage(i):
            return div(get("long_debt", i) + get("current_liabilities", i), get("assets", i))

        return dict(
            DSR=div(ratio("ar", "sales"), ratio("ar", "sales", 1)),
            GMI=div(ratio("gross_profit", "sales", 1), ratio("gross_profit", "sales")),
            AQI=div(other(0), other(1)),
            SGI=div(get("sales"), get("sales", 1)),
            DEPI=div(
                ratio("depreciation", "depreciable_base", 1), ratio("depreciation", "depreciable_base")
            ),
            SGAI=div(ratio("sga", "sales"), ratio("sga", "sales", 1)),
            Accruals=div(get("income_before_extraordinary") - get("cfo"), avg(0)),
            LEVI=div(leverage(0), leverage(1)),
        )

    def f():
        def accrual(i):
            wc = (
                get("current_assets", i)
                - get("cash", i)
                - get("short_investments", i)
                - get("current_liabilities", i)
                + get("short_debt", i)
            )
            nco = (
                get("assets", i)
                - get("current_assets", i)
                - get("investments_advances", i)
                - get("liabilities", i)
                + get("current_liabilities", i)
                + get("long_debt", i)
            )
            fin = (
                get("short_investments", i)
                + get("long_investments", i)
                - get("long_debt", i)
                - get("short_debt", i)
                - get("preferred", i)
            )
            return wc + nco + fin

        return dict(
            rsst_acc=div(accrual(0) - accrual(1), avg(0)),
            ch_rec=div(delta("ar"), avg(0)),
            ch_inv=div(delta("inventory"), avg(0)),
            soft_assets=1 - div(get("ppe") + get("cash"), get("assets")),
            ch_cs=div(get("sales") - delta("ar"), get("sales", 1) - delta("ar", 1)) - 1,
            ch_roa=div(get("earnings"), avg(0)) - div(get("earnings", 1), avg(1)),
            issue=get("issue"),
        )

    def z():
        return dict(
            WC_TA=div(get("current_assets") - get("current_liabilities"), get("assets")),
            RE_TA=ratio("retained", "assets"),
            EBIT_TA=ratio("ebit", "assets"),
            MVE_TL=ratio("equity_market_value", "liabilities"),
            Sales_TA=ratio("sales", "assets"),
        )

    out = {}
    for name, fn in [("Beneish M", m), ("Dechow F", f), ("Altman Z", z)]:
        if fn is f and not base:
            continue
        try:
            out[name] = dict(
                url=values[periods[0]]["url"],
                available=str(max(day(values[k]["available"]) for k in periods)),
                ratios=fn(),
            )
            if fn is f:
                out[name].update(sample_base_rate=base["rate"], sample_source=base["source"])
        except (IndexError, KeyError, ZeroDivisionError):
            out.pop(name, None)
    return out
