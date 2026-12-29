"""PCB planning tools. Keep optional geometry dependencies off the normal dashboard path."""


def run(action,project,**kwargs):
    try:
        from . import service
        from shapely.errors import GEOSException
    except ImportError as exc:
        raise ValueError('PCB 分析需要 Shapely 2，请安装 requirements-pcb.txt') from exc
    try:
        return service.run(action,project,**kwargs)
    except ImportError as exc:
        raise ValueError('四层自动布局布线需要 NumPy 与 Shapely 2，请安装 requirements-pcb.txt') from exc
    except (GEOSException,TypeError,AttributeError,IndexError,KeyError,OverflowError) as exc:
        raise ValueError(f'PCB 参数或几何记录无效 · {exc}') from exc
