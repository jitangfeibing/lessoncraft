"""模型可调用的绘图和数值计算工具。"""

import ast
import math
import operator
from fractions import Fraction

from svg_rasterizer import render_svg


def render_svg_diagram(svg: str, purpose: str = "stem") -> dict:
    return {**render_svg(svg), "purpose": purpose}


FUNCTIONS = {name: getattr(math, name) for name in (
    "sqrt sin cos tan asin acos atan atan2 hypot radians degrees log log2 log10 exp "
    "floor ceil trunc gcd lcm fabs fsum dist"
).split()}
FUNCTIONS.update(Fraction=Fraction, abs=abs, round=round, sum=sum, min=min, max=max, len=len)
CONSTANTS = {"pi": math.pi, "e": math.e, "tau": math.tau}
OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
       ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv, ast.Mod: operator.mod,
       ast.Pow: operator.pow}


def _check(value, depth=0):
    if isinstance(value, list):
        if depth >= 2:
            raise ValueError("仅支持一维列表和二维矩阵")
        for item in value:
            _check(item, depth + 1)
    elif isinstance(value, (int, Fraction)):
        if max(value.numerator.bit_length(), value.denominator.bit_length()) > 4096:
            raise ValueError("数值过大")
    elif not isinstance(value, float) or not math.isfinite(value):
        raise ValueError("只支持有限实数")
    return value


def _binary(op, a, b):
    if op is ast.MatMult:
        def matrix(m):
            return isinstance(m, list) and m and all(
                isinstance(row, list) and row and len(row) == len(m[0]) for row in m)

        if not matrix(a) or not matrix(b) or len(a[0]) != len(b):
            raise ValueError("矩阵乘法维度不匹配")
        return [[sum(x*y for x, y in zip(row, col)) for col in zip(*b)] for row in a]
    if op not in OPS:
        raise ValueError("不支持该运算符")
    if isinstance(a, list) and isinstance(b, list):
        if len(a) != len(b):
            raise ValueError("向量或矩阵维度不匹配")
        return [_binary(op, x, y) for x, y in zip(a, b)]
    if isinstance(a, list):
        return [_binary(op, x, b) for x in a]
    if isinstance(b, list):
        return [_binary(op, a, y) for y in b]
    if op is ast.Pow:
        if abs(b) > 256:
            raise ValueError("指数过大")
        if isinstance(a, int) and isinstance(b, int) and b < 0:
            return Fraction(a) ** b
    if op is ast.Div and not isinstance(a, float) and not isinstance(b, float):
        return Fraction(a, b)
    return _check(OPS[op](a, b))


def _evaluate(node):
    def number(child):
        return _check(_evaluate(child))

    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return node.value
    if isinstance(node, ast.Name) and node.id in CONSTANTS:
        return CONSTANTS[node.id]
    if isinstance(node, ast.List):
        return [number(item) for item in node.elts]
    if isinstance(node, ast.Subscript):
        items, index = number(node.value), number(node.slice)
        if isinstance(items, list) and isinstance(index, int) and -len(items) <= index < len(items):
            return items[index]
        raise ValueError("列表下标无效")
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        return _binary(ast.Mult, -1 if isinstance(node.op, ast.USub) else 1, number(node.operand))
    if isinstance(node, ast.BinOp):
        return _binary(type(node.op), number(node.left), number(node.right))
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.keywords:
        name = node.func.id
        if name in FUNCTIONS:
            args = [number(arg) for arg in node.args]
            if name == "round" and len(args) == 2 and abs(args[1]) > 256:
                raise ValueError("舍入位数过大")
            if name == "sum" and len(args) > 1 and isinstance(args[1], list):
                raise ValueError("求和初值必须是数值")
            return FUNCTIONS[name](*args)
    raise ValueError("仅支持白名单数学表达式")


def _serialize(value, exact):
    if isinstance(value, list):
        return [_serialize(item, exact) for item in value]
    if exact:
        return str(value)
    if isinstance(value, Fraction):
        return value.numerator if value.denominator == 1 else float(value)
    return value


def calc_math(expression: str) -> dict:
    """只解释数字、列表、算术节点和具名函数，矩阵乘法使用 @。"""
    try:
        if len(expression) > 2048:
            raise ValueError("表达式过长")
        tree = ast.parse(expression.strip(), mode="eval")
        if sum(1 for _ in ast.walk(tree)) > 256:
            raise ValueError("表达式过于复杂")
        value = _check(_evaluate(tree.body))
        return dict(ok=True, value=_serialize(value, False), exact=_serialize(value, True))
    except (SyntaxError, TypeError, ValueError, ArithmeticError, RecursionError) as exc:
        return dict(ok=False, error=str(exc))
