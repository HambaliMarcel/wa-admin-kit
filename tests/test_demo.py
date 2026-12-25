"""tools/demo.py as people run it: its own process, its own folder, nothing sent to WhatsApp."""
import json
import os
import subprocess
import sys
import tempfile
import unittest
import urllib.request

from support import REPO


class Demo(unittest.TestCase):
    def test_page_has_chats_and_sends_to_the_stand_in(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            env = {**os.environ, "TEMP": folder, "TMP": folder, "TMPDIR": folder}
            demo = subprocess.Popen([sys.executable, str(REPO / "tools" / "demo.py"), "--port", "0"], env=env, text=True,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            try:
                url = demo.stdout.readline().split()[-4]
                call = lambda path, body=None: json.load(urllib.request.urlopen(urllib.request.Request(
                    url + path, body and json.dumps(body).encode(), {"X-WA-Admin": "1"}), timeout=20))
                chats = call("/api/leads")
                self.assertGreater(len(chats["leads"]), 20)
                self.assertTrue(any(lead["waiting"] for lead in chats["leads"]))
                self.assertGreater(call("/api/leads/stats?days=30")["funnel"]["won"], 0)
                self.assertEqual(call("/api/leads/send", {"jid": chats["leads"][0]["jid"], "text": "tes"})["ok"], True)
            finally:
                demo.kill()
                demo.communicate()


if __name__ == "__main__":
    unittest.main()
