"""Stage-scoped desktop updates, separate from model text and persisted receipts."""
import json
import os
from threading import Lock


class Progress:
    def __init__(self,stage):
        self.enabled = os.environ.get('REDA_TOOL_PROGRESS')=='1' and os.environ.get('REDA_STREAM_SCOPE')==stage
        self.lock = Lock()

    def emit(self,number,phase,**fields):
        if not self.enabled:
            return
        event = dict(number=number,phase=phase,**fields)
        with self.lock:
            try:
                print(json.dumps({'tool_progress':event}),flush=True)
            except OSError:
                # A disconnected view must not turn a completed operation into a retry.
                self.enabled = False

    def start(self,number,call,parallel,inputs):
        if not self.enabled:
            return
        name,args = call
        target = ''
        if name=='board_query' and isinstance(args.get('query'),str):
            target = args['query'][:80]
        elif name=='read_input' and args.get('file') in inputs:
            target = args['file']
        elif name in ('delegate','delegate_background') and isinstance(args.get('stage'),str):
            target = args['stage'][:12]
        self.emit(number,'running',tool=name,target=target,parallel=parallel,continuation='cursor' in args)

    def finish(self,number,step):
        if not self.enabled:
            return
        info = {k:step[k] for k in ('status','code','ms','attempts') if k in step}
        result = step['result']
        if step['tool'] in ('board_query','read_input') and step['status']!='error':
            info['more'] = bool(result.get('next'))
            if step['tool']=='read_input':
                info.update({k:result[k] for k in ('end_byte','total_bytes') if k in result})
            elif result.get('page'):
                info['page'] = {k:result['page'][k] for k in ('field','end','total')}
        self.emit(number,'finished',**info)
