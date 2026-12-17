"""Check static module boundaries, including imports inside functions."""
import ast
from pathlib import Path
from graphlib import TopologicalSorter, CycleError

ROOT = Path(__file__).resolve().parents[1]


def graph(root=ROOT, *, eager=False):
    files = {'.'.join(f.relative_to(root).with_suffix('').parts).removesuffix('.__init__'): f
             for f in (root/'reda').rglob('*.py')}
    edges = {}
    for name, file in files.items():
        tree = ast.parse(file.read_text(encoding='utf-8-sig'), filename=str(file))
        package = file.parent.relative_to(root).parts
        targets = set()
        def imports(node):
            for child in ast.iter_child_nodes(node):
                if eager and isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
                    continue
                if isinstance(child, (ast.ImportFrom, ast.Import)):
                    yield child
                yield from imports(child)

        for node in imports(tree):
            if isinstance(node, ast.Import):
                targets.update(a.name for a in node.names)
            if isinstance(node, ast.ImportFrom):
                prefix = list(package[:len(package)+1-node.level]) if node.level else []
                base = '.'.join(prefix + ([node.module] if node.module else []))
                for item in node.names:
                    module = base+'.'+item.name
                    targets.add(module if module in files else base)
        edges[name] = (targets & files.keys()) - {name}
    return edges


def pairs(edges):
    return sorted((a, b) for a, targets in edges.items() for b in targets if a < b and a in edges[b])


def violations():
    edges = graph()
    try:
        tuple(TopologicalSorter(graph(eager=True)).static_order())
    except CycleError as error:
        yield str(error)
    for name in edges:
        if name != 'reda.core.database':
            file = ROOT.joinpath(*name.split('.'))
            path = file/'__init__.py' if file.is_dir() else file.with_suffix('.py')
            if 'sqlite3.connect(' in path.read_text(encoding='utf8'):
                yield f'{name}: use the shared SQLite connection policy'
    for a, b in pairs(edges):
        yield f'{a} <-> {b}'
    for name, targets in edges.items():
        for target in targets:
            if name.startswith(('reda.skill_engine.', 'reda.core.')) and target.startswith('reda.model.'):
                yield f'{name} -> {target}'


if __name__ == '__main__':
    edges = graph()
    print(len(edges), 'modules,', sum(map(len, edges.values())), 'edges')
    errors = list(violations())
    for error in errors:
        print(error)
    raise SystemExit(bool(errors))
