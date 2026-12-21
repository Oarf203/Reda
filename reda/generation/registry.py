"""Only the packaged dispatcher is reachable from a JSON request."""
from .catalog import KINDS


def builtin(kind, req, goals):
    if kind not in KINDS:
        raise ValueError('unknown_kind')
    from .plugins import generate as plugin_generate
    return plugin_generate(kind, req, goals)
