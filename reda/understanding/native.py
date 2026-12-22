"""Z01–03 原生档案只读提取。read(Path(...)) 始终返回可 JSON 序列化的候选记录。

PCB 坐标以 mm 表示，原点不平移，从顶面看 X 向右、Y 向上，逆时针为正。
嘉立创板坐标从 mil 转换，底面焊盘局部 Y 先取反；KiCad 板坐标 Y 取反。
layer 为 top/bottom/both 或可定位的 innerN。焊盘锚点不等于异形铜面质心。
原理图保留源坐标，按 page 分隔；其引脚位置只用 point，不能与 PCB x/y 混用。

dependencies 是相对输入目录的文件名列表。folder 还需监视同级 pcb、sch
子树中的 .epcb2/.esch2/.ecfg 和增删的 .eprj3 清单。单文件不读取同名邻件。
status 为 extracted / partial / unknown，仅表示提取情况，不构成电气或制造放行。
"""
from pathlib import Path
import struct
import zipfile
import zlib

from . import native_io, native_kicad, native_lceda
from .native_common import Invalid, issue, require

__all__ = ['read']

_FORMATS = {'.epro', '.epro2', '.eprj3', '.epru', '.epcb', '.esch', '.epcb2', '.esch2',
            '.kicad_pcb', '.kicad_sch'}


def _empty():
    return dict(parts=[], pins=[], segments=[], tracks=[], vias=[], labels=[], junctions=[], pages=[],
                issues=[], dependencies=[], status='unknown', format='', unit='mm', pcb_unit='mm',
                schematic_unit='', parts_source='', board_id='')


def _check(out):
    refs = set()
    for part in out['parts']:
        ref = part['ref'].casefold()
        require(ref not in refs, '位号重复，存在多版或未消歧的多单元器件')
        refs.add(ref)
        if not part['value'] or not part['footprint']:
            issue(out, '部分器件缺少值或封装')
    nets = {}
    for pin in out['pins']:
        key = pin['ref'], pin['pin']
        require(pin['net'] == nets.setdefault(key, pin['net']), '同一引脚存在冲突网络')
    if not out['parts']:
        issue(out, '未提取到明确位号的器件')
    if not out['pins']:
        issue(out, '未提取到引脚网络')
    require(any(out[key] for key in ('parts', 'pins', 'segments', 'tracks', 'vias', 'labels', 'junctions')),
            '没有可提取的受支持图元')


def read(path: Path) -> dict:
    """只读解析一个明确选择的工程或独立文档。歧义、超限和格式错误均不返回局部结果。"""
    result = _empty()
    try:
        require(isinstance(path, (Path, str)), '需要本地文件路径')
        path = Path(path)
        ext = path.suffix.lower()
        require(ext in _FORMATS, '不支持的原生工程类型')
        result['format'] = ext[1:]
        files = native_io.sources(path)
        result['dependencies'] = sorted(files) if ext == '.eprj3' else [path.name]
        out = dict(_empty(), format=result['format'], dependencies=result['dependencies'],
                   _budget=12*1024**2)
        if ext.startswith('.kicad_'):
            native_kicad.extract(files[path.name], ext, out)
        else:
            native_lceda.extract(files, ext, out)
        _check(out)
        del out['_budget']
        out['status'] = 'partial' if out['issues'] else 'extracted'
        return out
    except Invalid as exc:
        issue(result, str(exc))
    except (zipfile.BadZipFile, zipfile.LargeZipFile, zlib.error, struct.error,
            NotImplementedError, RuntimeError, EOFError):
        issue(result, '档案损坏、解压失败或使用了不支持的格式')
    except OSError:
        issue(result, '无法只读访问输入文件或工程目录')
    except (ValueError, KeyError, IndexError, TypeError, AttributeError, ArithmeticError):
        issue(result, '记录缺少必要字段、编码错误或类型无效')
    return result
