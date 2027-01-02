"""Bounded numeric expressions shared by drafts and skill resources."""
import ast
from dataclasses import dataclass
from functools import cached_property
import keyword
import math
import operator


OPS = {ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,ast.Div:operator.truediv,
       ast.Pow:math.pow,ast.Mod:operator.mod}
FUNCS = {k:getattr(math,k) for k in ('sqrt','sin','cos','log','log10','exp','hypot')}
FUNCS.update(abs=abs,min=min,max=max)


class CalculationError(ValueError):
    """Local numeric failures, distinguished without parsing the error text."""
    def __init__(self,message,code='calc_shape'):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Formula:
    """Parse once per sweep. Neither bindings nor results are retained between cases."""
    text: str

    @cached_property
    def parsed(self):
        tree = ast.parse(self.text)
        return tree.body, sum(1 for _ in ast.walk(tree))


def calculate(code, *, variables=None):
    """Interpret numeric AST nodes only. Never compile or eval project code."""
    env = dict(pi=math.pi,e=math.e)

    def number(node):
        if isinstance(node,ast.Constant) and type(node.value) in (int,float):
            value = float(node.value)
        elif isinstance(node,ast.Name) and node.id in env:
            value = env[node.id]
        elif isinstance(node,ast.BinOp) and type(node.op) in OPS:
            value = OPS[type(node.op)](number(node.left),number(node.right))
        elif isinstance(node,ast.UnaryOp) and isinstance(node.op,(ast.UAdd,ast.USub)):
            value = number(node.operand)*(-1 if isinstance(node.op,ast.USub) else 1)
        elif (isinstance(node,ast.Call) and isinstance(node.func,ast.Name)
              and node.func.id in FUNCS and not node.keywords):
            value = FUNCS[node.func.id](*(number(arg) for arg in node.args))
        else:
            raise CalculationError('仅支持数值运算')
        if not math.isfinite(value):
            raise CalculationError('数值溢出','calc_limit')
        return value

    try:
        program = code if isinstance(code, Formula) else Formula(code)
        size, assignments = len(program.text), 0
        for key, value in (variables or {}).items():
            if not isinstance(key, str) or not key.isascii() or not key.isidentifier() or keyword.iskeyword(key):
                raise CalculationError('无效的数值表达式')
            if type(value) is not float or not math.isfinite(value):
                raise CalculationError('仅支持数值运算')
            # Count the same "name=value\n" prefix as a literal assignment.
            # A signed float also consumes UnaryOp and USub, including -0.0.
            literal = repr(value)
            size += len(key) + len(literal) + 2
            assignments += 6 if literal.startswith('-') else 4
            env[key] = value
        if size>2048:
            raise CalculationError('计算式过长','calc_limit')
        body, nodes = program.parsed
        if nodes+assignments>256:
            raise CalculationError('最多 256 个语法节点','calc_limit')
        if not body or not isinstance(body[-1],ast.Expr):
            raise CalculationError('需要以数值表达式结束')
        for line in body[:-1]:
            if not isinstance(line,ast.Assign) or len(line.targets)!=1 or not isinstance(line.targets[0],ast.Name):
                raise CalculationError('仅支持变量赋值')
            env[line.targets[0].id] = number(line.value)
        return dict(value=number(body[-1].value))
    except CalculationError:
        raise
    except (OverflowError,RecursionError) as exc:
        raise CalculationError('数值或嵌套层级超限','calc_limit') from exc
    except (ArithmeticError,ValueError) as exc:
        raise CalculationError('数值不在运算定义域内','calc_domain') from exc
    except (SyntaxError,TypeError) as exc:
        raise CalculationError('无效的数值表达式') from exc
