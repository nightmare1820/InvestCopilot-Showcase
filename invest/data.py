"""本地边界。仅接受根目录内指定位置的 UTF-8 JSON，拒绝跨目录引用。"""
from datetime import datetime
import json
from math import isfinite
from pathlib import Path
import re


class DataError(ValueError):
    pass


ROOT = Path(__file__).resolve().parent.parent


def now():
    return datetime.now().astimezone()


def pairs(items):
    result = {}
    for key, value in items:
        if key in result:
            raise DataError("JSON 字段重复。")
        result[key] = value
    return result


def validate(obj, depth=0):
    if depth > 32:
        raise DataError("JSON 嵌套过深。")
    if isinstance(obj, dict):
        for key, value in obj.items():
            validate(key, depth + 1)
            validate(value, depth + 1)
    elif isinstance(obj, list):
        for value in obj:
            validate(value, depth + 1)
    elif isinstance(obj, str):
        if re.search(r'[\x00-\x1f<>\ud800-\udfff\u202a-\u202e\u2066-\u2069]|!\[', obj):
            raise DataError("请使用不含控制字符、标签和图片标记的单行文字。")
    elif isinstance(obj, float) and not isfinite(obj):
        raise DataError("数值必须有限。")


def local_dir(name):
    path = ROOT
    for part in name.split("/"):
        path = path / part
        if path.is_symlink() or path.is_junction() or path.resolve() != path:
            raise DataError("目录不能使用重定向。")
    return path


def load_json(name, *, config=False):
    path = Path(name)
    if (path.is_absolute() or path.drive or path.root or ".." in path.parts
            or not re.fullmatch(r"[\w.-]+\.json", path.name)):
        raise DataError("请提供项目内的相对 JSON 文件名。")
    folder = path.parent.as_posix()
    permitted = {"config": None} if config else {"docs/examples": "demo", "data/private": "actual"}
    if folder not in permitted:
        raise DataError("演练只读 docs/examples，实际资料只读 data/private。")
    src = local_dir(folder) / path.name
    if src.is_symlink() or not src.is_file() or src.resolve() != src or src.stat().st_size > 8_000_000:
        raise DataError("文件缺失、为链接或超过 8 MB。")
    obj = json.loads(src.read_text(encoding="utf-8-sig"), object_pairs_hook=pairs)
    if not isinstance(obj, dict):
        raise DataError("需要 JSON 对象。")
    validate(obj)
    if not config and obj.get("mode") != permitted[folder]:
        raise DataError("模式与文件目录不匹配。")
    if not config:
        def mode_check(value):
            if isinstance(value, list):
                for part in value:
                    mode_check(part)
            elif isinstance(value, dict):
                if value.get("mode", obj["mode"]) != obj["mode"]:
                    raise DataError("资料内部包含不同模式。")
                for part in value.values():
                    mode_check(part)
        mode_check(obj)
    return obj


def settings(name):
    return load_json(name, config=True)
