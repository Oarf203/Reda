"""Z09–12 本地矢量原理图候选提取。公开接口 read(Path(...)) -> 可 JSON 序列化的字典。

页码 page 从 "1" 开始。坐标 x 向右、y 向下。PDF 使用旋转后 MediaBox 左上角的
用户单位，SVG 使用根 viewBox 的用户坐标。texts 保留文字基线、旋转角度与字号，
primitives 保留图元及分类。通过 (page, text_id) 或 (page, primitive) 回查原图元 id。

segments 包含零长度线段，后者另列 zero_length。branches 为三向分支，crossings 为
未确认的交叉。junctions 只有 confirmed=true 才是显式点，形状推断一律为 false。
pins 用 ref 与非空 pin 编号标识，name="" 表示未读出显示名。labels 只收录已定位
文字，ports 为其中的端口。unknown 作用域不能按同名合并。未绑定标注见 unbound。
status=candidates 仅表示提取到候选，verified 始终为 false。不做网络聚类、OCR 或验收。
"""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
from xml.etree.ElementTree import ParseError

from . import vector_pdf, vector_svg
from .fab_io import read_file
from .vector_bind import bind
from .vector_classify import classify
from .vector_geometry import LimitError


_FIELDS = ("parts", "segments", "labels", "junctions", "pins", "ports", "pages", "texts",
           "primitives", "crossings", "overlaps", "zero_length", "branches", "unbound", "issues")


def _result(issue=None):
    out = dict(source="vector", status="unknown", verified=False, review_required=True, model_calls=0)
    out.update({name: [] for name in _FIELDS})
    if issue:
        out["issues"].append(issue)
    return out


def _read(path):
    if (not isinstance(path, Path) or len(path.parts) > 64 or str(path).startswith(("\\\\", "//"))
            or path.drive and not path.is_absolute()):
        raise ValueError("需要本地路径")
    suffix = path.suffix.lower()
    if suffix not in (".svg", ".pdf"):
        return _result("仅支持本地 SVG 或 PDF")
    path = path.absolute()
    if os.name == "nt":
        from ctypes import windll
        if path.drive.startswith("\\\\") or windll.kernel32.GetDriveTypeW(path.anchor) not in (2, 3, 5, 6):
            return _result("不读取远程驱动器")
    parser = vector_pdf if suffix == ".pdf" else vector_svg
    data = read_file(path, limit=parser.MAX_BYTES)
    if not data or (suffix == ".pdf" and not data.startswith(b"%PDF-")):
        return _result("空文件或文件头与格式不符")
    out = _result()
    out.update(format=suffix[1:], sha256=sha256(data).hexdigest(),
               units="pdf_user" if suffix == ".pdf" else "svg_user")
    for page in parser.parse(data):
        classified = classify(page)
        bind(page, classified)
        out["texts"].extend(page["texts"])
        out["primitives"].extend(page["primitives"])
        out["pages"].append({k: page[k] for k in ("page", "width", "height", "rotation", "viewBox") if k in page})
        for name, rows in classified.items():
            out[name].extend(rows)
        if not page["texts"]:
            page["issues"].append("未提取到文字，位号与网络名待复核")
        for message in page["issues"]:
            if len(out["issues"]) < 128:
                out["issues"].append(f'第 {page["page"]} 页 {message}')
    if any(out[k] for k in ("parts", "segments", "labels", "pins")):
        out["status"] = "candidates"
    else:
        out["issues"].append("未获得可定位的电气候选")
    out["counts"] = {name: len(out[name]) for name in _FIELDS}
    # 同一条属性可能被多个引用继承，序列化大小也受预算约束。
    budget = 24 * 1024**2
    for name in _FIELDS:
        for row in out[name]:
            budget -= len(json.dumps(row, allow_nan=False))
            if budget < 0:
                raise LimitError("结果过大")
    return out


def read(path: Path) -> dict:
    """只读提取。异常或超限返回空候选与固定中文诊断，不回显路径、原文或异常栈。"""
    try:
        return _read(path)
    except ImportError:
        return _result("缺少 PDF 解析依赖，请检查 requirements-datasheet.txt 中的 pdfplumber 及 pdfminer.six")
    except subprocess.TimeoutExpired:
        return _result("PDF 解析超时，未返回局部结果")
    except (LimitError, MemoryError, RecursionError):
        return _result("矢量数据、资源或计算量超限，未返回局部结果")
    except (OSError, ValueError, TypeError, ArithmeticError, ParseError, subprocess.SubprocessError):
        return _result("无法读取矢量文件，需检查本地普通文件、格式、加密状态及读取上限")
