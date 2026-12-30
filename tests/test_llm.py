"""Exercise the HTTP protocol against an in-process fake provider, never a paid API."""
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from network_sql.llm import generate_sql


class ModelClientTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.requests = []
        cls.status = 200
        cls.body = b''
        cls.location = None
        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                length = int(self.headers.get('Content-Length', 0))
                cls.requests.append({'path':self.path,'authorization':self.headers.get('Authorization'),
                                     'body':json.loads(self.rfile.read(length))})
                self.send_response(cls.status)
                if cls.location:
                    self.send_header('Location',cls.location)
                self.send_header('Content-Type','application/json')
                self.end_headers()
                self.wfile.write(cls.body)
            def log_message(self, *args):
                pass
        cls.server = ThreadingHTTPServer(('127.0.0.1',0),Handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever,daemon=True)
        cls.thread.start()
        cls.base = f'http://127.0.0.1:{cls.server.server_port}/v1'

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def setUp(self):
        type(self).requests.clear()
        type(self).status = 200
        type(self).location = None
        type(self).body = json.dumps({'choices':[{'message':{'content':' SELECT 1; '}}]}).encode()
        self.environment = patch.dict('os.environ', {'LLM_BASE_URL':self.base,'LLM_MODEL':'offline-test','LLM_API_KEY':'fake-local-test-token'})
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def test_chat_completion_body_and_server_side_credentials(self):
        messages = [{'role':'user','content':'Count devices'}]
        self.assertEqual(generate_sql(messages),'SELECT 1;')
        self.assertEqual(len(self.requests),1)
        request = self.requests[0]
        self.assertEqual(request['path'],'/v1/chat/completions')
        self.assertEqual(request['body'],{'model':'offline-test','messages':messages})
        self.assertEqual(request['authorization'],'Bearer fake-local-test-token')
        self.assertNotIn('fake-local-test-token',json.dumps(request['body']))

    def test_api_error_is_not_retried_or_echoed(self):
        type(self).status = 429
        type(self).body = b'{"error":"provider echoed fake-local-test-token"}'
        with self.assertRaisesRegex(ValueError,'HTTP 429') as context:
            generate_sql([])
        self.assertNotIn('fake-local-test-token',str(context.exception))
        self.assertEqual(len(self.requests),1)

    def test_invalid_json_missing_text_and_large_responses(self):
        for body, message in [(b'not-json','invalid JSON'),(b'{}','no text'),(b'{"choices":null}','no text'),(b'x'*1_000_001,'1 MB')]:
            type(self).body = body
            with self.subTest(message=message), self.assertRaisesRegex(ValueError,message):
                generate_sql([])

    def test_redirect_is_not_followed(self):
        type(self).status = 302
        type(self).location = self.base + '/unexpected'
        with self.assertRaisesRegex(ValueError,'HTTP 302'):
            generate_sql([])
        self.assertEqual(len(self.requests),1)

    def test_bad_configuration_fails_before_http(self):
        for base in ['', 'ftp://example.com', 'https://user:password@example.com/v1', 'https://example.com/v1?token=oops', 'https://example.com/v1#fragment', 'http://example.com/v1']:
            with self.subTest(base=base), patch.dict('os.environ', {'LLM_BASE_URL':base}):
                with self.assertRaises(ValueError):
                    generate_sql([])
        self.assertEqual(self.requests,[])

    def reply(self, text):
        type(self).body = json.dumps({'choices':[{'message':{'content':text}}]}).encode()
        return generate_sql([])

    def test_single_markdown_block_is_unwrapped(self):
        for text in ['```sql\nSELECT 1\n```', '```\nSELECT 1\n```', '```SQL\r\nSELECT 1\r\n```',
                     'Here is the query:\n\n```sqlite\nSELECT 1\n```\nIt counts devices.']:
            with self.subTest(text=text):
                self.assertEqual(self.reply(text),'SELECT 1')

    def test_several_or_unclosed_blocks_are_left_for_review(self):
        for text in ['```sql\nSELECT 1\n```\nor\n```sql\nSELECT 2\n```', '```sql\nSELECT 1']:
            with self.subTest(text=text):
                self.assertEqual(self.reply(text),text)

    def test_refusals_are_normalized(self):
        for text in ['UNSUPPORTED', 'UNSUPPORTED.', 'unsupported;', '`UNSUPPORTED`', '```sql\nUNSUPPORTED\n```',
                     'UNSUPPORTED: no interface data in this schema.', '**UNSUPPORTED**\n\nNo such data.']:
            with self.subTest(text=text):
                self.assertEqual(self.reply(text),'UNSUPPORTED')

    def test_sql_mentioning_unsupported_is_not_a_refusal(self):
        sql = "SELECT hostname FROM devices WHERE hostname = 'UNSUPPORTED'"
        self.assertEqual(self.reply(sql),sql)
