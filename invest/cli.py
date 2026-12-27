"""只调用显式列出的本地计算入口。"""
import argparse

from invest import alerts, evidence, portfolio_performance, portfolio_risk
from invest.analytics import bond_fund, fraud, fund
from invest.data import DataError, load_json
from invest.records import dated


def main(argv=None):
    parser = argparse.ArgumentParser(description="InvestCopilot · 离线研究展示")
    jobs = parser.add_subparsers(required=True)
    portfolio = jobs.add_parser("portfolio").add_subparsers(required=True)
    for parent, name, module, label in [
        (portfolio, "risk", portfolio_risk, "持仓重合与压力测试"),
        (portfolio, "performance", portfolio_performance, "现金流与业绩"),
        (jobs, "fund", fund, "基金净值历史与费用"),
        (jobs, "bond-review", bond_fund, "债基资料完整性"),
        (jobs, "evidence", evidence, "证据去重"),
        (jobs, "audit", fraud, "持仓公司的财务异常初筛"),
        (jobs, "alerts", alerts, "已录入事件的关键词筛查"),
    ]:
        sub = parent.add_parser(name, help=label)
        sub.add_argument("--file", required=True, help="项目内的 JSON 相对路径")
        sub.set_defaults(handler=module.run)
    args = parser.parse_args(argv)
    try:
        data = load_json(args.file)
        dated(data)
        return args.handler(data)
    except DataError as exc:
        print(f"无法计算。{exc}")
    except (KeyError, AttributeError, TypeError, IndexError, ValueError, RecursionError,
            ArithmeticError, OSError):
        print("无法计算。请核对 JSON 内容、文件权限及样例格式。")
    return 2
