"""LCEDA session ownership and version checks. Never accept code or an editor session from the UI."""
import base64
from io import BytesIO
import json
import os
from pathlib import Path
import re
import tempfile
from uuid import uuid4
from zipfile import ZipFile
import zlib

from reda.core import security
from reda.core.digest import fingerprint
from reda.core.jsonio import load_json, store
from reda.core.locks import exclusive
from reda.ops import driver, workspace


def _home(project):
    config = Path(os.environ.get('REDA_CONFIG_HOME') or Path.home()/'.reda').resolve()
    home = config/'canvas'/fingerprint(security.key(project))
    if home.resolve()!=home or home.is_relative_to(project):
        raise ValueError('画布状态目录无效')
    home.mkdir(parents=True,exist_ok=True)
    return home


def _binding(project,board_file,snapshot):
    index = workspace.EngineeringSnapshot(project)
    info,board,pages,_ = index.drawing(board_file)
    if not snapshot or info['snapshot']!=snapshot:
        raise workspace.SnapshotChanged()
    manifest = info['manifest']
    if not manifest or Path(manifest).parts[0] not in ('engineering','candidates'):
        raise ValueError('仅支持已导入工程或候选副本')
    docs = [(board.get('pcb_id'),'pcb',board['parts'])]
    docs.extend((p['page'],'sch',p['parts']) for p in pages)
    if (not all(d[0] for d in docs) or len({d[0] for d in docs})!=len(docs)
            or len(docs)>128):
        raise ValueError('画布文档标识缺失、冲突或数量超过上限')
    index.validate()
    return index,manifest,{key:dict(kind=kind,parts=parts) for key,kind,parts in docs}


def _transparent(raw):
    # Chromium's empty RGBA captures have zero scanlines, apart from filter bytes.
    if raw[24:26]!=b'\x08\x06' or raw[28:29]!=b'\0':
        return False
    width,height = (int.from_bytes(raw[i:i+4],'big') for i in (16,20))
    stride = 4*width+1
    offset = 8
    decoder = zlib.decompressobj()
    total = 0
    while offset+12<=len(raw):
        size = int.from_bytes(raw[offset:offset+4],'big')
        if raw[offset+4:offset+8]==b'IDAT':
            chunk = raw[offset+8:offset+8+size]
            while chunk:
                block = decoder.decompress(chunk,65536)
                chunk = decoder.unconsumed_tail
                check = bytearray(block)
                headers = range((-total)%stride,len(check),stride)
                check[headers.start::stride] = bytes(len(headers))
                if check.count(0)!=len(check):
                    return False
                total += len(block)
                if total>stride*height:
                    raise ValueError('无效的原生截图长度')
        offset += size+12
    return decoder.eof and total==stride*height


def _single_page(raw):
    if raw.startswith(b'\x89PNG'):
        return raw
    with ZipFile(BytesIO(raw)) as archive:
        pages = [p for p in archive.infolist() if p.filename.lower().endswith('.png')]
        if len(pages)!=1 or pages[0].file_size>9*1024**2:
            raise ValueError('原理图整页无法唯一匹配或超过大小限制')
        return archive.read(pages[0])


def _frame(record,docs,document='',primitive='',*,export_page='',preview=False):
    if document and document not in docs:
        raise ValueError('当前板没有此文档')
    if primitive and (not document or sum(p['object']==primitive for p in docs[document]['parts'])!=1):
        raise ValueError('图元未绑定到目标文档')
    data = dict(document=document,primitive=primitive,documents=[dict(id=k,kind=v['kind']) for k,v in docs.items()],
                project=record.get('editorProject',''),exportPage=export_page,preview=preview)
    security.checkpoint()
    result = driver.call('invoke','--session',record['sid'],'--code-file',Path(__file__).with_name('canvas_bridge.js'),
                         '--args',json.dumps(data,ensure_ascii=False),'--timeout','60000',timeout=68)
    if not isinstance(result,dict) or result.get('document') not in docs or (document and result['document']!=document):
        raise ValueError('立创 EDA 当前文档不属于此板')
    current = result['document']
    if not result.get('project') or record.get('editorProject',result['project'])!=result['project']:
        raise ValueError('编辑器工程已变化')
    record['editorProject'] = result['project']
    if preview:
        if result.get('preview') is not True:
            raise ValueError('立创未确认 3D 预览')
        return dict(preview=True,authorized=False)
    image = result.get('png')
    if not isinstance(image,str) or len(image)>12*1024**2:
        raise ValueError('画布图像无效或过大')
    raw = base64.b64decode(image,validate=True)
    if export_page:
        raw = _single_page(raw)
        image = base64.b64encode(raw).decode('ascii')
    if len(raw)<24 or raw[:8]!=b'\x89PNG\r\n\x1a\n' or not all(
            0<int.from_bytes(raw[i:i+4],'big')<=8192 for i in (16,20)):
        raise ValueError('未收到有效的 PNG 画布')
    selected = result.get('selected')
    if not isinstance(selected,list) or len(selected)>512 or not all(isinstance(v,str) for v in selected):
        raise ValueError('选区无效或过大')
    known = {p['object'] for p in docs[current]['parts']}
    if primitive and primitive not in selected:
        raise ValueError('立创未确认选中目标图元')
    if (not export_page and docs[current]['kind']=='sch' and
            sum(doc['kind']=='sch' for doc in docs.values())==1 and _transparent(raw)):
        frame = _frame(record,docs,export_page=current)
        if frame['document']!=current or (primitive and primitive not in frame['selected']):
            raise ValueError('读取整页期间图页或选区已变化')
        return frame
    return dict(document=current,selected=[s for s in selected if s in known],png=image,
                full_page=bool(export_page),snapshot=record['snapshot'],board_file=record['board_file'],authorized=False)


def _unchanged(record):
    path = Path(record['path'])
    for name,digest in record['files'].items():
        file = path.parent/name
        if file.resolve()!=file or not file.is_file() or driver.sha(file)!=digest:
            raise ValueError('临时画布副本已变化，请断开并重新连接')


def _release(record):
    root = Path(record['path']).parent
    scratch = root.parent
    if (not scratch.name.startswith('reda-view-') or root.resolve()!=root
            or not scratch.is_relative_to(Path(tempfile.gettempdir()).resolve())):
        return False
    try:
        _unchanged(record)
        paths = list(root.rglob('*'))
        if any(path.resolve()!=path for path in paths) or set(record['files'])!={
                p.relative_to(root).as_posix() for p in paths if p.is_file()}:
            return False
        for path in sorted(paths,key=lambda p:len(p.parts),reverse=True):
            if path.is_dir():
                path.rmdir()
            else:
                if driver.sha(path)!=record['files'][path.relative_to(root).as_posix()]:
                    return False
                path.unlink()
        root.rmdir()
        scratch.rmdir()
        return True
    except (OSError,ValueError):
        return False


def _close_view(record):
    # CLI close alone leaves visible windows running. Only use our path-verified session.
    driver.call('session','close','--session',record['sid'],'--destroy')
    return '' if _release(record) else record['path']


def _connect(project, actor, epoch, home, board_file, snapshot, document):
    index,manifest,docs = _binding(project,board_file,snapshot)
    if document not in docs:
        raise ValueError('当前板没有此文档')
    token = uuid4().hex
    scratch = Path(tempfile.mkdtemp(prefix='reda-view-')).resolve()
    folder = scratch/Path(manifest).stem
    record = dict(actor=actor,epoch=epoch,path=str(folder/Path(manifest).name),
                  files={},board_file=board_file,snapshot=snapshot,
                  owner=os.environ.get('REDA_VIEW_OWNER',''))
    try:
        path = workspace.copy_for_view(project,manifest,folder)
        record['files'] = {p.relative_to(folder).as_posix():driver.sha(p) for p in folder.rglob('*') if p.is_file()}
        for name,digest in record['files'].items():
            source = (Path(manifest).parent/name).as_posix()
            if source in index.sources and index.sources[source]!=digest:
                raise workspace.SnapshotChanged()
        index.validate()
        security.ensure(epoch)
    except Exception:
        if folder.exists():
            _release(record)
        else:
            try:
                scratch.rmdir()
            except OSError:
                pass
        raise
    try:
        result = driver.call('open','--headless','false','--path',path)
    except OSError:
        _release(record)
        raise
    except ValueError as exc:
        # A timed-out CLI may still own the copy.
        raise ValueError(f'{exc}。请核对立创窗口，已保留临时副本 {path}') from exc
    if not isinstance(result,dict) or not result.get('sessionId') or not result.get('path') or Path(result['path']).resolve()!=path:
        raise ValueError(f'编辑器未确认打开指定的临时副本，已保留 {path}')
    record['sid'] = result['sessionId']
    registration = home/(token+'.json')
    try:
        # A crash during the first render must not orphan a verified editor window.
        store(registration,record)
        frame = _frame(record,docs,document)
        _unchanged(record)
        index.validate()
        security.ensure(epoch)
        store(registration,record)
        return dict(frame,connection=token)
    except Exception:
        _close_view(record)
        registration.unlink(missing_ok=True)
        raise


def run(project, actor, epoch, action, args):
    home = _home(project)
    if action=='canvas_connect':
        if set(args)!={'board_file','snapshot','document'}:
            raise ValueError('连接参数无效')
        with exclusive(home/'sync.lock'):
            return _connect(project,actor,epoch,home,**args)
    if action=='canvas_sessions' and not args:
        sessions = []
        with exclusive(home/'sync.lock'):
            for file in home.glob('*.json'):
                if file.resolve()!=file or not re.fullmatch('[0-9a-f]{32}',file.stem):
                    continue
                record = load_json(file)
                if record.get('actor')==actor:
                    current = bool(record.get('owner')) and record['owner']==os.environ.get('REDA_VIEW_OWNER')
                    sessions.append(dict(connection=file.stem,board_file=record['board_file'],
                                         snapshot=record['snapshot'],current=current))
        return dict(sessions=sessions)
    fields = {'canvas_sync':{'connection'},'canvas_3d':{'connection'},'canvas_locate':{'connection','document','primitive'},
              'canvas_disconnect':{'connection'}}
    token = args.get('connection','')
    if fields.get(action)!=set(args) or not re.fullmatch('[0-9a-f]{32}',token):
        raise ValueError('画布操作无效')
    file = home/(token+'.json')
    with exclusive(home/'sync.lock'):
        if not file.is_file() or file.resolve()!=file:
            raise ValueError('画布连接已关闭或不属于本项目')
        record = load_json(file)
        if actor!=record['actor']:
            raise security.AccessDenied('画布连接不属于本工序')
        if action=='canvas_disconnect':
            retained = _close_view(record)
            file.unlink()
            return dict(status='disconnected',retained=retained)
        security.ensure(record['epoch'])
        index,_,docs = _binding(project,record['board_file'],record['snapshot'])
        _unchanged(record)
        if action=='canvas_3d':
            pcb = next(k for k,v in docs.items() if v['kind']=='pcb')
            frame = _frame(record,docs,pcb,preview=True)
        else:
            frame = _frame(record,docs,args.get('document',''),args.get('primitive',''))
        _unchanged(record)
        index.validate()
        security.ensure(epoch)
        return frame


def close_owned(owner):
    """Called on shell destruction. Distinct app instances never share this identifier."""
    if not re.fullmatch(r'\d+-\d+',owner):
        return
    root = Path(os.environ.get('REDA_CONFIG_HOME') or Path.home()/'.reda').resolve()/'canvas'
    for path in root.glob('*/*.json'):
        if (path.resolve()!=path or not re.fullmatch('[0-9a-f]{32}',path.stem)
                or not re.fullmatch('[0-9a-f]{64}',path.parent.name)):
            continue
        try:
            with exclusive(path.parent/'sync.lock'):
                item = load_json(path)
                if item.get('owner')!=owner:
                    continue
                _close_view(item)
                path.unlink()
        except (OSError,ValueError,RuntimeError,KeyError):
            # Leave an unresolved registration for explicit recovery next launch.
            continue


if __name__=='__main__':
    close_owned(os.environ.get('REDA_VIEW_OWNER',''))
