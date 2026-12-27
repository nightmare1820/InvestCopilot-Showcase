"""不含脚本或外部资源的单文件组合看板。所有数值来自风险命令。"""
from html import escape

from invest.records import DISCLAIMER

STYLE = """
*{box-sizing:border-box}
body{margin:0;background:#f3f5f1;color:#163633;font:16px/1.65 system-ui,"Microsoft YaHei",sans-serif;font-variant-numeric:tabular-nums}
main{width:min(1024px,93%);margin:34px auto 56px}
header{background:#103c38;color:#fff;padding:30px 32px;border-radius:18px}
nav, .pair{display:flex;gap:12px;align-items:center;justify-content:space-between;flex-wrap:wrap}
nav b{letter-spacing:.7px;color:#b0edd7}nav span{font-size:14px}
h1{font-size:clamp(26px,4vw,38px);margin:22px 0 4px;line-height:1.3}
header p{color:#d5e8e4;margin:10px 0 0}p{margin:8px 0}
h2{font-size:20px;margin:0 0 12px}h3{font-size:17px;margin:0 0 10px}
article{margin:16px 0;background:white;border:1px solid #dce5df;padding:21px 26px;border-radius:15px;overflow-wrap:anywhere}
.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
.grid article{margin:0}.pair strong{font-size:28px;color:#0b6958}
small,footer{color:#526662;font-size:14px}.note{background:#fff5dc;border-color:#edd9ab;color:#63471e}
.bar{height:8px;background:#ecf0ec;border-radius:8px;overflow:hidden;margin:5px 0 13px}
.bar i{display:block;background:#178875;height:100%}
summary{cursor:pointer;font-weight:bold}
table{width:100%;border-collapse:collapse;font-size:15px}
th,td{padding:10px 6px;text-align:right;border-bottom:1px solid #e7ece8}
th:first-child,td:first-child{text-align:left}
th{color:#40675c}td:nth-child(3){font-weight:bold;color:#a64b29}
details{margin-top:12px}.scroll{overflow-x:auto}footer{margin-top:22px}
@media(max-width:650px){.grid{grid-template-columns:1fr}article,header{padding:18px}table{min-width:470px}main{margin-top:14px}}
"""
LABELS = {"equity": "基金持有股票", "direct": "直接持股", "bond": "债券", "cash": "基金内现金"}


def bars(values):
    parts = []
    for label, weight in sorted(values.items(), key=lambda x: -x[1]):
        parts.append(f'<div class="pair"><span>{escape(LABELS.get(label, label))}</span>'
                     f'<b>{weight:.2f}%</b></div><div class="bar">'
                     f'<i style="width:{min(weight, 100):.3f}%"></i></div>')
    return "".join(parts) or "没有可比数据"


def panel(block, title, total):
    groups = block["groups"]
    rows = [f'<article><div class="pair"><h2>{title}</h2><strong>¥{total:,.2f}</strong></div>',
            bars({item["symbol"]: item["weight_pct"] for item in block["holdings"]}), '</article>',
            '<div class="grid"><article><h2>共同持股</h2>']
    for pair in block["overlap"]:
        names = escape(" × ".join(pair["funds"]))
        shared = escape("、".join(pair["companies"])) or "披露样本内无共同公司"
        rows.append(f'<div class="pair">{names}<strong>{pair["overlap_pct"]:.2f}%</strong></div>'
                    f'<p>{shared}</p>')
    if not block["overlap"]:
        rows.append("<p>没有可比的基金对，不能据此推断无重合。</p>")
    rows.append('<small>逐家公司取两只基金已披露权重的较小值再加总。只比较披露样本。</small></article>')
    rows.append('<article><h2>这些钱投向了哪些公司？</h2>' + bars(groups["issuers"])
                + f'<small>占整个组合的比例。未穿透至具体公司的部分为 {block["unknown"]["issuers"]:.2f}%。</small></article></div>')
    rows.append('<article><h2>分布与披露范围</h2>')
    for axis, label in [("classes", "资产类别"), ("industries", "行业"), ("regions", "地区")]:
        rows.append(f'<details><summary>{label}　未覆盖 {block["unknown"][axis]:.2f}%</summary>'
                    + bars(groups[axis]) + '</details>')
    rows.append('</article><article class="note"><h2>先核对这些限制</h2>')
    for issue in block["missing"] + block["violations"] + block["alerts"]:
        rows.append(f'<p>· {escape(issue)}</p>')
    rows.append('<p>观察线仅作演练。未触发提醒也可能存在集中风险。</p></article>')
    rows.append('<article><h2>如果市场发生变化</h2><p>各情景独立，不叠加。表中只计算已覆盖部分。'
                '未覆盖资产仍可能发生损失。</p><div class="scroll"><table><thead><tr>'
                '<th>假设</th><th>组合变化</th><th>人民币变动</th><th>未覆盖</th></tr></thead><tbody>')
    for name, item in block["stress"].items():
        pct, cny = item["change_pct"], item["cny"]
        known = item["unknown_pct"] < 100 - 1e-6
        pct_text = f"{pct + 0:+.2f}%" if known else "无数据"
        cny_text = f"{cny + 0:+,.2f}" if known else "无数据"
        rows.append(f'<tr><td>{escape(name)}</td><td>{pct_text}</td><td>{cny_text}</td>'
                    f'<td>{item["unknown_pct"]:.2f}%</td></tr>')
    rows.append('</tbody></table></div></article>')
    return "".join(rows)


def page(result):
    mode = "虚构演练" if result["mode"] == "demo" else "实际资料 · 请勿分享"
    parts = [
        '<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">',
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; '
        'style-src \'unsafe-inline\'; base-uri \'none\'; form-action \'none\'">',
        '<meta name="viewport" content="width=device-width, initial-scale=1">',
        '<title>InvestCopilot · 基金组合风险</title><style>', STYLE, '</style></head><body><main>',
        f'<header><nav><b>InvestCopilot</b><span>{mode}　·　{escape(result["as_of"])}</span></nav>',
        '<h1>持有不同基金，风险分散了吗？</h1>',
        '<p>先看共同持股，再看投入金额加权后的公司占比。压力测试不预测收益，也无法确定最大亏损。</p></header>',
        panel(result["current"], "组合市值", result["total"]),
    ]
    if "target" in result:
        parts.append(panel(result["target"], "输入的假设组合", result["post_total"]))
    parts.append('<article><details><summary>查看情景参数</summary>')
    for name, moves in result["assumptions"]["scenarios"].items():
        desc = "、".join(f"{LABELS[k]} {v:+g}%" for k, v in moves.items())
        parts.append(f"<p>{escape(name)}　{escape(desc)}，现金不变</p>")
    for name, spec in result["assumptions"]["specific"].items():
        parts.append(f'<p>{escape(name)}　{spec["shock"]:+g}%</p>')
    parts.append(f"</details></article><footer>离线展示 · 输入未经独立验证。{DISCLAIMER}</footer></main></body></html>")
    return "\n".join(parts)
