import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from agentbudget import Ledger, LedgerError, cents, money, month, render_report

P="2026-12"
class TestAgentBudget(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=os.path.join(self.temp.name,"ledger.db")
        self.ledger=Ledger(self.path)
        self.ledger.init("PLN",100_00,50_00)
    def tearDown(self):
        self.ledger.close()
        self.temp.cleanup()
    def test_exact_money(self):
        self.assertEqual(cents("2.30"),230)
        self.assertEqual(money(-5),"-0.05")
        for value in ["NaN","Infinity","-1","1.001","1e30","oops"]:
            with self.assertRaises(LedgerError): cents(value)
    def test_month_validation(self):
        for x in ["2026-13","12/2026","2026-1"]:
            with self.assertRaises(LedgerError): month(x)
    def test_revenue_and_expenses(self):
        self.ledger.record("revenue",120_00,"Paid invoice",P)
        self.ledger.record("expense",22_00,"Subscription",P)
        stats=self.ledger.summary(P)
        self.assertEqual(stats["profit"],98_00)
        self.assertEqual(stats["profit_gap"],0)
        self.assertEqual(stats["available_budget"],78_00)
        self.assertEqual(self.ledger.summary("2027-01")["revenue"],0)
    def test_approval_and_reservation(self):
        key=self.ledger.propose("Website work",80_00,P)
        self.ledger.approve(key)
        self.assertEqual(self.ledger.summary(P)["available_budget"],20_00)
        blocked=self.ledger.propose("Extra work",21_00,P)
        with self.assertRaises(LedgerError): self.ledger.approve(blocked)
        self.assertEqual(self.ledger.get_task(blocked)["state"],"proposed")
        self.ledger.record("expense",25_00,"Actual cost",P,key)
        self.assertEqual(self.ledger.summary(P)["reserved"],55_00)
        self.assertEqual(self.ledger.summary(P)["available_budget"],20_00)
        self.ledger.finish(key,"Delivered")
        self.assertEqual(self.ledger.summary(P)["available_budget"],75_00)
    def test_actual_overrun_is_recorded(self):
        key=self.ledger.propose("Work",30_00,P)
        self.ledger.approve(key)
        self.ledger.record("expense",110_00,"Unexpected charge",P,key)
        stats=self.ledger.summary(P)
        self.assertEqual(stats["expense"],110_00)
        self.assertEqual(stats["available_budget"],-10_00)
        with self.assertRaises(LedgerError): self.ledger.approve(self.ledger.propose("More work",1,P))
    def test_cancel_releases_budget(self):
        key=self.ledger.propose("Test",100_00,P)
        self.ledger.approve(key)
        self.ledger.finish(key,"Cancelled",cancel=True)
        self.assertEqual(self.ledger.summary(P)["available_budget"],100_00)
        with self.assertRaises(LedgerError): self.ledger.approve(key)
    def test_state_transitions_and_period(self):
        key=self.ledger.propose("Test",10,P)
        with self.assertRaises(LedgerError): self.ledger.finish(key,"Premature")
        with self.assertRaises(LedgerError): self.ledger.record("expense",10,"Wrong month","2027-01",key)
        self.ledger.approve(key)
        with self.assertRaises(LedgerError): self.ledger.approve(key)
        self.ledger.finish(key,"Done")
        with self.assertRaises(LedgerError): self.ledger.finish(key,"Duplicate")
    def test_parallel_approvals_do_not_overbook(self):
        keys=[self.ledger.propose(f"Task {i}",60_00,P) for i in range(2)]
        def worker(key):
            ledger=Ledger(self.path)
            try:
                ledger.approve(key)
                return True
            except LedgerError:
                return False
            finally:
                ledger.close()
        with ThreadPoolExecutor(max_workers=2) as pool:
            result=list(pool.map(worker,keys))
        self.assertEqual(sum(result),1)
        self.assertEqual(self.ledger.summary(P)["reserved"],60_00)
    def test_html_escapes_user_data(self):
        self.ledger.propose("<script>alert(1)</script>",0,P)
        self.ledger.record("revenue",100,"<img src=x onerror=alert(1)>",P)
        report=render_report(self.ledger,P)
        self.assertNotIn("<script>",report)
        self.assertIn("&lt;script&gt;",report)
        self.assertIn("&lt;img",report)
    def test_audit_sequence(self):
        key=self.ledger.propose("Audit",100,P)
        self.ledger.approve(key)
        self.ledger.finish(key,"done")
        actions=[event["action"] for event in self.ledger.audit()]
        self.assertEqual(actions,["initialized","proposed","approved","completed"])
    def test_reinitialization_does_not_change_config(self):
        with self.assertRaises(LedgerError): self.ledger.init("EUR",20,10)
        self.assertEqual(self.ledger.config()["currency"],"PLN")

if __name__=="__main__": unittest.main()
