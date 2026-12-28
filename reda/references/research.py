"""Public keyword search only. Never follow links or execute search results."""
from http.client import HTTPException
import json
import os
import re
import time
from urllib.parse import urlencode,urlsplit
from urllib.request import Request,build_opener

from reda.core import security
from reda.core.digest import sha
from . import network


def brave_ready():
    key = os.environ.get('REDA_BRAVE_API_KEY','')
    return bool(key and key.isascii() and key.isprintable() and not any(c.isspace() for c in key))


def _prepare(query,source):
    if not re.fullmatch(r'[\w .()+%-]{1,120}',query) or re.search(
            r'(?i)secret|password|token|api.key|sk-|[a-z0-9_-]{32,}',query):
        raise ValueError('仅允许公开检索词，禁止路径、凭据和工程内容')
    headers = {'Accept':'application/json','User-Agent':'RedaResearch/1'}
    if source=='crossref':
        url = 'https://api.crossref.org/works?'+urlencode(dict(query=query,rows=5,select='title,DOI,URL'))
    elif source=='brave':
        if not brave_ready():
            raise network.SearchFailure('missing_key','未配置有效的 REDA_BRAVE_API_KEY，未发送请求。可改用自动检索')
        headers['X-Subscription-Token'] = os.environ['REDA_BRAVE_API_KEY']
        url = 'https://api.search.brave.com/res/v1/web/search?'+urlencode(dict(q=query,count=5,text_decorations='false'))
    else:
        raise ValueError('只支持 crossref 或 brave')
    return Request(url,headers=headers)


def search(project,actor,query,source='crossref'):
    request = _prepare(query,source)
    with security.guard(project,actor,'cloud',f'research {source} · {query}',[source,query]):
        return _fetch(request,query,source)


def _fetch(request,query,source):
    """Run inside the caller's exact single-source or multi-source grant."""
    security.checkpoint()
    try:
        with build_opener(*network.handlers()).open(request,timeout=8) as response:
            raw = response.read(1024**2+1)
        if len(raw)>1024**2:
            raise network.SearchFailure('too_large','检索响应超过 1 MiB，请缩小检索范围')
        data = json.loads(raw)
        rows = data['message']['items'] if source=='crossref' else data['web']['results']
        if not isinstance(rows,list):
            raise network.SearchFailure('invalid_response','检索结果格式无效')
        results = []
        for row in rows[:5]:
            if not isinstance(row,dict):
                continue
            link = row.get('URL') if source=='crossref' else row.get('url')
            title = row.get('title')
            if isinstance(title,list):
                title = title[0] if title else ''
            if not isinstance(link,str) or len(link)>600 or not isinstance(title,str):
                continue
            parts = urlsplit(link)
            if parts.scheme!='https' or not parts.hostname or parts.username or parts.password:
                continue
            excerpt = str(row.get('description',''))[:350]
            results.append(dict(title=title[:180],url=link,doi=str(row.get('DOI',''))[:150],excerpt=excerpt))
    except network.SearchFailure:
        raise
    except (HTTPException,OSError,KeyError,TypeError,RecursionError,ValueError) as exc:
        raise network.failure(exc) from None
    security.checkpoint()
    return dict(source=source,query=query,at=int(time.time()),sha256=sha(raw),untrusted=True,
                scope='仅检索线索，未核验许可与适用性',results=results)
