"""Foreground model consent is separate from job, tool and draft ownership."""
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from uuid import uuid4

from reda.core import security


CURRENT = ContextVar('foreground_model_task',default='')
_LEAD = ContextVar('foreground_lead',default=None)
PARENT = ContextVar('synchronous_model_parent',default='')


@dataclass
class _Run:
    paused: bool = False


@contextmanager
def scope(project,stage,continuation,job_id,dispatch_id=None):
    # Never take an id from the request, the model or an imported thread.
    # A synchronous delegate is a separate foreground invocation.
    task = ''
    if not job_id and not security.ACTIVE.get()[3]:
        if continuation is None or (continuation.get('answer_id') and 'cloud_task' not in continuation):
            task = 'chat:'+uuid4().hex
        else:
            # Old pending grants still need the original empty task to match.
            task = continuation.get('cloud_task','')
    run = _Run()
    # A delegate always keeps its own task. Only a live, direct synchronous
    # call may additionally use a reviewed parent grant at the model gate.
    # Do not restore this capability from a saved child frame or a job.
    lead = _LEAD.get()
    parent = ''
    if (task and dispatch_id and not continuation and stage!='project' and lead
            and lead==(security.key(project),CURRENT.get())):
        parent = lead[1]
    lead_token = _LEAD.set((security.key(project),task) if task and stage=='project' else None)
    parent_token = PARENT.set(parent)
    token = CURRENT.set(task)
    try:
        yield run
    finally:
        CURRENT.reset(token)
        PARENT.reset(parent_token)
        _LEAD.reset(lead_token)
        # A failed validation before the question/retry is claimed keeps its
        # checkpoint. Consumed checkpoints must also close on terminal errors.
        if task and continuation and '_raw' not in continuation and not run.paused:
            with security.database() as db:
                finish(db,project,stage,continuation)


def matches(row,state):
    task = state.get('cloud_task')
    return bool(task and task.startswith('chat:') and row['task']==task and
                row['action']=='cloud' and not state.get('job'))


def finish(db,project,stage,state):
    task = state.get('cloud_task')
    if task and task.startswith('chat:'):
        db.execute("""UPDATE approvals SET state='used' WHERE project=? AND agent=?
                      AND task=? AND action='cloud' AND state='task'""",(security.key(project),stage,task))
