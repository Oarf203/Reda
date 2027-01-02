"""Search only the named providers for the exact, independently supplied public words."""
from contextlib import nullcontext
import re

from reda.core import security
from . import network, research, service
from .catalog import Index
from .keywords import public_term


LABELS = {'brave':'Brave','github':'GitHub','crossref':'Crossref'}


def _repositories(project,actor,index,term,auto):
    issues = []
    candidates = (service._github_candidates(term,issues) if auto else
                  service.github_candidates(project,actor,term,issues))
    results = []
    for c in candidates:
        security.checkpoint()
        index.save('candidate',c['id'],c)
        results.append({k:c[k] for k in ('id','title','origin','revision','license','policy')})
    # Only display known, locally generated diagnostics. Never echo a response body.
    warnings = []
    for issue in issues:
        if isinstance(issue,network.SourceWarning):
            warnings.append(issue)
        else:
            code = re.search(r'\bHTTP (401|403|429)\b',str(issue))
            problem = (network.SearchFailure('http_'+code[1],'HTTP '+code[1]+' 访问受限，请勿反复查询')
                       if code else network.SearchFailure('incomplete','检索不完整，未核验缺项'))
            warnings.append(network.SourceWarning('GitHub',problem))
    return dict(source='github',query=term,results=results,untrusted=True), warnings


def _plan(term):
    sources = []
    skipped = []
    if research.brave_ready():
        sources.append('brave')
    else:
        skipped.append(dict(source='brave',code='missing_key'))
    try:
        service._github_term(term)
    except ValueError:
        skipped.append(dict(source='github',code='unsupported_term'))
    else:
        sources.append('github')
    sources.append('crossref')
    return sources,skipped


def lookup(project,actor,index,mode,term,warnings):
    """One exact cloud grant for auto. Explicit single-source calls never change source."""
    auto = mode=='auto'
    sources, skipped = _plan(term) if auto else ([mode],[])
    requests = {s:research._prepare(term,s) for s in sources if s!='github'} if auto else {}
    label = ' → '.join(LABELS[s] for s in sources)
    grant = (security.guard(project,actor,'cloud',f'自动检索 · {label} · {term}',[mode,sources,term])
             if auto else nullcontext())
    attempts = []
    remote = None
    with grant:
        for source in sources:
            security.checkpoint()
            issues = []
            try:
                if source=='github':
                    remote,issues = _repositories(project,actor,index,term,auto)
                elif auto:
                    remote = research._fetch(requests[source],term,source)
                else:
                    remote = research.search(project,actor,term,source=source)
            except (security.ApprovalRequired,security.AccessDenied):
                raise
            except (ValueError,OSError) as exc:
                issues = [network.SourceWarning(LABELS[source],network.failure(exc))]
                remote = None
            security.checkpoint()
            match = bool(remote and remote['results'])
            status = ('partial' if issues else 'hit') if match else ('unavailable' if issues else 'no_match')
            attempt = dict(source=source,status=status)
            if issues:
                attempt['code'] = issues[0].code
                warnings.extend(map(str,issues))
                if attempt['code']=='missing_key':
                    attempt['status'] = 'missing_key'
            attempts.append(attempt)
            if match:
                break
    status = attempts[-1]['status']
    if status=='no_match' and any(a['status']=='unavailable' for a in attempts):
        status = 'partial_miss'
    return dict(external=remote,external_attempted=status!='missing_key',external_status=status,
                external_source=attempts[-1]['source'],attempts=attempts,skipped=skipped)


def desktop(project,actor,params):
    """Local-first desktop lookup. Online publications are leads, never hardware candidates."""
    if set(params)-{'auto','query','voltage'} or 'query' not in params:
        raise ValueError('自动检索仅接受需求、输入电压和独立公开关键词')
    term = public_term(params['auto'])
    args = {k:v for k,v in params.items() if k!='auto'}
    result = service.run(project,actor,'reference_search',args)
    functional = any(c.get('relevance')!='weak' for c in result['candidates'])
    if functional or result['warnings']:
        status = 'not_needed' if functional else 'local_incomplete'
        return dict(result,external_attempted=False,external_status=status)
    with security.session(project,actor):
        index = Index(project)
        warnings = []
        try:
            info = lookup(project,actor,index,'auto',term,warnings)
        except security.ApprovalRequired as exc:
            if not exc.approval_id:
                raise
            # Use only this pending request. A model grant or another query cannot match.
            return dict(result,external_status='pending',external_attempted=False,
                        approval=dict(id=exc.approval_id,resource=str(exc).removeprefix('待审批：cloud · ')))
        remote = info.get('external') or {}
        if remote.get('source')=='github' and remote['results']:
            pool = [index.get('candidate',r['id']) for r in remote['results']]
            result = service._rank_pool(project,index,pool,result['query'],result['voltage'],
                                        warnings,{},'','',{c['id'] for c in pool})
        return dict(result,**info,warnings=list(dict.fromkeys(warnings)))
