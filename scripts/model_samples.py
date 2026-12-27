"""Fixed, single-attempt compatibility samples. No project, chat, tools or fallback route."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import time

from reda.core import security
from reda.model import assertions, profiles, request_errors, stage_tools, transport


def run(name, count):
    if type(count) is not int or not 1 <= count <= 6:
        raise ValueError('需要 1 至 6 次固定请求')
    base = profiles.profile_fields(profiles.settings()['profiles'][name])
    if base['data_scope']=='question':
        raise ValueError('仅当前问题模式不测试工具')
    modes = [('text',True),('native',True),('text',False),('native',False),('text',True),('native',True)]
    with TemporaryDirectory() as root, security.session(Path(root),'project'):
        for mode, stream in modes[:count]:
            profile = dict(base,tool_mode=mode,stream=stream,batch_reads=False)
            context = dict(_probe=True,_sample=True,_allowed=['reda_probe'])
            def send():
                return transport._ask(name,profile,transport.PROBE_QUESTION,context,[],'','')
            start = time.monotonic()
            item = dict(mode=mode,stream=stream,ok=False)
            try:
                try:
                    result = send()
                except security.ApprovalRequired as pause:
                    # --live approves this one fixed sample only. The first guard
                    # raised before opening a connection. Never retry a sent body.
                    security.manage(Path(root),'project','security_decide',dict(id=pause.approval_id,choice='once'))
                    result = send()
                text = result['answer']
                if mode=='native':
                    valid = result.get('call')==('reda_probe',{}) and not assertions.PROTOCOL.search(text)
                else:
                    valid = stage_tools.request_from(text)==('reda_probe',{})
                item.update(ok=valid,actual_stream=result['streamed'],tokens=result['usage']['total'])
            except (OSError,ValueError) as exc:
                item.update(request_errors.diagnostic(exc))
            yield dict(item,ms=round((time.monotonic()-start)*1000))
            if item.get('http_status') in (401,403,429) or item.get('code')=='unknown':
                break


if __name__=='__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live',required=True,help='Explicitly authorize fixed, possibly billed samples for this profile')
    parser.add_argument('--count',type=int,choices=range(1,7),default=2)
    options = parser.parse_args()
    for row in run(options.live,options.count):
        print(json.dumps(row,ensure_ascii=False),flush=True)
