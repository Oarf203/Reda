"""F-02–F-04. Public Git trees, curated TI literature and bounded evidence retrieval."""
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import PurePosixPath
import re
from urllib.error import HTTPError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from reda.core import security
from .catalog import Candidate, LIMIT, MIB, kind, local_bytes, sha

API = 'https://api.github.com'
TI = 'https://www.ti.com'
GIT_ID = r'[0-9a-f]{40}'
REPO = r'[a-zA-Z0-9][-a-zA-Z0-9]{0,38}/[\w.-]{1,100}'
TI_PATH = r'/lit/(?:ds/symlink/[a-zA-Z0-9-]+|(?:ug|df|an)/([a-zA-Z0-9]+?)/\1)\.pdf'
CATALOG = (
    ('TIDA-01234', 'LM3481-Q1 boost LED automotive driver 升压 车灯 驱动', '/lit/ug/tiduc83a/tiduc83a.pdf'),
    ('TIDA-050047', 'USB-C PD BQ25798 TPS25750 battery charger 充电 电池', '/lit/ug/tiduey1c/tiduey1c.pdf'),
    ('TIDA-00818', 'USB-C BQ25890 charger schematic 充电 原理图', '/lit/df/tidrml9/tidrml9.pdf'),
    ('TLC555', '555 timer astable 定时器 振荡 呼吸灯', '/lit/ds/symlink/tlc555.pdf'),
    ('TLV9002', 'dual op amp 双运放 缓冲器', '/lit/ds/symlink/tlv9002.pdf'),
)


def ti(link=''):
    docs = list(CATALOG)
    if link:
        if not link.startswith(TI) or not re.fullmatch(TI_PATH, link[len(TI):]):
            raise ValueError('只接受 TI 官方 /lit/ PDF 直链')
        path = link[len(TI):]
        docs = [row for row in docs if row[2]==path] or [(PurePosixPath(path).stem.upper(),'',path)]
    for title, tags, path in docs:
        design = title.startswith('TIDA-')
        origin = TI+'/tool/'+title if design else TI+path
        file = dict(path=path.split('/')[-1], url=TI+path, kind='guide' if design else 'manual')
        yield Candidate(title,'ti',origin,'pin-on-fetch',[file],'TI terms',tags).record()


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def request(url, raw=False):
    security.checkpoint()
    headers = {'User-Agent':'Reda-reference/1'}
    if url.startswith(API+'/'):
        headers['Accept'] = 'application/vnd.github.raw+json' if raw else 'application/vnd.github+json'
        token = os.environ.get('REDA_GITHUB_TOKEN')
        if token:
            headers['Authorization'] = 'Bearer '+token
    elif not url.startswith(TI) or not re.fullmatch(TI_PATH, url[len(TI):]):
        raise ValueError('不允许的参考来源')
    try:
        with build_opener(NoRedirect()).open(Request(url, headers=headers), timeout=8) as response:
            if int(response.headers.get('Content-Length',0)) > LIMIT:
                raise ValueError('资料超过 16 MiB')
            data = response.read(LIMIT+1)
            if len(data)>LIMIT:
                raise ValueError('资料超过 16 MiB')
            return data
    except HTTPError as exc:
        exc.close()
        hint = {401:'认证失败',403:'受限或配额不足',429:'请求限流'}.get(exc.code,'请求失败或重定向')
        raise ValueError(f'HTTP {exc.code} {hint}') from exc
    except (OSError,HTTPException) as exc:
        raise ValueError(f'网络不可用或超时 · {type(exc).__name__}') from exc


def github(query, errors):
    params = urlencode(dict(q=query+' is:public',per_page=6))
    result = json.loads(request(API+'/search/repositories?'+params))
    if result.get('incomplete_results'):
        errors.append('GitHub 检索未完成，返回部分结果')
    for item in result['items'][:6]:
        try:
            name = item['full_name']
            if item.get('private') or not re.fullmatch(REPO,name,re.ASCII) or name.split('/')[1] in ('.','..'):
                continue
            branch = quote(item['default_branch'],safe='')
            tree = json.loads(request(f'{API}/repos/{name}/git/trees/{branch}?recursive=1'))
            if not re.fullmatch(GIT_ID,tree['sha']):
                raise ValueError('无效 Git 树摘要')
            files = []
            warnings = ['目录截断'] if tree.get('truncated') else []
            for obj in tree['tree']:
                path = obj['path']
                category = kind(path)
                if (not category or category in ('metadata','profile') or obj.get('type')!='blob'
                        or obj.get('mode')!='100644' or not re.fullmatch(GIT_ID,obj['sha'])
                        or not 0 < obj.get('size',0) <= LIMIT or len(path)>240
                        or any(not p or p.startswith('.') for p in path.split('/'))
                        or re.search(r'[\\:\x00-\x1f]',path)):
                    continue
                files.append(dict(path=path,kind=category,blob=obj['sha'],size=obj['size']))
            if not any(f['kind'] in ('project','pcb','schematic','netlist') for f in files):
                continue
            files.sort(key=lambda f: (f['kind']!='license',not f['path'].lower().endswith(
                ('.epcb2','.enet.json')), f['kind']=='manual', f['path']))
            if len(files)>12:
                warnings.append('仅纳入前 12 个硬件文件')
            license_id = (item.get('license') or {}).get('spdx_id') or 'unknown'
            yield Candidate(name,'github','https://github.com/'+name,tree['sha'],files[:12],
                            license_id, ' '.join(item.get('topics',[]))[:300],warnings).record()
        except (security.AccessDenied,security.ApprovalRequired):
            raise
        except (OSError,ValueError,TypeError,AttributeError,KeyError,RecursionError) as exc:
            errors.append(f'GitHub 目录 · {exc}')
            if str(exc).startswith(('HTTP 403','HTTP 429')):
                break


def download(candidate, file):
    if candidate['source']=='github':
        repo = candidate['title']
        oid = file['blob']
        if not re.fullmatch(REPO,repo,re.ASCII) or not re.fullmatch(GIT_ID,oid):
            raise ValueError('无效 Git 对象')
        data = request(f'{API}/repos/{repo}/git/blobs/{oid}',raw=True)
        if len(data)!=file['size'] or hashlib.sha1(f'blob {len(data)}\0'.encode()+data).hexdigest()!=oid:
            raise ValueError('Git 文件与固定版本不符')
    else:
        data = request(file['url'],raw=True)
    if file['kind'] in ('manual','guide') and not data.startswith(b'%PDF-'):
        raise ValueError('资料没有 PDF 标识')
    return data


def fetch(project, index, candidate):
    key = candidate['id']
    cached = index.get('files',key,[])
    if cached:
        for file in cached:
            index.read(file['sha256'])
        return cached
    if sum(f.get('size',0) for f in candidate['files']) > 64*MIB:
        raise ValueError('工程超过 64 MiB')
    files = []
    for file in candidate['files']:
        security.checkpoint()
        if file.get('bundled'):
            data = index.read(file['sha256'])
        elif candidate['source']=='local':
            data = local_bytes(project,candidate['origin'],file['path'])
            if sha(data)!=file['sha256']:
                raise ValueError('本地工程已变化，请重新检索')
        else:
            data = download(candidate,file)
        files.append(dict(file,sha256=index.put(data),size=len(data)))
    index.save('files',key,files)
    return files
