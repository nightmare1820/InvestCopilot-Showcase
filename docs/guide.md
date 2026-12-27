# 计算说明与复核记录

本页记录展示结果的生成过程。权利范围见 [NOTICE](../NOTICE.md)。所有输入均为虚构，八组演练相互独立。

## 复现环境

Python 3.12 标准库，UTF-8。没有安装步骤或第三方运行依赖。以下为项目根目录下的复核命令。隔离模式关闭用户环境和第三方包目录。Windows 批处理入口 `invest.bat` 传递相同的子命令。

```text
python -I -S -B -X utf8 run.py portfolio risk --file docs/examples/small-funds.json
python -I -S -B -X utf8 run.py portfolio risk --file docs/examples/risk.json
python -I -S -B -X utf8 run.py portfolio performance --file docs/examples/performance.json
python -I -S -B -X utf8 run.py fund --file docs/examples/fund.json
python -I -S -B -X utf8 run.py bond-review --file docs/examples/bond.json
python -I -S -B -X utf8 run.py audit --file docs/examples/audit.json
python -I -S -B -X utf8 run.py evidence --file docs/examples/evidence.json
python -I -S -B -X utf8 run.py alerts --file docs/examples/alerts.json
python -B -S -X utf8 -m unittest discover -s tests -q
```

命令只从 `docs/examples/` 读取 demo 演练，结果写入 `data/results/demo/`，按时间另存。第一条命令生成 [摘要](demo-result.md)、[明细](demo-result.json) 和 [看板](demo.html) 的原始文件。实际模式仅接受 `data/private/` 下的 actual 输入，对应输出隔离在 `data/results/actual/`，采用纯文本、JSON 及转义后的组合 HTML。输出未加密。

## 各模块如何计算

- **组合风险**　按人民币市值加权。资产别名统一后合并同一公司的持仓。两只基金共同持股的较小权重之和，表示披露样本内的重合下限。股票公司未识别比例按已知股票加未分类资产、再扣去已识别公司计算。公司、行业和地区分开观察。利率、股债和公司冲击见 [情景配置](../config/stress_scenarios.json)。对照组合只按输入的假设权重重算，不生成买卖金额或优化权重。
- **业绩**　按日末发生外部资金流的假设，先从当日估值扣除净入金，再与上次估值比较，逐段连乘。资金加权年化只处理现金流符号切换一次的情况。内部划转需要配对。基准采用同日、人民币、含分红口径，单列同现金流的终值差。资料不全时暂停相关计算。
- **基金研究**　复权净值用于历史收益。波动、跟踪误差等需足够密集的观测，费用为输入的百分数。演练有意只放少量净值点，以展示缺失项。债基使用修正久期乘以收益率变化的相反数估算价格变动，收益率变化以基点输入。
- **财务与证据**　公司数据内嵌于 audit 的 pack 字段。年度模型的 annual_models 需要财期、可见日期、来源、同币种同单位的连续年度原始字段。取数口径见 [字段转换](../invest/analytics/model_inputs.py)，计算公式见 [异常初筛](../invest/analytics/fraud.py)。行业不适用或缺项时不补零。证据按主题和原始出处去重，排除截止日后材料。事件模块只筛查输入标题。

[模型局限](limitations.md) · [安全边界](../SECURITY.md)

以上为 AI 生成的研究参考，不构成投资建议。
