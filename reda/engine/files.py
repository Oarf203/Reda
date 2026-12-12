"""Project-scoped file navigation and bounded text previews."""
from pathlib import Path
from reda.pipeline.catalog import directory
from reda.core.security import safe_path


def visible(project, entry):
    try:
        safe_path(project,entry)
        return True
    except (OSError,ValueError):
        return False


def files(project, action, stage, relative):
    if action == 'stage_dir':
        if stage not in {key for key, _ in directory(project).values()}: raise ValueError('请选择工序')
        relative = 'stages/' + stage
    path = (project / relative).resolve()
    if not path.is_relative_to(project): raise ValueError('路径超出项目')
    if action == 'stage_dir': path.mkdir(parents=True, exist_ok=True)
    if any(part in ('.pipeline','.git') for part in path.relative_to(project).parts):
        raise ValueError('内部运行目录不在文件面板展示')
    if path.is_dir():
        items = sorted((p for p in path.iterdir() if visible(project,p)), key=lambda p:(not p.is_dir(), p.name.casefold()))
        return {'path':path.relative_to(project).as_posix(), 'items':[{'name':p.name,'dir':p.is_dir()} for p in items]}
    if not path.is_file(): raise ValueError('文件不存在')
    with path.open('rb') as stream: data=stream.read(32769)
    if b'\0' in data: return {'text':'二进制文件','bytes':path.stat().st_size}
    return {'text':data[:32768].decode('utf-8-sig',errors='replace'), 'truncated':len(data)>32768}
