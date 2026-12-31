"""Identify read-only PCB revisions from reviewed stage attachments, never timestamps."""
from hashlib import sha256
from sqlite3 import DatabaseError

from reda.core.digest import policy_digest
from reda.core.jsonio import parse_json
from reda.core.paths import linked
from . import board_evidence, evidence

_REPORTS = {'P7':'routing.md','P8':'pcb-drc.json','P10':'fab-manifest.json'}
_ROLES = {'P4':('schematic',),'P5':('schematic',),'P6':('layout','schematic'),
          'P7':('routed','layout'),'project':('routed','layout','schematic')}


def _text(project,row,name):
    path = project/name
    if path.resolve()!=project.resolve()/name or linked(path) or path.stat().st_nlink!=1:
        raise ValueError('工序附件路径无效')
    raw = path.read_bytes()
    if sha256(raw).hexdigest()!=row['artifacts'][name]:
        raise ValueError('工序附件已变化')
    return raw.decode('utf-8-sig')


def _binding(project,row):
    key = row['id']
    proof = row.get('evidence') or {}
    artifacts = row.get('artifacts') or {}
    if key=='P4' and row.get('native_revision'):
        manifest = proof.get('manifest')
        if (proof.get('level')!='L3' or proof.get('scope')!='engineering_schematic'
                or not manifest or manifest not in artifacts
                or artifacts.get('native-schematic.json')!=row['native_revision']):
            raise ValueError('原生记录不完整')
        marker = parse_json(_text(project,row,'native-schematic.json'))
        prefix = 'engineering/'+marker['name']+'/'
        if manifest!=prefix+marker['name']+'.eprj3':
            raise ValueError('原生工程与记录不一致')
        boards = [k for k in artifacts if k.startswith(prefix+'pcb/') and k.lower().endswith('.epcb2')]
        if len(boards)!=1:
            raise ValueError('原生记录没有唯一的同步板')
        return 'schematic',boards[0],artifacts[boards[0]]
    if key=='P6' and 'placement.json' in artifacts and proof.get('status')=='pass':
        data = board_evidence._source(_text(project,row,'placement.json'),key,False)
        # Older layouts signed the report itself, without an extra PCB attachment.
        if data:
            if 'board_file' in proof and (any(proof[k]!=data[k] for k in ('board_file','pcb_sha256'))
                    or artifacts.get(data['board_file'])!=data['pcb_sha256']):
                raise ValueError('布局与附件不一致')
            return 'layout',data['board_file'],data['pcb_sha256']
    if key in _REPORTS and ('board_file' in proof or 'pcb_sha256' in proof):
        raw = _text(project,row,_REPORTS[key])
        source = board_evidence._source(raw,key,True)
        if (not source or any(source.get(k)!=proof[k] for k in ('board_file','pcb_sha256'))
                or artifacts.get(proof['board_file'])!=proof['pcb_sha256']):
            raise ValueError('工序与板文件版本不一致')
        return 'routed',proof['board_file'],proof['pcb_sha256']


def _manifest(project,file):
    path = project/file
    if path.parent.name.casefold()!='pcb':
        return None
    entries = [p for p in path.parent.parent.iterdir()
               if p.suffix.casefold()=='.eprj3' and not linked(p) and p.is_file()]
    if len(entries)==1:
        return entries[0].relative_to(project).as_posix()


def resolve(project,files,*,states=None,stage='project'):
    """Only independent stage roles may use different boards. Never authorize an edit."""
    def blocked(status,reason):
        return dict(status=status,reason=reason,versions=[])
    try:
        if states is None:
            from .progress import reviewed_states
            states = reviewed_states(project)
        by_id = {s['id']:s for s in states}
        versions, revisions = {}, []
        for key in ('P7','P8','P10','P6','P4'):
            row = by_id.get(key)
            if not row or row['status']=='skipped':
                continue
            bound = _binding(project,row)
            if bound is None:
                continue
            role,file,digest = bound
            if (row['status']!='passed' or row['engineering']['verification']!='PASS'
                    or file not in files or not digest or evidence._digest(project,file)!=digest):
                raise ValueError('工序或板文件已变化')
            if role in versions and versions[role]['file']!=file:
                return blocked('conflict','多道工序指向不同的 PCB，请核对板文件与签认版本。')
            version = versions.setdefault(role,dict(role=role,file=file,sha256=digest,stages=[]))
            version['stages'].append(key)
            if manifest := _manifest(project,file):
                version['manifest'] = manifest
            if role=='schematic' and version.get('manifest')!=row['evidence']['manifest']:
                raise ValueError('原生工程清单不匹配')
            revisions.append([key,row['engineering']['revision'],row.get('upstream_revision')])
    except (OSError,ValueError,KeyError,TypeError,AttributeError,DatabaseError,RecursionError):
        return blocked('stale','当前板的工序记录或文件已变化，请重新核对版本。')
    # A routable board is not the synchronized schematic baseline. Downstream
    # checks must never inspect a fallback blank PCB as if it had been routed.
    def role_for(key):
        return next((role for role in _ROLES.get(key,('routed',)) if role in versions),None)
    selected = versions.get(role_for(stage))
    result = dict(versions=list(versions.values()))
    if versions and stage=='project':
        result['by_stage'] = {key:role_for(key) for key in by_id}
    if selected:
        result.update(status='verified',current=selected['file'],role=selected['role'],
                      revision=policy_digest([selected,revisions]))
    elif versions or len(files)>1:
        result.update(status='manual',reason='未找到本工序唯一的已核对版本，请选择板文件。')
    else:
        result.update(status='single' if files else 'empty')
    return result
