import base64
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import raju_server as server


class MultilingualChatTest(unittest.TestCase):
    caretaker = "+15550100101"
    parent = "+15550100102"

    def setUp(self):
        temp = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.multiple(server, DB=str(Path(temp) / "raju.sqlite3"), LOCAL=True,
                                         LIVE_SARVAM=False, worker=lambda _: None, model_worker=lambda _: None,
                                         translation_worker=lambda _: None))
        self.client = self.enterContext(TestClient(server.app))
        self.call("PUT", "/home", self.caretaker, {"name": "Family"})
        self.call("POST", "/home/invites", self.caretaker, {"phone": self.parent, "name": "Mum", "language": "mai"})
        self.call("PUT", "/membership", self.parent, {"reminders": True, "sharing": False})

    def call(self, method, path, phone, data=None, status=200):
        response = self.client.request(method, path, headers={"Authorization": f"Bearer {phone}"}, json=data)
        self.assertEqual(response.status_code, status, response.text)
        return response

    def test_chat_translation_preserves_source_and_audio_follows_language(self):
        greeting = "Hi, I’m Raju. I’m here whenever you want to talk about your day."
        self.call("PUT", "/me/language", self.parent, {"language": "zz"}, status=422)
        with patch.object(server, "sarvam_enabled", return_value=True), patch.object(server.sarvam, "_request") as api:
            row = self.call("GET", "/chat", self.parent).json()["messages"][0]
            self.assertTrue(row["translation_pending"])
            api.return_value = {"translated_text": "प्रणाम, हम राजू छी।"}
            self.assertTrue(server.translate_next_message())
            api.assert_called_once_with("/translate", json={"input": greeting,
                "source_language_code": "en-IN", "target_language_code": "mai-IN", "model": "sarvam-translate:v1"})
            self.assertFalse(server.translate_next_message())
            row = self.call("GET", "/chat", self.parent).json()["messages"][0]
            self.assertEqual((row["body"], row["body_language"], row["original_body"]),
                             ("प्रणाम, हम राजू छी।", "mai", greeting))
            audio_url = f"/chat/{row['id']}/audio"
            self.call("GET", audio_url, self.parent, status=503)
            self.call("PUT", "/me/language", self.parent, {"language": "ta"})
            api.return_value = {"translated_text": "வணக்கம், நான் ராஜு."}
            self.assertTrue(server.translate_next_message())
            api.return_value = {"audios": [base64.b64encode(b"Tamil audio").decode()]}
            self.assertEqual(self.call("GET", audio_url, self.parent).content, b"Tamil audio")
            self.assertEqual(api.call_args.kwargs["json"]["language_code"], "ta-IN")
            self.call("PUT", "/me/language", self.parent, {"language": "en"})
            api.return_value = {"audios": [base64.b64encode(b"English audio").decode()]}
            self.assertEqual(self.call("GET", audio_url, self.parent).content, b"English audio")
            self.assertEqual(api.call_args.kwargs["json"]["language_code"], "en-IN")

    def test_maithili_voice_is_transcribed_then_understood_without_replacing_transcript(self):
        sent = self.call("POST", "/chat", self.parent, {
            "client_id": "voice-for-test", "general": True, "kind": "voice",
            "media": base64.b64encode(b"test voice").decode(),
        }).json()["id"]
        with patch.object(server, "sarvam_enabled", return_value=True), patch.object(server.sarvam, "_request") as api:
            api.side_effect = [{"transcript": "हम खा लेलहुँ।"}, {"translated_text": "I ate."}]
            replies = []

            def compose(body, history, language):
                replies.append((body, language))
                return "Thanks for telling me."

            self.assertTrue(server.goals.process_job(server.database, server.now, server.message,
                None, None, compose=compose, read_voice=server.transcribe_reply, normalize=server.model_body))
            self.assertEqual(replies, [("I ate.", "mai")])
            self.assertEqual(api.call_args_list[0].kwargs["data"]["language_code"], "mai-IN")
            items = self.call("GET", "/chat", self.parent).json()["messages"]
            self.assertEqual(next(row for row in items if row["id"] == sent)["body"], "हम खा लेलहुँ।")
