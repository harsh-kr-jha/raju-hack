import hmac
import io
import json
import os
import sqlite3
from contextlib import closing
import tempfile
import unittest
from unittest.mock import Mock, patch

import server


class LoopTest(unittest.TestCase):
    def webhook(self, mid, body, secret=b"test"):
        value = {"metadata": {"phone_number_id": "123"}, "messages": [
            {"type": "text", "from": "919999999999", "id": mid,
             "timestamp": "1798200000", "text": {"body": body}}]}
        raw = json.dumps({"entry": [{"changes": [{"value": value}]}]}).encode()
        sig = hmac.new(secret, raw, "sha256").hexdigest()
        request = Mock()
        request.makefile.return_value = io.BytesIO((
            f"POST /webhook HTTP/1.0\r\nContent-Length: {len(raw)}\r\n"
            f"X-Hub-Signature-256: sha256={sig}\r\n\r\n").encode() + raw)
        server.Webhook(request, ("localhost", 1), None)
        return request.sendall.call_args_list[0].args[0].split()[1]

    @patch.dict(os.environ, WA_PHONE_ID="123", WA_APP_SECRET="test", SARVAM_API_KEY="dummy")
    @patch.object(server, "SarvamAI")
    @patch.object(server, "send")
    def test_loop(self, send, ai):
        with tempfile.TemporaryDirectory() as tmp, patch.object(server, "DB", tmp + "/test.db"):
            server.configure()
            server.start("919999999999")
            self.assertEqual(self.webhook("bad", "hi", b"bad"), b"403")
            self.assertEqual(self.webhook("one", "hi"), b"200")
            server.process()
            self.assertEqual(send.call_count, 2)
            ai.return_value.chat.completions.return_value.choices = [Mock()]
            ai.return_value.chat.completions.return_value.choices[0].message.content = '{"status":"ate","foods":["dal","rice"]}'
            for _ in range(2):
                self.webhook("two", "मैंने दाल चावल खाया")
                server.process()
            self.webhook("three", "STOP")
            self.webhook("four", "hello")
            server.process()
            with closing(sqlite3.connect(server.DB)) as db, db:
                self.assertEqual(db.execute("SELECT status,foods FROM replies ORDER BY rowid").fetchall(),
                                 [("greeting", None), ("ate", '["dal", "rice"]')])
            ai.assert_called_once()
