"""Resource limits, attachment isolation and versioned directory snapshots."""
from functools import lru_cache
import os
from pathlib import Path
import re

from reda.core.digest import fingerprint, sha
from reda.core.paths import linked
from reda.core.jsonio import parse_json
from .manifest import Pack, header


BUILTINS = Path(__file__).parent/'hardware'
SLUG = re.compile(r'[a-z0-9]+(?:-[a-z0-9]+)*')
MAX_FILE = 128*1024
TEXT_FILES = ('agents/openai.yaml','LICENSE','LICENSE.txt','checks.json','tests/cases.json')


def regular(path):
    if linked(path) or not path.is_file() or path.stat().st_nlink!=1:
        raise ValueError('技能资源不能是链接或特殊文件')
    with path.open('rb') as f:
        raw = f.read(MAX_FILE+1)
    if len(raw)>MAX_FILE:
        raise ValueError('技能文件超过 128 KiB')
    return raw


def walk(root):
    seen = 0
    for base,dirs,files in os.walk(root,onerror=lambda e: (_ for _ in ()).throw(e)):
        base = Path(base)
        seen += len(dirs)+len(files)
        if seen>4096 or len(base.relative_to(root).parts)>8:
            raise ValueError('目录过大或层级过深')
        dirs[:] = sorted(d for d in dirs if not d.startswith('.') and d not in ('node_modules','__pycache__'))
        if any(linked(base/d) for d in dirs):
            raise ValueError('目录中存在链接')
        yield base,dirs,sorted(f for f in files if not f.startswith('.'))


def load_pack(folder,root,version,license_text):
    text,blocked,hashes = {},[],{}
    total = 0
    for base,_,files in walk(folder):
        if base!=folder and 'SKILL.md' in files:
            raise ValueError('技能目录不得嵌套')
        for filename in files:
            path = base/filename
            relative = path.relative_to(folder).as_posix()
            raw = regular(path)
            total += len(raw)
            if total>512*1024 or len(hashes)>=80 or len(relative)>180:
                raise ValueError('技能资源超过限制')
            hashes[relative] = sha(raw)
            if (relative in TEXT_FILES
                    or path.suffix.lower() in ('.md','.txt','.calc') and not relative.startswith('scripts/')
                    or relative.startswith('scripts/') and path.suffix=='.calc'):
                text[relative] = raw.decode('utf-8-sig')
            else:
                blocked.append(relative)
    fields,text['SKILL.md'] = header(text['SKILL.md'])
    name = fields.get('name','')
    if len(name)>64 or not SLUG.fullmatch(name) or folder.name!=name:
        raise ValueError('技能名须为小写短横线标识，并与目录一致')
    def parts(key):
        return [s.strip() for s in fields.get(key,'').split(',') if s.strip()]
    deps = parts('depends')
    if len(deps)>8 or any(not SLUG.fullmatch(d) for d in deps) or len(set(deps))!=len(deps):
        raise ValueError('技能依赖无效')
    manual = fields.get('disable-model-invocation','false').lower()=='true'
    policy = text.get('agents/openai.yaml','')
    if 'allow_implicit_invocation' in policy:
        entries = re.findall(r'(?m)^\s*allow_implicit_invocation:\s*(true|false)\s*$',policy)
        manual |= entries!=['true']
    notice = text.get('LICENSE',text.get('LICENSE.txt',license_text))
    if notice:
        text['LICENSE'] = notice
    license_name = fields.get('license') or ('MIT' if notice.strip().startswith('MIT License') else 'unknown')
    meta = dict(name=name,title=fields.get('title',name),description=fields['description'],
                version=fields.get('version',version),license=license_name,manual=manual,
                deps=deps,tags=parts('tags'),keywords=parts('keywords'),stages=parts('stages'),
                origin=fields.get('inspired-by',''),
                source=folder.relative_to(root).as_posix(),blocked=blocked,files=hashes,
                content=fingerprint(text))
    if len(meta['stages'])>64 or any(not re.fullmatch(r'P\d{1,9}',s) for s in meta['stages']):
        raise ValueError('工序须为 P 加数字')
    if not meta['version'].isprintable() or not meta['title'].strip():
        raise ValueError('技能标题或版本无效')
    if (any(len(meta[k])>120 for k in ('title','version','license','origin'))
            or len(meta['tags'])>32 or any(len(t)>64 for t in meta['tags'])
            or len(meta['keywords'])>32 or any(len(t)>64 for t in meta['keywords'])):
        raise ValueError('技能标签或版本字段过长')
    return Pack(meta,text)


def scan_report(root):
    """Scan a library root and return valid packs plus per-pack errors."""
    root = Path(root).absolute()
    if not root.is_dir() or linked(root) or root.resolve()!=root:
        raise ValueError('需要无链接的本地目录')
    source = root/'skills' if (root/'skills').is_dir() and not (root/'SKILL.md').exists() else root
    if linked(source):
        raise ValueError('不允许技能目录链接')
    license_file = next((root/n for n in ('LICENSE','LICENSE.txt','LICENSE.md') if (root/n).is_file()),None)
    notice = regular(license_file).decode('utf-8-sig') if license_file else ''
    version = 'unversioned'
    if (root/'package.json').is_file():
        info = parse_json(regular(root/'package.json').decode('utf-8-sig'))
        if isinstance(info,dict):
            version = str(info.get('version',version))
    found, errors = {}, []
    for base,dirs,files in walk(source):
        if 'SKILL.md' not in files:
            continue
        dirs.clear()
        try:
            item = load_pack(base,root,version,notice)
        except (ValueError,OSError) as exc:
            errors.append(dict(path=base.relative_to(root).as_posix(),name=base.name,error=str(exc)))
            continue
        if base.name in found:
            errors.append(dict(path=base.relative_to(root).as_posix(),name=base.name,error='技能名称重复'))
            continue
        if len(found)>=128:
            errors.append(dict(path=base.relative_to(root).as_posix(),name=base.name,error='超过 128 个技能上限'))
            continue
        found[base.name] = item
    if not found and not errors:
        raise ValueError('目录没有 SKILL.md')
    return dict(root=str(root),items=list(found.values()),errors=errors)


def scan(root, strict=True):
    report = scan_report(root)
    if strict and report['errors']:
        first = report['errors'][0]
        raise ValueError(f"{first['name']} · {first['error']}")
    if not report['items']:
        raise ValueError('目录没有可用技能')
    return report['items']


@lru_cache(maxsize=1)
def builtin():
    return {s.meta['name']:s for s in scan(BUILTINS)} if BUILTINS.is_dir() else {}
