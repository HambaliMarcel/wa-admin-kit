import unittest

from support import Profile


class Templates(unittest.TestCase):
    def load(self, persona):
        p = Profile(persona)
        self.addCleanup(p.close)
        s = p.plugin()
        self.assertEqual(s.BROKEN, "")
        return s

    def test_seller_template(self):
        s = self.load("seller-template")
        self.assertEqual((s.CUSTOMER, s.DEAL_TITLE), ("calon pembeli", "PESANAN SIAP"))
        self.assertIn("online shop", s.FUNNEL_SYSTEM)
        self.assertEqual(s._peaks(), [])

    def test_customer_service_template(self):
        s = self.load("cs-template")
        self.assertEqual((s.CUSTOMER, s.DEAL_TITLE), ("pelanggan", "ESKALASI"))
        self.assertIn("customer-service", s.FUNNEL_SYSTEM)
        self.assertEqual(s.DEAL_FIELDS["bk_price"][0], "Diminta")


if __name__ == "__main__":
    unittest.main()
