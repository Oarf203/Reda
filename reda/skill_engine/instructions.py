"""User instructions and pinned, data-only extensions."""
from reda.core.config import settings_path
from reda.core.jsonio import load_json


BUILTIN = {
    'spec': ('需求澄清','先列出已知条件与未知项，逐项追问可测量的验收标准。'),
    'review': ('证据复核','区分检查结果、推断和待验证项；给出证据来源和复现步骤。'),
    'handoff': ('改版交接','按改动原因、影响工序、待复核证据、下一步整理回复。')}


def skills(*, local=None):
    path = settings_path().with_name('skills.json')
    return {**BUILTIN, **(load_json(path) if path.exists() else {}), **(extensions() if local is None else local)}


def extension_files():
    """Read only local manifests. Reuse the same checks before removing a selected extension."""
    from reda.core.paths import linked
    from reda.core.digest import fingerprint
    root = settings_path().parent/'skills'
    if not root.is_dir() or linked(root):
        return
    for path in sorted(root.glob('*.json'))[:64]:
        try:
            if linked(path) or not path.is_file() or path.stat().st_size>8192:
                continue
            data = load_json(path)
            if (isinstance(data,dict) and set(data)=={'name','body'} and
                    all(isinstance(data[k],str) and 0<len(data[k].strip())<=len(data[k])<=n
                        for k,n in [('name',60),('body',1500)])):
                yield 'local-'+fingerprint(data), path, (data['name'],data['body'])
        except (ValueError,OSError,RecursionError):
            continue


def extensions():
    return {key:entry for key,_,entry in extension_files()}
