"""Z06/07 制造资料只读交叉核对。

audit(paths, parts, pins) 的原生坐标以 PCB 设计原点为基准，顶视右上为正，
单位 mm，底面同坐标系；rotation 为从 +X 逆时针的度数。只比 Ref 原点，
不拟合偏移、不自动镜像。器件 layer 为 top/bottom，引脚另可为 both。

status 只描述这里列出的资料一致性。fail 有明确错误，unverified 缺证据，
pass 也不证明电路意图、完整 CAM 可制造性或 DRC。issues 含来源和位号，
parts 为板上 BOM 展开行，purchases 为无位号的外购候选。没有确认 MPN
时不以 Comment、Device 或 Supplier Part 替代。所有输出均为 JSON 数据。
"""
import hashlib
import math
import re
from pathlib import Path, PurePosixPath

from . import fab_cam, fab_probe
from .fab_io import MAX_TOTAL, MB, archive, read_file
from .fab_tables import table

_REQUIRED = {'top': '顶铜 GTL', 'bottom': '底铜 GBL', 'outline': '板框 GKO'}
_TABLES = {'.csv', '.tsv', '.xlsx'}
_NAMES = {'bom': 'BOM', 'pnp': '贴片表', 'probe': '飞针', 'native': '原生板'}
_MAX_ISSUES = 160


def _safe(text):
    return re.sub(r'[\x00-\x1f\x7f\ud800-\udfff]', '?', str(text)[:320])


class _Audit:
    def __init__(self):
        self.files = []
        self.sources = {}
        self.tables = {}
        self.layers = {}
        self.flashes = {}
        self.holes = []
        self.drills = []
        self.probe = {}
        self.probe_input = None
        self.purchases = []
        self.unknown_layers = False
        self.anchors = []
        self.checks = {}
        self.issues = []
        self.count = 0
        self.failed = False
        self.remaining = MAX_TOTAL
        self.expanded = MAX_TOTAL
        self.points = 0

    def problem(self, message, *files, unknown=False):
        self.count += 1
        self.failed |= not unknown
        origin = '、'.join(dict.fromkeys(f['name'] for f in files if f))
        detail = ('待核实 ' if unknown else '') + (origin + ' ' if origin else '') + _safe(message)
        if len(self.issues) < _MAX_ISSUES:
            self.issues.append(detail)
        for file in files:
            if file:
                if len(file['issues']) < 32:
                    file['issues'].append(detail)
                if not unknown or file['status'] != 'fail':
                    file['status'] = 'unverified' if unknown else 'fail'

    def require_unique(self, kind, file):
        if kind in self.sources:
            self.problem(f'{kind} 来源不唯一，禁止跨版本拼接', self.sources[kind], file)
            raise ValueError(f'{kind} 重复')
        self.sources[kind] = file

    def cam(self, name, raw, file):
        path = PurePosixPath(name)
        if path.name.casefold() in ('flyingprobetesting.json', 'probe.json', 'flyingprobe.json'):
            self.require_unique('probe', file)
            # 路径和归档成员顺序任意。待取得全部板上位号后再隔离测试焊盘。
            self.probe_input = (name, raw)
            return True
        kind = fab_cam.layer_name(name, raw)
        if kind in _REQUIRED:
            self.require_unique(kind, file)
            stats, points = fab_cam.gerber(raw, kind)
            self.layers[kind] = dict(stats, file=name)
            if kind != 'outline':
                self.flashes[kind] = points
        elif kind == 'drill':
            self.sources.setdefault('drill', file)
            stats, points = fab_cam.drill(raw)
            self.drills.append(dict(stats, file=name, via='via' in name.casefold()))
            self.holes.extend(points)
        elif kind == 'other':
            self.unknown_layers = True
            raise fab_cam.Unsupported('Gerber 无法确认所属层')
        else:
            return False
        self.points += len(points)
        if self.points > 200000:
            raise ValueError('制造坐标总数超限')
        return True

    def read(self, path, expected=None):
        file = dict(name=_safe(path.name) if isinstance(path, Path) else '无效路径',
                    kind=expected or 'unknown', status='pass', issues=[], bytes=None, sha256=None)
        self.files.append(file)
        try:
            raw = read_file(path, min(self.remaining, 16 * MB))
            self.remaining -= len(raw)
            file.update(bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())
            suffix = path.suffix.lower()
            if suffix in _TABLES:
                if expected == 'gerber':
                    raise ValueError('预期 Gerber 制造文件')
                result = table(raw, xlsx=suffix == '.xlsx', expected=expected)
                kind = result['kind']
                self.require_unique(kind, file)
                self.tables[kind] = {row['ref']: row for row in result.pop('items')}
                if kind == 'bom':
                    self.purchases = result.pop('purchases')
                file.update(result)
                return
            if expected in ('bom', 'pnp'):
                raise ValueError('BOM 和贴片表只支持 CSV、TSV、XLSX')
            file['kind'] = 'gerber'
            if suffix == '.zip':
                self.require_unique('archive', file)
                recognized = 0
                for name, data in archive(raw, min(self.expanded, 32 * MB)):
                    self.expanded -= len(data)
                    try:
                        recognized += self.cam(name, data, file)
                    except fab_cam.Unsupported as exc:
                        recognized += 1
                        self.problem(f'{name} {exc}', file, unknown=True)
                    except ValueError as exc:
                        self.problem(f'{name} {exc}', file)
                    if self.points > 200000:
                        break
                if not recognized:
                    raise ValueError('归档中没有可核验的制造数据')
            elif not self.cam(path.name, raw, file):
                raise ValueError('未识别的制造文件或 Gerber 层')
        except fab_cam.Unsupported as exc:
            self.problem(str(exc), file, unknown=True)
        except (OSError, OverflowError, RecursionError) as exc:
            self.problem(f'制造文件不可读或超限 ({type(exc).__name__})', file, unknown=True)
        except ValueError as exc:
            self.problem(str(exc), file)

    def required(self):
        gerber = self.sources.get('archive') or next((f for f in self.files if f['kind'] == 'gerber'), None)
        for kind, label in _REQUIRED.items():
            if kind not in self.sources:
                if self.unknown_layers:
                    self.problem(f'Gerber 尚无法确认{label}', gerber, unknown=True)
                else:
                    self.problem(f'Gerber 缺少有效{label}', gerber, unknown=not gerber)
        if 'drill' not in self.sources:
            self.problem('缺少有效钻孔 DRL', gerber, unknown=not gerber)
        for kind in ('bom', 'pnp', 'probe'):
            if kind not in self.tables:
                self.problem(f'缺少有效{_NAMES[kind]}', self.sources.get(kind) or
                             (gerber if kind == 'probe' else None), unknown=True)

    def compare(self, left, right):
        if left not in self.tables or right not in self.tables:
            return
        a, b = self.tables[left], self.tables[right]
        files = (self.sources.get(left), self.sources.get(right))
        common = a.keys() & b.keys()
        for ref in sorted(a.keys() ^ b.keys()):
            self.problem(f'{ref} 仅见于{_NAMES[left if ref in a else right]}，'
                         f'{_NAMES[right if ref in a else left]}缺位号', *files)
        matched = 0
        for ref in sorted(common):
            p, q = a[ref], b[ref]
            where = f'{ref} {_NAMES[left]}第{p["line"]}行/{_NAMES[right]}第{q["line"]}行'
            before = self.count
            for key in ('footprint', 'mpn', 'value', 'supplier_part', 'layer'):
                if p.get(key) and q.get(key) and p[key] != q[key]:
                    self.problem(f'{where} {key} 不一致', *files)
            if 'x' in p and 'x' in q:
                for key in ('x', 'y'):
                    delta = p[key] - q[key]
                    if abs(delta) > fab_probe.PLACEMENT_EPS:
                        self.problem(f'{where} Ref {key.upper()} 坐标差 {delta:.6g} mm', *files)
            if 'rotation' in p and 'rotation' in q:
                if abs(math.remainder(p['rotation'] - q['rotation'], 360)) > .001:
                    self.problem(f'{where} Rotation 角度不一致', *files)
            matched += before == self.count
        self.checks[left + '_' + right] = dict(common=len(common), consistent=matched)

    def cross(self, parts, pins, legacy, *, intent=None):
        if not legacy:
            try:
                self.tables['native'] = {p['ref']: p for p in fab_probe.native(parts)}
                if not self.tables['native']:
                    self.tables.pop('native')
                    self.problem('缺少原生器件，无法独立核对', unknown=True)
            except ValueError as exc:
                self.problem(f'原生器件 {exc}')
        if self.probe_input:
            name, raw = self.probe_input
            refs = {ref for data in self.tables.values() for ref in data}
            try:
                comps, self.anchors, stats = fab_probe.parse_probe(raw, refs)
                self.tables['probe'] = comps
                self.probe = dict(stats, file=name)
            except ValueError as exc:
                self.problem(f'{name} {exc}', self.sources['probe'])
        self.required()
        for kind in ('bom', 'pnp'):
            for item in self.tables.get(kind, {}).values():
                if not item['footprint']:
                    self.problem(f'{item["ref"]} 第{item["line"]}行缺 Footprint 封装',
                                 self.sources[kind], unknown=True)
                if kind == 'bom' and not (item['value'] or item['mpn'] or item['supplier_part']):
                    self.problem(f'{item["ref"]} BOM 无值或料号，不能用备注确认物料',
                                 self.sources[kind], unknown=True)
        self.compare('bom', 'pnp')
        self.compare('pnp', 'probe')
        self.compare('bom', 'probe')
        for other in ('bom', 'pnp', 'probe'):
            self.compare(other, 'native')
        for p in self.tables.get('native', {}).values():
            if not p['footprint'] or not {'x', 'y', 'layer', 'rotation'} <= p.keys():
                self.problem(f'原生 {p["ref"]} 缺封装、坐标、面别或角度，未完整核实', unknown=True)
        if not self.anchors:
            return
        file = self.sources['probe']

        def problem(text, unknown=False):
            self.problem(text, file, unknown=unknown)

        for ref in sorted(self.tables['probe'].keys() - {r['ref'] for r in self.anchors}):
            problem(f'飞针 {ref} 没有引脚记录', unknown=True)
        if any(not row['net'] for row in self.anchors):
            problem('部分飞针记录缺网络名，无法确认连接', unknown=True)
        try:
            self.checks['cam'] = fab_probe.compare_cam(self.anchors, self.flashes, self.holes, problem)
        except ValueError as exc:
            problem(str(exc), unknown=True)
        if not legacy:
            try:
                native_pins = fab_probe.native(pins, pins=True)
                if not native_pins:
                    problem('缺少原生引脚，无法核对飞针网络', unknown=True)
                else:
                    self.checks['pins'] = fab_probe.compare_pins(native_pins, self.anchors, problem, intent=intent)
            except ValueError as exc:
                problem(str(exc))

    def report(self):
        if self.count > len(self.issues):
            self.issues.append(f'另有 {self.count - len(self.issues)} 条问题，已限制输出')
        status = 'fail' if self.failed else 'unverified' if self.count else 'pass'
        for row in self.files:
            row['ok'] = row['status'] == 'pass'
        return dict(status=status, issues=self.issues, files=self.files, unit='mm',
                    parts=list(self.tables.get('bom', {}).values()), purchases=self.purchases,
                    placements=list(self.tables.get('pnp', {}).values()), layers=self.layers,
                    drills=self.drills, probe=self.probe, checks=self.checks)


def audit(paths: list[Path], parts: list[dict], pins: list[dict], *, intent=None) -> dict:
    """只读分析同一版本的文件列表，不搜索目录，不解压到磁盘。缺资料仍返回可提取的 BOM。"""
    check = _Audit()
    if not isinstance(paths, list) or not 1 <= len(paths) <= 32:
        check.problem('需要 1–32 个制造文件', unknown=True)
    else:
        for path in paths:
            check.read(path)
        check.cross(parts, pins, legacy=False, intent=intent)
    return check.report()


def package_details(files, *, board=None, intent=None):
    """旧三文件入口只查资料内部。显式送检原生板时另核对位姿、引脚和接线意图。"""
    check = _Audit()
    for kind, path in files.items():
        check.read(path, kind)
    if board is None:
        check.cross([], [], legacy=True)
    else:
        check.cross(board['parts'], board['pins'], legacy=False, intent=intent)
    result = check.report()
    for item in result['files']:
        if item['kind'] == 'gerber':
            item.update(layers=result['layers'], drills=result['drills'], probe=result['probe'])
    if board is not None:
        result['files'].append(dict(kind='native', status=result['status'], ok=result['status']=='pass',
                                    issues=result['issues'], checks=result['checks']))
    return result['files']
