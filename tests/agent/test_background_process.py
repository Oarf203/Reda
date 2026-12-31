import json
import os
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from reda.engine.dashboard import dashboard


class ProcessTest(unittest.TestCase):
    def test_main_remains_available_and_delivery_follows_handoff(self):
        started = threading.Event()
        release = threading.Event()

        class Endpoint(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                messages = json.loads(self.rfile.read(int(self.headers['Content-Length'])))['messages']
                content = messages[-1]['content']
                if content.endswith('worker request'):
                    started.set()
                    release.wait(20)
                    answer = 'worker reply'
                elif content.endswith('dispatch') and 'receipts' not in content:
                    answer = json.dumps(dict(tool='delegate_background', args=dict(stage='P9', task='worker request')))
                else:
                    answer = 'main is responsive'
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps({'choices':[{'message':{'content':answer}}]}).encode())

        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, REDA_CONFIG_HOME=tmp, REDA_PROJECTS=tmp, REDA_TEST_KEY='mock'), ThreadingHTTPServer(('127.0.0.1',0),Endpoint) as server:
            threading.Thread(target=server.serve_forever,daemon=True).start()
            try:
                dashboard('configure','mock','',json.dumps(dict(model='test',key_env='REDA_TEST_KEY',base_url=f'http://127.0.0.1:{server.server_port}/v1')))
                dashboard('create','example')
                def main(action, **args):
                    return dashboard(action,'example','project',json.dumps(args))
                main('ask',question='dispatch')
                self.assertTrue(started.wait(10))
                self.assertEqual(main('ask',question='next')['answer'],'main is responsive')
                thread=main('thread')
                main('handoff',number=1,last=thread['turns'][-1]['id'],next='review')
                release.set()
                deadline=time.monotonic()+10
                while not main('thread')['receipts'] and time.monotonic()<deadline:
                    threading.Event().wait(0.05)
                receipt,=main('thread')['receipts']
                task,=main('jobs')
                self.assertEqual((task['id'],task['state'],task['delivered']),(receipt['id'],'done',2))
                self.assertEqual(json.loads(receipt['result'])['answer'],'worker reply')
            finally:
                release.set()
                server.shutdown()
