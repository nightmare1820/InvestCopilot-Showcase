"""本地输出。实际输入与演练完全分开，不自动打开文件、请求链接或覆盖旧记录。"""
from datetime import date
from math import isfinite
from urllib.parse import urlsplit
import json
import re

from invest.data import DataError, local_dir, now

DISCLAIMER = "以上为 AI 生成的研究参考，不构成投资建议。"


def day(s):
    try:
        return date.fromisoformat(str(s))
    except ValueError as exc:
        raise DataError("日期应为 YYYY-MM-DD。") from exc


def num(v, lo=None, hi=None):
    if (not isinstance(v, (int, float)) or isinstance(v, bool) or not isfinite(v)
            or (lo is not None and v < lo) or (hi is not None and v > hi)):
        raise DataError("数值缺失、非有限或超出范围。")
    return v


def dated(data):
    if data.get("mode") not in ("demo", "actual"):
        raise DataError("请明确指定 demo 或 actual。")
    when = day(data.get("as_of", data.get("date")))
    if when > now().date():
        raise DataError("分析日期不能晚于今天。")
    return when


def source(url):
    if not isinstance(url, str) or not re.fullmatch(r"https://[^\s<>()\[\]\\]+", url):
        raise DataError("请提供 HTTPS 来源，仅用于定位资料。")
    parts = urlsplit(url)
    if not parts.hostname or parts.username is not None:
        raise DataError("来源链接不应包含登录信息。")
    return url


def publish(kind, data, result, lines, title, symbol=""):
    mode = data["mode"]
    when = dated(data).isoformat()
    demo = mode == "demo"
    folder = local_dir("data/results/" + mode)
    folder.mkdir(exist_ok=True, parents=True)
    stem = kind + "_" + now().strftime("%Y%m%d_%H%M%S_%f")
    result = result | dict(kind=kind, mode=mode, as_of=when, schema=3)
    label = "虚构演练" if demo else "本地实际资料 · 请勿分享"
    report = [
        f"# {title} · {label}", "", f"资料截至 {when}。仅作方法演示，输入未经第三方验证。",
        "本地输出含组合与金额等明文信息。情景结果不代表最大损失，也不能预测未来收益。", "",
        *lines, "", DISCLAIMER,
    ]
    # 不附加整份原始输入、个人配置或文件路径。实际报告使用纯文本。
    files = {".json": json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False),
             ".md" if demo else ".txt": "\n".join(report)}
    if kind == "risk":
        from invest.dashboard import page
        files[".html"] = page(result)
    for ext, content in files.items():
        with (folder / (stem + ext)).open("x", encoding="utf-8", newline="\n") as f:
            f.write(content + "\n")
    print(f"已保存 data/results/{mode}/{stem} " + " ".join(files))
    return 0
