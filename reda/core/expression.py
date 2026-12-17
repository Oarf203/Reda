"""Bounded numeric expressions shared by drafts and skill resources."""
import ast
import math
import operator


OPS = {ast.Add:operator.add,ast.Sub:operator.sub,ast.Mult:operator.mul,ast.Div:operator.truediv,
       ast.Pow:math.pow,ast.Mod:operator.mod}
FUNCS = {k:getattr(math,k) for k in ('sqrt','sin','cos','log','log10','exp','hypot')}
FUNCS.update(abs=abs,min=min,max=max)


def calculate(code):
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
            raise ValueError('仅支持数值运算')
        if not math.isfinite(value):
            raise ValueError('数值溢出')
        return value

    try:
        if len(code)>2048:
            raise ValueError('计算式过长')
        tree = ast.parse(code)
        if not tree.body or sum(1 for _ in ast.walk(tree))>256 or not isinstance(tree.body[-1],ast.Expr):
            raise ValueError('需要以数值表达式结束，最多 256 个语法节点')
        for line in tree.body[:-1]:
            if not isinstance(line,ast.Assign) or len(line.targets)!=1 or not isinstance(line.targets[0],ast.Name):
                raise ValueError('仅支持变量赋值')
            env[line.targets[0].id] = number(line.value)
        return dict(value=number(tree.body[-1].value))
    except (SyntaxError,ArithmeticError,TypeError,RecursionError) as exc:
        raise ValueError('无效的数值表达式') from exc
