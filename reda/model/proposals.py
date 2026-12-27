"""Normalize one *complete* assistant message before authorizing any tool."""
from dataclasses import dataclass
import json

from . import assertions, stage_tools, tool_registry


@dataclass(frozen=True)
class Proposal:
    calls: tuple = ()
    assistant: dict | None = None
    error: str | None = None
    count: int = 1

    def output(self, index, step):
        return dict(role='tool',tool_call_id=self.assistant['tool_calls'][index]['id'],
                    _error=step['status']=='error',content=json.dumps(step['result'],ensure_ascii=False))


def normalize(result, native, width):
    """Keep explanation, structured calls and rejected bytes on separate paths."""
    assistant = result.pop('assistant', None)
    call = result.pop('call', None)
    calls = result.pop('calls', [])
    overflow = result.pop('_batch_overflow', 0)
    answer = result['answer']
    if result.pop('_invalid_call',False):
        return Proposal(error='native_arguments')
    if call is not None or calls or overflow:
        content = (assistant or {}).get('content') or ''
        count = overflow or len(calls) or 1
        if (not native or (call is not None and calls) or assertions.PROTOCOL.search(answer)
                or assertions.PROTOCOL.search(content) or (content and content!=answer)):
            return Proposal(error='mixed',count=count)
        if overflow or count>width:
            return Proposal(error='batch_overflow',count=count)
        # Only the function block is actionable. Never replay free text in a
        # correction, a checkpoint, or a purported final receipt.
        result['answer'] = ''
        return Proposal((call,) if call is not None else tuple(calls),dict(assistant,content=None),count=count)
    if not native:
        try:
            call = stage_tools.request_from(answer)
        except ValueError:
            return Proposal(error='text_format')
        if call is not None:
            return Proposal((call,))
    if assertions.PROTOCOL.search(answer):
        return Proposal(error='native_format' if native else 'text_format')
    return Proposal()


def can_correct(issue, previous, steps, corrections):
    if issue=='mixed' or corrections>=2:
        return False
    if not previous:
        return True
    # A second correction requires new read-only evidence. A successful
    # write, an approval or a duplicate lookup cannot extend the loop.
    return (issue!='batch_overflow' and previous['reason']!='batch_overflow'
            and any(s['status']!='error' and not s.get('reused') and
                    s['tool'] in tool_registry.BATCH_READS | {'workflow_plan','engineering_decide','engineering_progress'}
                    for s in steps[previous['after_step']:]))
