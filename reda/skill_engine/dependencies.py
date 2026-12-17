"""Bounded dependency ordering for immutable skill groups."""


def chain(pool,name):
    result,visiting = [],set()
    def visit(current):
        if current in result:
            return
        if current in visiting:
            raise ValueError('技能循环依赖 '+current)
        if current not in pool or len(visiting)>=8 or len(result)+len(visiting)>=16:
            raise ValueError('依赖缺失或调用链过长 '+current)
        visiting.add(current)
        for child in pool[current].meta['deps']:
            visit(child)
        visiting.remove(current)
        result.append(current)
    visit(name)
    return result
