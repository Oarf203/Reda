"""Task-local immutable bindings for isolated stage reads."""
from contextvars import ContextVar


INPUTS = ContextVar('job_inputs',default=None)


def input_path(project,stage,key,original):
    binding = INPUTS.get()
    if binding is None:
        return original
    if binding[:2]!=(project.resolve(),stage) or key not in binding[2]:
        raise FileNotFoundError('任务快照没有该输入')
    return binding[2][key]
