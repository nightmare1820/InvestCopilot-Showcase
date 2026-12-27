"""仅区分金融企业、基金及一般企业，用于选择初筛口径。"""
from invest.analytics.common import field

FINANCIAL_WORDS = ("银行", "銀行", "保险", "保險", "券商", "证券", "證券",
                   "banks", "banking", "insurance", "capital markets", "brokerage")


def model_type(pack):
    industry = str(field(pack, "profile", "industry").get("value") or "").casefold()
    name = str(field(pack, "profile", "name").get("value") or "")
    asset_type = str(field(pack, "profile", "asset_type").get("value") or "")

    if asset_type.casefold() in {"etf", "mutualfund"} or (not industry and "ETF" in name.upper()):
        return "基金型证券"
    return "PB-ROE" if any(word in industry for word in FINANCIAL_WORDS) else "反向 DCF"
