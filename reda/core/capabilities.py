"""Describe the existing executors without granting access to any of them."""
from dataclasses import asdict, dataclass
from inspect import signature


@dataclass(frozen=True)
class Capability:
    family: str
    name: str
    stage: str
    inputs: str
    action: str
    readonly: bool
    parallel: bool = False
    retry: bool = False
    requires: str = 'project policy'
    version: str = 'current project'
    verification: str = 'executor result'
    rollback: str = 'none'
    receipt: str = 'tool result'
    budget: str = 'caller'
    timeout: str = 'executor'


def catalog() -> list[dict]:
    from reda.core import security
    from reda.hardware_ir import service
    from reda.model import tool_registry
    from reda.skills import registry

    entries = []
    for name,tool in tool_registry.TOOLS.items():
        action = security.classify(name)
        entries.append(Capability('agent',name,tool.group,tool.fields,action,
                                  tool.batch or name.startswith('verify_') or action=='read',
                                  tool.batch,tool.retry_read,budget=f'batch <= {tool_registry.MAX_BATCH}'))
    for name,(action,handler) in service.TOOLS.items():
        copy = action in ('copy','restore')
        entries.append(Capability('hardware',name,'project',str(signature(handler)),action,
                                  action in ('read','analysis'),version='file manifest and snapshot',
                                  verification='disk readback' if copy else 'executor result',
                                  rollback='discard candidate' if copy else 'none',
                                  receipt='candidate snapshot' if copy else 'hardware result'))
    for name,skill in registry.catalog().items():
        entries.append(Capability('skill',name,skill['stage'],' '.join(skill['params']),'copy',False,
                                  requires='H4 + once',version='review + snapshot + request',
                                  verification='readback + H6',rollback='discard candidate',
                                  receipt='reda.skills.v1',budget=f'steps <= {registry.LIMIT}'))
    return [asdict(item) for item in entries]
