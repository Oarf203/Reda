"""Closed interval diagnostics for explicit conditional models, independent of coverage.

A claim may provide boundary={"inputs": {"vin": [4.8, 5.2], "drop": [0, 0.3]},
"expr": ["-", "vin", "drop"], "allowed": [4.75, null]}. Input units must
already be consistent. A direct interval can instead be supplied as "interval".
An interval marked kind="enclosure" only bounds the output. Its endpoints
are not observed operating conditions.
"""
import ast
from fractions import Fraction
from itertools import product
from math import inf, isfinite, nextafter


def _number(value):
    if type(value) not in (int, float) or not isfinite(value):
        raise ValueError('区间端点需要有限数值')
    # Use the decimal number as transmitted in JSON. Round only at the output.
    return Fraction(str(value))


def _pair(values, *, limits=False):
    if not isinstance(values, list) or len(values) != 2:
        raise ValueError('需要闭区间 [下界, 上界]')
    lo, hi = [None if limits and x is None else _number(x) for x in values]
    if (lo is None and hi is None) or (lo is not None and hi is not None and lo > hi):
        raise ValueError('区间上下界无效')
    return lo, hi


def _bounds(expr, inputs, depth=0):
    # At most 64 leaves per expression, evaluated at at most 64 corners.
    if depth > 6:
        raise ValueError('区间表达式过深')
    if isinstance(expr, str):
        return inputs[expr]
    if not isinstance(expr, list):
        value = _number(expr)
        return value, value
    if len(expr) != 3 or expr[0] not in ('+', '-', '*', '/'):
        raise ValueError('仅支持二元区间四则运算')
    op, left, right = expr
    a, b = _bounds(left, inputs, depth + 1)
    c, d = _bounds(right, inputs, depth + 1)
    if op == '+':
        return a + c, b + d
    if op == '-':
        return a - d, b - c
    if op == '/':
        if c <= 0 <= d:
            raise ZeroDivisionError
        c, d = 1 / d, 1 / c
    endpoints = (a*c, a*d, b*c, b*d)
    return min(endpoints), max(endpoints)


def _outward(value, direction):
    result = float(value)
    if (result > value and direction < 0) or (result < value and direction > 0):
        result = nextafter(result, direction)
    if not isfinite(result):
        raise OverflowError
    return result


def _side(value, lower, upper):
    if lower is not None and value < lower:
        return 'below'
    if upper is not None and value > upper:
        return 'above'
    return None


def propagate(spec):
    """Enclose the expression, then seek a concrete violating input at a corner.

    A loose enclosure (e.g. x - x) alone never supplies a witness. Corner
    search is bounded and incomplete, including for non-monotone expressions.
    """
    lower, upper = _pair(spec['allowed'], limits=True)
    kind = spec.get('kind')
    if kind not in (None, 'enclosure', 'operating_range'):
        raise ValueError('请选择保守包络或工作范围')
    if 'interval' in spec:
        if 'expr' in spec or 'inputs' in spec:
            raise ValueError('直接区间和表达式不能混用')
        raw, expr = {'x': spec['interval']}, 'x'
    else:
        raw, expr = spec['inputs'], spec['expr']
    if not isinstance(raw, dict) or len(raw) > 6:
        raise ValueError('最多 6 个区间变量')
    inputs = {key: _pair(raw[key]) for key in sorted(raw)}
    try:
        lo, hi = _bounds(expr, inputs)
        low, high = _side(lo, lower, upper), _side(hi, lower, upper)
        status = 'inside' if not low and not high else 'outside' if low == high else 'overlap'
        result = dict(status=status, interval=[_outward(lo, -inf), _outward(hi, inf)],
                      allowed=spec['allowed'], counterexample=None)
        # A bare overlapping output interval has no input binding. Keep the
        # legacy disjoint-range diagnostic, and explicit range obligations.
        enclosure = kind == 'enclosure' or (
            'interval' in spec and kind is None and status == 'overlap')
        if status != 'inside' and not enclosure:
            for corners in product((0, 1), repeat=len(inputs)):
                indices = dict(zip(inputs, corners))
                point = {k: inputs[k][i] for k, i in indices.items()}
                value, _ = _bounds(expr, {k: (v, v) for k, v in point.items()})
                side = _side(value, lower, upper)
                if side:
                    result['counterexample'] = dict(point={k: raw[k][i] for k, i in indices.items()},
                                                    value=float(value), side=side)
                    break
        result['verdict'] = ('conditional' if status == 'inside' else
                             'refuted' if result['counterexample'] else 'unknown')
        return result
    except ZeroDivisionError:
        return dict(status='unknown', verdict='unknown', reason='division_by_zero_interval', counterexample=None)
    except OverflowError:
        return dict(status='unknown', verdict='unknown', reason='numeric_overflow', counterexample=None)


def screen_grid(xs, ys, formula, limit):
    """Cheap decimal enclosure for ordering diagnostics only, never grid coverage."""
    operations = {ast.Add: '+', ast.Sub: '-', ast.Mult: '*', ast.Div: '/'}

    def convert(node, depth=0):
        if depth > 6:
            raise ValueError
        if isinstance(node, ast.Name) and node.id in ('x', 'y'):
            return node.id
        if isinstance(node, ast.Constant) and type(node.value) in (float, int):
            return node.value
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            return ['-' if isinstance(node.op, ast.USub) else '+', 0, convert(node.operand, depth+1)]
        if isinstance(node, ast.BinOp) and type(node.op) in operations:
            return [operations[type(node.op)], convert(node.left, depth+1), convert(node.right, depth+1)]
        raise ValueError

    try:
        expr = convert(ast.parse(formula, mode='eval').body)
        inputs = dict(x=[min(xs), max(xs)], y=[min(ys), max(ys)])
        return propagate(dict(inputs=inputs, expr=expr, allowed=[None, limit], kind='enclosure'))
    except (ValueError, SyntaxError, ArithmeticError, RecursionError):
        return dict(status='unknown', verdict='unknown', reason='unsupported_interval', counterexample=None)


def analyze(cards):
    """Malformed optional diagnostics cannot change the decision or stop planning."""
    reports = {}
    for key, card in cards.items():
        claim = card['claim']
        if 'boundary' not in claim:
            continue
        try:
            report = propagate(claim['boundary'])
        except (ValueError, KeyError, TypeError, ArithmeticError):
            report = dict(status='unknown', verdict='unknown', reason='invalid_boundary', counterexample=None)
        reports[key] = dict(report, scope='conditional_model', unit=claim.get('unit'))
    return reports
