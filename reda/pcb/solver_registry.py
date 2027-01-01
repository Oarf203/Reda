"""Trusted, context-bound solver adapters, not a command or plugin loader.

Only a host can bind a provider. It performs no file or network I/O here.
The host must isolate/time-limit any third-party process before handing
its result to this adapter. Candidate paths never imply an approval.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from copy import deepcopy
import json
import re

from reda.core import security
from reda.core.digest import encode, fingerprint
from reda.core.arguments import require

_ACTIVE=ContextVar('solver_adapter',default=None)
BACKENDS={'astar':'grid', 'channel':'orthogonal', 'negotiated':'capacity_history'}
STATES=('OPTIMAL','FEASIBLE','INFEASIBLE','UNKNOWN','TIMEOUT','INVALID_MODEL')


@contextmanager
def bind(name, propose):
    """Scope a trusted, pure offline router to one preview/apply context."""
    require(type(name) is str and re.fullmatch('[a-z][a-z0-9_]{1,31}',name)
            and name not in BACKENDS and callable(propose),'无效的宿主求解器')
    token=_ACTIVE.set((name,propose))
    try:
        yield
    finally:
        _ACTIVE.reset(token)


def resolve(name):
    item=_ACTIVE.get()
    require(item is not None and item[0]==name,'求解器未由当前宿主绑定')
    return external


def external(board,r,variant,budget):
    from .assurance import verify, _additions
    name,propose=_ACTIVE.get()
    log=r['_aa_log']
    log.update(adapter=name,accepted=False)
    security.checkpoint()
    # Never forward original files, host handles, source paths, approvals,
    # cache state, case metadata or references to mutable Board objects.
    keys=('route','reroute','groups','pairs','signal_layers','classes','net_widths',
          'reference_nets','planes','clearance','width','via','drill','grid','fab_limits',
          'current_ma','electrical','fanout','trace_gap')
    query=dict(schema='reda.router.v1',variant=variant,budget=budget[0],unit='mil',
               layers=board.layers,rules={k:r[k] for k in keys if k in r},
               outline=board.outline.wkb_hex,keepouts=[s.wkb_hex for s in board.keepouts],
               locked_nets=sorted(n for n in board.locked_nets if n),
               copper=[dict(kind=c.kind,net=c.net,ref=c.ref,pin=c.pin,center=c.center,
                            layers=c.layers,shape=c.shape.wkb_hex) for c in board.copper])
    query['snapshot']=fingerprint(query)
    log['input_digest']=query['snapshot']
    allowance=budget[0]
    budget[0]=0
    try:
        result=propose(deepcopy(query))
        security.checkpoint()
        payload=encode(result) if type(result) is dict else None
        require(payload is not None and len(payload)<=400000,'回执无效或过大')
        result=json.loads(payload)
        require(set(result)=={'snapshot','status','spent','steps'} and
                result['snapshot']==query['snapshot'] and result['status'] in STATES
                and type(result['spent']) is int and 1<=result['spent']<=allowance,
                '求解器回执不匹配')
        log['reported_status']=result['status']
        budget[0]=allowance-result['spent']
        steps=result['steps']
        require(result['status'] in ('OPTIMAL','FEASIBLE') and type(steps) is list
                and 0<len(steps)<=64,'外部求解器没有完整候选')
        work=board.clone()
        for op in steps:
            require(type(op) is dict and op.get('op') in ('route_pcb','add_via'),
                    '布线后端不得移动器件或拆线')
            work.copper.extend(_additions(op,board,r))
        # The input to this backend is already placed and cleared for reroute.
        # Review only route additions here. The enclosing plan independently
        # replays the entire operation list from the unmodified baseline.
        rules=dict(r,mechanical=None,movable=[],reroute=[],
                   route=list(dict.fromkeys([*r['route'],*r['reroute']])) if r['route'] else [])
        check=verify(board,work,rules,steps)
        require(check['status']!='FAIL' and check['audit'] and not check['audit']['open'],
                '外部候选未通过复核')
    except (security.AccessDenied,security.ApprovalRequired):
        raise
    except TimeoutError:
        log['reported_status']='TIMEOUT'
        return [],['外部求解器超时']
    except (ValueError,TypeError,KeyError,IndexError,ArithmeticError,RecursionError,OSError):
        return [],['外部求解器未提供可独立复核的完整候选，不能据此判定无解']
    board.copper=work.copper
    log['accepted']=True
    return steps,[]
