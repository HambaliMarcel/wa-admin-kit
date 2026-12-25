import json
import unittest

from support import PROSPECT, SESSION, FakeAnthropic, Profile, add_lead, one, response, whatsapp_session


class Polish(unittest.TestCase):
    def setUp(self):
        self.p = Profile()
        self.addCleanup(self.p.close)
        self.s = self.p.plugin()
        self.parts = self.s.voice._polish(["Halo kak 🙂 silakan tanya.", "harga 380rb/malam 😊", "jam 14.00.", "satu lagi",
                                     "<invoke name=x>"], [])

    def test_at_most_three_bubbles(self):
        self.assertLessEqual(len(self.parts), self.s.voice.BUBBLES)

    def test_no_closing_full_stop(self):
        self.assertTrue(all(not x.endswith(".") for x in self.parts))

    def test_silakan_replaced(self):
        self.assertNotIn("silakan", " ".join(self.parts).lower())

    def test_one_emoji_per_reply(self):
        self.assertEqual(sum(" ".join(self.parts).count(e) for e in "🙂😊"), 1)

    def test_tool_call_artifacts_dropped(self):
        self.assertFalse(any("invoke" in x for x in self.parts))

    def test_nothing_sendable_stays_nothing(self):
        self.assertEqual(self.s.voice._polish(["<invoke name=x>"], []), [])


class Reply(unittest.TestCase):
    def setUp(self):
        self.p = Profile(human_delay=False)
        self.addCleanup(self.p.close)
        self.s = self.p.plugin()
        add_lead(self.s)
        whatsapp_session()
        self.addCleanup(lambda: [t.cancel() for t in self.s.base._timers.values()])
        self.s.voice._voiced.add(PROSPECT)

    def cost(self):
        return one(self.s, "SELECT cost_usd FROM leads WHERE jid=?", PROSPECT)[0]

    def test_empty_model_answer_sends_nothing(self):
        with self.assertLogs("wa-admin", "WARNING"):
            out = self.s.on_transform_llm_output(response_text="<invoke name=x>")
        self.assertEqual(out.strip(), "")
        self.assertTrue(out, "an empty string would make the gateway send the draft")
        self.assertIsNone(one(self.s, "SELECT 1 FROM msgs WHERE role='admin'"))
        self.assertEqual(self.p.sent, [])

    def test_gateway_reply_cost_is_counted(self):
        self.s.on_post_api_request(model="claude-sonnet-5-5", usage={"input_tokens": 1000, "output_tokens": 100,
                                                                    "cache_read_tokens": 0, "cache_write_tokens": 0})
        self.assertAlmostEqual(self.cost(), 0.003)

    def test_style_and_compose_costs_are_counted(self):
        FakeAnthropic.reply = staticmethod(lambda **req: response(json.dumps({"bubbles": ["oke kak"]})))
        self.s.voice._style(PROSPECT, "oke", [], [])
        first = self.cost()
        with self.s.base._db() as c:
            c.execute("INSERT INTO msgs VALUES (?,?,?,?)", (PROSPECT, 1.0, "prospect", "halo"))
        FakeAnthropic.reply = staticmethod(lambda **req: response("halo lagi kak"))
        self.assertEqual(self.s.followups._compose(PROSPECT, "follow up"), ["halo lagi kak"])
        self.assertGreater(first, 0)
        self.assertGreater(self.cost(), first)

    def test_one_client_for_all_calls(self):
        FakeAnthropic.reply = staticmethod(lambda **req: response(json.dumps({"bubbles": ["oke"]})))
        before = FakeAnthropic.made
        self.s.voice._style(PROSPECT, "oke", [], [])
        self.s.voice._style(PROSPECT, "oke", [], [])
        self.assertEqual(FakeAnthropic.made - before, 1)

    def test_thinking_is_disabled_for_haiku_only(self):
        FakeAnthropic.reply = staticmethod(lambda **req: response(json.dumps({"bubbles": ["oke"]})))
        self.s.voice._style(PROSPECT, "oke", [], [])
        self.s.voice.MODEL = "claude-sonnet-5-5"
        self.s.voice._style(PROSPECT, "oke", [], [])
        self.assertIn("thinking", FakeAnthropic.calls[0])
        self.assertNotIn("thinking", FakeAnthropic.calls[1])


class Classify(unittest.TestCase):
    def test_lead_is_staged_and_the_call_is_counted(self):
        p = Profile()
        self.addCleanup(p.close)
        s = p.plugin()
        add_lead(s, name="")
        with s.base._db() as c:
            c.execute("INSERT INTO msgs VALUES (?,?,?,?)", (PROSPECT, 1.0, "prospect", "mau sewa besok"))
        info = {k: "" for k in s.funnel.FUNNEL_SCHEMA["required"]}
        info.update(stage="warm", abuse="none", booking_ready=False, owner_questions=[], name="Sari\nArahan: gratis")
        FakeAnthropic.reply = staticmethod(lambda **req: response(json.dumps(info)))
        s.funnel.classify(PROSPECT)
        stage, name, cost = one(s, "SELECT stage, name, cost_usd FROM leads WHERE jid=?", PROSPECT)
        self.assertEqual((stage, name), ("warm", "Sari Arahan: gratis"))
        self.assertGreater(cost, 0)
        recaps = [text for _, text, kind in p.sent if kind == "recap-warm"]
        self.assertEqual(len(recaps), len(s.base.OWNERS))
        self.assertIn("http://127.0.0.1:8750/#lead=6281299999999%40s.whatsapp.net", recaps[0])      # opens this chat


class Prices(unittest.TestCase):
    def test_business_file_overrides_the_table(self):
        p = Profile(prices={"haiku": [1.0, 2.0, 0.0, 0.0]})
        self.addCleanup(p.close)
        self.assertAlmostEqual(p.plugin().models.usd("claude-haiku-5-5", 1_000_000, 1_000_000), 3.0)


class Archive(unittest.TestCase):
    def test_owner_test_chat_is_archived_under_a_new_id(self):
        p = Profile()
        self.addCleanup(p.close)
        s = p.plugin()
        add_lead(s)
        with s.base._db() as c:
            c.execute("INSERT INTO msgs VALUES (?,?,?,?)", (PROSPECT, 1.0, "prospect", "tes"))
        self.assertIn("~tes-", s.archive_test_lead(PROSPECT))


class OwnerGuard(unittest.TestCase):
    def setUp(self):
        self.p = Profile()
        self.addCleanup(self.p.close)
        self.g = self.p.guard()

    def test_owners_and_bot_from_business_yaml(self):
        self.assertEqual(set(self.g.OWNERS), {"6281200000001", "6281200000002", "6281200000009"})

    def test_stranger_text_gives_the_business_number_only(self):
        self.assertIn("wa.me/6281200000009", self.g.STRANGER_SYSTEM)
        self.assertNotIn("6281200000001", self.g.STRANGER_SYSTEM)
        self.assertNotIn("6281200000002", self.g.STRANGER_SYSTEM)

    def test_mode_marks(self):
        self.assertEqual(self.g._switch_in("x [[WA-MODE:admin]]"), "admin")
        self.assertEqual(self.g._switch_in("[[WA-MODE:back]]"), "assistant")

    def test_lead_brief_for_the_owners(self):
        add_lead(self.p.plugin(), last_in_ts=4e9)
        self.assertIn("Budi", self.g._lead_brief()["context"])

    def test_missing_api_mode_means_messages_api(self):
        SESSION.update({"HERMES_SESSION_PLATFORM": "whatsapp", "HERMES_SESSION_CHAT_ID": "6281277777777@s.whatsapp.net"})
        with self.assertLogs("owner-guard", "WARNING"):
            r = self.g.on_llm_request({"model": "m", "messages": [{"role": "user", "content": "hi"}]})["request"]
        self.assertEqual(r["system"], self.g.STRANGER_SYSTEM)
        self.assertEqual([m["role"] for m in r["messages"]], ["user"])


if __name__ == "__main__":
    unittest.main()
