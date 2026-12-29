# SPDX-License-Identifier: Apache-2.0
# Copyright (c) 2026 KelpLedger benchmark contributors
"""Ten business acceptance cases for the KelpLedger kernel."""
import unittest

from kelpl.auth import JournalWorkflow, Principal
from kelpl.billing import BillingService
from kelpl.closed import CloseService, convert, eliminate, fx_settlement
from kelpl.contractd import ContractService, Obligation
from kelpl.earnd import RecognitionService, VariableConsideration, rollforward, utc_period
from kelpl.engine import KelpLedger
from kelpl.errors import KelpError
from kelpl.migration import MigrationService, dedupe_bills, legacy_write, migrate, parse_legacy_amount
from kelpl.outbox import Broker, Consumer, Outbox, RelayCrash, relay


class Base(unittest.TestCase):
    def assert_code(self, code, fn, *args, **kwargs):
        with self.assertRaises(KelpError) as ctx:
            fn(*args, **kwargs)
        self.assertEqual(ctx.exception.code, code)

    @staticmethod
    def p(actor, entity, *roles):
        return Principal(actor, entity, frozenset(roles))

    def lines(self, debit_account="cash", credit_account="revenue", amount=1200):
        return [{"account": debit_account, "debit": amount}, {"account": credit_account, "credit": amount}]


class Case01Auth(Base):
    def test_three_way_segregation(self):
        wf = JournalWorkflow()
        wf.add_entity("E1")
        wf.add_principal(self.p("a", "E1", "maker", "reviewer", "poster"))
        wf.add_principal(self.p("r", "E1", "reviewer", "poster"))
        wf.add_principal(self.p("p", "E1", "poster"))
        entry = wf.create_entry("a", "E1", "2024-01", self.lines(), "initial")
        self.assertTrue(entry["entry_id"].startswith("JE-"))
        self.assert_code("E_SOD", wf.review_entry, "a", entry["entry_id"])
        wf.review_entry("r", entry["entry_id"])
        self.assert_code("E_SOD", wf.post_entry, "a", entry["entry_id"])
        self.assert_code("E_SOD", wf.post_entry, "r", entry["entry_id"])
        posted = wf.post_entry("p", entry["entry_id"])
        self.assertEqual(posted["status"], "posted")
        self.assertEqual(posted["poster"], "p")

    def test_roles_and_balanced_lines(self):
        wf = JournalWorkflow()
        wf.add_principal(self.p("m", "E1", "maker"))
        wf.add_principal(self.p("v", "E1", "viewer"))
        self.assert_code("E_FORBIDDEN", wf.create_entry, "v", "E1", "2024-01", self.lines())
        bad = [{"account": "cash", "debit": 100}, {"account": "revenue", "credit": 99}]
        self.assert_code("E_VALIDATION", wf.create_entry, "m", "E1", "2024-01", bad)
        both = [{"account": "cash", "debit": 100, "credit": 100}]
        self.assert_code("E_VALIDATION", wf.create_entry, "m", "E1", "2024-01", both)
        self.assert_code("E_VALIDATION", wf.create_entry, "m", "E1", "2024-01", [])

    def test_cross_entity_is_hidden(self):
        wf = JournalWorkflow()
        wf.add_entity("E1")
        wf.add_entity("E2")
        wf.add_principal(self.p("m1", "E1", "maker"))
        wf.add_principal(self.p("boss2", "E2", "maker", "reviewer", "poster"))
        self.assert_code("E_NOT_FOUND", wf.create_entry, "boss2", "E1", "2024-01", self.lines())
        entry = wf.create_entry("m1", "E1", "2024-01", self.lines())
        self.assert_code("E_NOT_FOUND", wf.review_entry, "boss2", entry["entry_id"])
        self.assert_code("E_NOT_FOUND", wf.post_entry, "ghost", entry["entry_id"])

    def test_post_requires_review(self):
        wf = JournalWorkflow()
        wf.add_principal(self.p("m", "E1", "maker"))
        wf.add_principal(self.p("p", "E1", "poster"))
        entry = wf.create_entry("m", "E1", "2024-01", self.lines())
        self.assert_code("E_VERSION", wf.post_entry, "p", entry["entry_id"])
        self.assertEqual(wf.get_entry(entry["entry_id"])["status"], "draft")

    def test_returned_entries_are_copies(self):
        wf = JournalWorkflow()
        wf.add_principal(self.p("m", "E1", "maker"))
        entry = wf.create_entry("m", "E1", "2024-01", self.lines())
        entry["lines"][0]["debit"] = 999999
        self.assertEqual(wf.get_entry(entry["entry_id"])["lines"][0]["debit"], 1200)


class Case02Contracts(Base):
    def test_allocation_residual_tie_break(self):
        cs = ContractService()
        snap = cs.register("E1", "C1", "CUST-SYN-1", "USD", 10000,
                           [{"obligation_id": "O1", "ssp": 1000, "method": "point"},
                            {"obligation_id": "O2", "ssp": 1000, "method": "progress"},
                            {"obligation_id": "O3", "ssp": 1000, "method": "progress"}], "2024-01-01")
        self.assertEqual(snap["version"], 1)
        detail = cs.allocation_detail("E1", "C1", "2024-01-15")
        self.assertEqual(detail["amounts"], {"O1": 3334, "O2": 3333, "O3": 3333})
        self.assertEqual(detail["residual"], 1)
        self.assertEqual(detail["residual_to"], "O1")

    def test_amendment_is_prospective_from_effective_date(self):
        cs = ContractService()
        obs = [{"obligation_id": "O1", "ssp": 1000, "method": "point"},
               {"obligation_id": "O2", "ssp": 1000, "method": "progress"},
               {"obligation_id": "O3", "ssp": 1000, "method": "progress"}]
        cs.register("E1", "C1", "CUST-SYN-1", "USD", 10000, obs, "2024-01-01")
        cs.amend("E1", "C1", "2024-03-01", 12000, obs)
        before = cs.allocation_detail("E1", "C1", "2024-02-15")
        self.assertEqual(before["version"], 1)
        self.assertEqual(before["amounts"], {"O1": 3334, "O2": 3333, "O3": 3333})
        after = cs.allocation_detail("E1", "C1", "2024-03-01")
        self.assertEqual(after["version"], 2)
        self.assertEqual(after["amounts"], {"O1": 4000, "O2": 4000, "O3": 4000})
        self.assertEqual(cs.version_at("E1", "C1", "2024-02-29").version, 1)

    def test_effective_dates_and_missing_contracts(self):
        cs = ContractService()
        obs = [Obligation("O1", 100, "point")]
        self.assert_code("E_NOT_FOUND", cs.version_at, "E1", "C1", "2024-01-01")
        cs.register("E1", "C1", "CUST-SYN-1", "USD", 500, obs, "2024-02-01")
        self.assert_code("E_NOT_FOUND", cs.version_at, "E1", "C1", "2024-01-31")
        self.assert_code("E_NOT_FOUND", cs.allocate, "E2", "C1", "2024-02-01")
        self.assert_code("E_VALIDATION", cs.amend, "E1", "C1", "2024-02-01", 600, obs)
        self.assert_code("E_NOT_FOUND", cs.amend, "E1", "C9", "2024-03-01", 600, obs)

    def test_invalid_inputs(self):
        cs = ContractService()
        self.assert_code("E_VALIDATION", cs.register, "E1", "C1", "K", "USD", 100, [], "2024-01-01")
        self.assert_code("E_VALIDATION", cs.register, "E1", "C1", "K", "USD", 100, [{"obligation_id": "O1", "ssp": 0, "method": "point"}], "2024-01-01")
        self.assert_code("E_VALIDATION", cs.register, "E1", "C1", "K", "USD", 100, [{"obligation_id": "O1", "ssp": 10, "method": "ratable"}], "2024-01-01")
        self.assert_code("E_VALIDATION", cs.register, "E1", "C1", "K", "USD", -1, [{"obligation_id": "O1", "ssp": 10, "method": "point"}], "2024-01-01")
        dup = [{"obligation_id": "O1", "ssp": 10, "method": "point"}, {"obligation_id": "O1", "ssp": 20, "method": "point"}]
        self.assert_code("E_VALIDATION", cs.register, "E1", "C1", "K", "USD", 100, dup, "2024-01-01")

    def test_obligation_objects_and_duplicate_registration(self):
        cs = ContractService()
        obs = [Obligation("O1", 300, "point"), Obligation("O2", 700, "progress")]
        cs.register("E1", "C1", "CUST-SYN-1", "USD", 1001, obs, "2024-01-01")
        self.assertEqual(cs.allocate("E1", "C1", "2024-06-30"), {"O1": 300, "O2": 701})
        self.assert_code("E_VERSION", cs.register, "E1", "C1", "CUST-SYN-1", "USD", 1001, obs, "2024-01-01")


class Case03Billing(Base):
    def test_cross_month_split_leap_year(self):
        bs = BillingService()
        inv = bs.issue_invoice("E1", "B1", "C1", "2024-01-30", "2024-03-02", 100, "2024-01-30")
        self.assertEqual(inv["lines"], [
            {"period": "2024-01", "days": 2, "amount": 200},
            {"period": "2024-02", "days": 29, "amount": 2900},
            {"period": "2024-03", "days": 2, "amount": 200},
        ])
        self.assertEqual(inv["total"], 3300)
        self.assertEqual(sum(ln["days"] for ln in inv["lines"]), 33)

    def test_invoice_idempotency_and_conflict(self):
        bs = BillingService()
        first = bs.issue_invoice("E1", "B1", "C1", "2024-01-01", "2024-01-31", 100, "2024-01-01")
        again = bs.issue_invoice("E1", "B1", "C1", "2024-01-01", "2024-01-31", 100, "2024-01-01")
        self.assertEqual(first, again)
        self.assert_code("E_DUPLICATE", bs.issue_invoice, "E1", "B1", "C1", "2024-01-01", "2024-01-31", 101, "2024-01-01")
        self.assert_code("E_NOT_FOUND", bs.get_invoice, "E2", "B1")

    def test_credit_allocation_and_netting(self):
        bs = BillingService()
        bs.issue_invoice("E1", "B1", "C1", "2024-01-30", "2024-03-02", 100, "2024-01-30")
        credit = bs.issue_credit("E1", "CR1", "B1", 1000, "2024-02-10")
        self.assertEqual(credit["lines"], [
            {"period": "2024-01", "amount": 60},
            {"period": "2024-02", "amount": 880},
            {"period": "2024-03", "amount": 60},
        ])
        self.assertEqual(sum(ln["amount"] for ln in credit["lines"]), 1000)
        self.assertEqual(bs.billing_by_period("E1", "C1"), {"2024-01": 140, "2024-02": 2020, "2024-03": 140})
        self.assertEqual(bs.billing_by_period("E1", "C1", "2024-02"), {"2024-01": 140, "2024-02": 2020})

    def test_credit_validation_idempotency(self):
        bs = BillingService()
        bs.issue_invoice("E1", "B1", "C1", "2024-01-01", "2024-01-31", 100, "2024-01-01")
        self.assert_code("E_VALIDATION", bs.issue_credit, "E1", "CR1", "B1", 3101, "2024-02-01")
        self.assert_code("E_VALIDATION", bs.issue_credit, "E1", "CR1", "B1", 0, "2024-02-01")
        self.assert_code("E_NOT_FOUND", bs.issue_credit, "E1", "CR1", "B404", 10, "2024-02-01")
        a = bs.issue_credit("E1", "CR1", "B1", 500, "2024-02-01")
        self.assertEqual(a, bs.issue_credit("E1", "CR1", "B1", 500, "2024-02-01"))
        self.assert_code("E_DUPLICATE", bs.issue_credit, "E1", "CR1", "B1", 600, "2024-02-01")

    def test_invalid_ranges(self):
        bs = BillingService()
        self.assert_code("E_VALIDATION", bs.issue_invoice, "E1", "B1", "C1", "2024-02-01", "2024-01-31", 100, "2024-01-31")
        self.assert_code("E_VALIDATION", bs.issue_invoice, "E1", "B1", "C1", "2024-01-01", "2024-01-31", 0, "2024-01-01")
        self.assert_code("E_VALIDATION", bs.issue_invoice, "E1", "B1", "C1", "2024-13-01", "2024-12-31", 100, "2024-01-01")


class Case04Recognition(Base):
    def _contract(self, cs):
        return cs.register("E1", "C4", "CUST-SYN-4", "USD", 12000,
                           [{"obligation_id": "P", "ssp": 4000, "method": "point"},
                            {"obligation_id": "R", "ssp": 8000, "method": "progress"}], "2024-01-01")

    def test_utc_period_boundaries(self):
        self.assertEqual(utc_period("2024-02-01T00:30:00+09:00"), "2024-01")
        self.assertEqual(utc_period("2024-01-31T23:59:59Z"), "2024-01")
        self.assertEqual(utc_period("2024-02-01T00:00:00-05:00"), "2024-02")
        self.assert_code("E_VALIDATION", utc_period, "2024-02-01T00:30:00")
        self.assert_code("E_VALIDATION", utc_period, "not-a-time")

    def test_delivery_timestamp_uses_utc_month(self):
        cs = ContractService()
        self._contract(cs)
        rs = RecognitionService(cs)
        jan = rs.recognize("E1", "C4", "2024-01", {
            "P": {"delivery_date": "2024-02-01T00:30:00+09:00"},
            "R": {"progress": 25},
        })
        self.assertEqual(jan["allocation"], {"P": 4000, "R": 8000})
        self.assertEqual(jan["entries"], {"P": 4000, "R": 2000})
        self.assertEqual(jan["net"], 6000)
        self.assertEqual(jan["cumulative"], {"P": 4000, "R": 2000})
        feb = rs.recognize("E1", "C4", "2024-02", {
            "P": {"delivery_date": "2024-02-01T00:30:00+09:00"},
            "R": {"progress": 70},
        })
        self.assertEqual(feb["entries"], {"P": 0, "R": 3600})
        self.assertEqual(feb["net"], 3600)
        self.assertEqual(feb["cumulative"], {"P": 4000, "R": 5600})

    def test_progress_reversal_and_half_up(self):
        cs = ContractService()
        cs.register("E1", "C5", "CUST-SYN-5", "USD", 1000,
                    [{"obligation_id": "O1", "ssp": 1000, "method": "progress"}], "2024-01-01")
        rs = RecognitionService(cs)
        jan = rs.recognize("E1", "C5", "2024-01", {"O1": {"progress": "33.35"}})
        self.assertEqual(jan["entries"], {"O1": 334})
        feb = rs.recognize("E1", "C5", "2024-02", {"O1": {"progress": 10}})
        self.assertEqual(feb["entries"], {"O1": -234})
        self.assertLess(feb["net"], 0)
        mar = rs.recognize("E1", "C5", "2024-03", {"O1": {"progress": 100}})
        self.assertEqual(mar["entries"], {"O1": 900})
        self.assertEqual(mar["cumulative"], {"O1": 1000})

    def test_point_not_delivered_and_period_order(self):
        cs = ContractService()
        cs.register("E1", "C6", "CUST-SYN-6", "USD", 500,
                    [{"obligation_id": "O1", "ssp": 500, "method": "point"}], "2024-01-01")
        rs = RecognitionService(cs)
        jan = rs.recognize("E1", "C6", "2024-01", {"O1": {"delivery_date": "2024-02-01T00:00:00Z"}})
        self.assertEqual(jan["entries"], {"O1": 0})
        again = rs.recognize("E1", "C6", "2024-01", {"O1": {"delivery_date": "2024-02-01T00:00:00Z"}})
        self.assertEqual(again, jan)
        self.assertEqual(len(rs.records("E1", "C6")), 1)
        self.assert_code("E_VERSION", rs.recognize, "E1", "C6", "2024-01", {"O1": {"delivery_date": "2024-01-01T00:00:00Z"}})
        feb = rs.recognize("E1", "C6", "2024-02", {"O1": {"delivery_date": "2024-02-01T00:00:00Z"}})
        self.assertEqual(feb["entries"], {"O1": 500})
        self.assert_code("E_VERSION", rs.recognize, "E1", "C6", "2024-01", {})

    def test_validation_and_locked_check(self):
        cs = ContractService()
        self._contract(cs)
        rs = RecognitionService(cs)
        self.assert_code("E_VALIDATION", rs.recognize, "E1", "C4", "2024-01", {"R": {"progress": 101}})
        self.assert_code("E_VALIDATION", rs.recognize, "E1", "C4", "2024-01", {"R": {"progress": -1}})
        self.assert_code("E_LOCKED", rs.recognize, "E1", "C4", "2024-01", {}, closed_check=lambda e, p: True)
        self.assert_code("E_NOT_FOUND", rs.recognize, "E2", "C4", "2024-01", {})


class Case05Deferred(Base):
    def test_rollforward_identity(self):
        out = rollforward(1000, 3300, 2400, 50)
        self.assertEqual(out["end"], 1950)
        self.assertTrue(out["balanced"])
        self.assertEqual((out["begin"], out["billed"], out["recognized"], out["fx_adjustment"]), (1000, 3300, 2400, 50))

    def test_negative_and_invalid(self):
        self.assert_code("E_NEGATIVE_DEFERRED", rollforward, 0, 100, 101, 0)
        self.assertEqual(rollforward(0, 100, 100, 0)["end"], 0)
        self.assertEqual(rollforward(500, 100, 200, 25)["end"], 425)
        self.assert_code("E_VALIDATION", rollforward, 0.0, 100, 50, 0)
        self.assert_code("E_VALIDATION", rollforward, 0, True, 0, 0)

    def test_facade_rollforward_uses_period_movements(self):
        ledger = KelpLedger()
        ledger.register_contract("E1", "C1", "CUST-SYN-1", "USD", 2000,
                                 [{"obligation_id": "O1", "ssp": 1000, "method": "progress"}], "2024-01-01")
        ledger.issue_invoice("E1", "B1", "C1", "2024-01-01", "2024-01-31", 100, "2024-01-01")
        ledger.issue_invoice("E1", "B2", "C1", "2024-02-01", "2024-02-29", 100, "2024-02-01")
        ledger.recognize("E1", "C1", "2024-01", {"O1": {"progress": 50}})
        jan = ledger.deferred_rollforward("E1", "C1", "2024-01")
        self.assertEqual((jan["billed"], jan["recognized"], jan["end"]), (3100, 1000, 2100))
        ledger.recognize("E1", "C1", "2024-02", {"O1": {"progress": 100}})
        feb = ledger.deferred_rollforward("E1", "C1", "2024-02", opening=jan["end"])
        self.assertEqual((feb["billed"], feb["recognized"], feb["end"]), (2900, 1000, 4000))
        self.assertTrue(feb["balanced"])

    def test_rollforward_rejects_missing_recognized_negative(self):
        self.assert_code("E_NEGATIVE_DEFERRED", rollforward, 100, 0, 200, 0)
        self.assertEqual(rollforward(100, 0, 100, 0)["end"], 0)


class Case06Variable(Base):
    def test_approved_range(self):
        vc = VariableConsideration()
        vc.set_range("A", 500, 1500)
        self.assertEqual(vc.estimate("A", 1000), 1000)
        self.assertEqual(vc.estimate("A", 500), 500)
        self.assertEqual(vc.estimate("A", 1500), 1500)
        self.assert_code("E_LIMIT", vc.estimate, "A", 499)
        self.assert_code("E_LIMIT", vc.estimate, "A", 1501)
        self.assert_code("E_NOT_FOUND", vc.estimate, "Z", 10)

    def test_retrospective_catch_up(self):
        vc = VariableConsideration()
        vc.set_range("A", 500, 2000)
        out = vc.revise("A", 1000, 1600, "retrospective", 3)
        self.assertEqual(out["mode"], "retrospective")
        self.assertEqual(out["catch_up"], 600)
        self.assertEqual(out["schedule"], [600, 0, 0])
        self.assertEqual(out["total"], 600)

    def test_prospective_schedule_and_residual(self):
        vc = VariableConsideration()
        vc.set_range("A", 500, 2000)
        up = vc.revise("A", 1000, 1700, "prospective", 3)
        self.assertEqual(up["catch_up"], 0)
        self.assertEqual(up["schedule"], [233, 233, 234])
        self.assertEqual(sum(up["schedule"]), 700)
        down = vc.revise("A", 1200, 1000, "prospective", 3)
        self.assertEqual(down["schedule"], [-67, -67, -66])
        self.assertEqual(sum(down["schedule"]), -200)

    def test_revision_validation(self):
        vc = VariableConsideration()
        vc.set_range("A", 500, 1500)
        self.assert_code("E_LIMIT", vc.revise, "A", 1000, 1600, "prospective", 3)
        self.assert_code("E_VALIDATION", vc.revise, "A", 1000, 1200, "cumulative", 3)
        self.assert_code("E_VALIDATION", vc.revise, "A", 1000, 1200, "prospective", 0)
        self.assert_code("E_NOT_FOUND", vc.revise, "Z", 1000, 1200, "prospective", 2)

    def test_range_validation_and_facade(self):
        vc = VariableConsideration()
        self.assert_code("E_VALIDATION", vc.set_range, "A", -1, 10)
        self.assert_code("E_VALIDATION", vc.set_range, "A", 20, 10)
        ledger = KelpLedger()
        ledger.set_variable_range("R1", 0, 1000)
        self.assertEqual(ledger.estimate_variable("R1", 800), 800)
        out = ledger.revise_variable("R1", 800, 900, "retrospective", 2)
        self.assertEqual(out["schedule"], [100, 0])


class Case07Intercompany(Base):
    def test_fx_conversion_half_up(self):
        self.assertEqual(convert(101, 1085000), 110)
        self.assertEqual(convert(1, 500000), 1)
        self.assertEqual(convert(-1, 500000), -1)
        self.assertEqual(convert(100000, 1000000), 100000)
        self.assert_code("E_VALIDATION", convert, 100, 0)
        self.assert_code("E_VALIDATION", convert, 100, -1)

    def test_fx_settlement_gain_loss(self):
        gain = fx_settlement(100000, 1085000, 110000)
        self.assertEqual((gain["converted"], gain["fx_diff"], gain["kind"]), (108500, 1500, "gain"))
        loss = fx_settlement(100000, 1085000, 107000)
        self.assertEqual((loss["fx_diff"], loss["kind"]), (-1500, "loss"))
        none = fx_settlement(100000, 1085000, 108500)
        self.assertEqual((none["fx_diff"], none["kind"]), (0, "none"))

    def test_intercompany_elimination_matched(self):
        entries = [
            {"entity_id": "E1", "counterparty_id": "E2", "account": "revenue", "amount_minor": 100000, "rate_micro": 1085000, "intercompany": True},
            {"entity_id": "E2", "counterparty_id": "E1", "account": "expense", "amount_minor": 108500, "rate_micro": 1000000, "intercompany": True},
            {"entity_id": "E3", "counterparty_id": "E1", "account": "consulting", "amount_minor": 5000, "rate_micro": 1000000, "intercompany": False},
        ]
        out = eliminate(entries)
        self.assertEqual(len(out["pairs"]), 1)
        pair = out["pairs"][0]
        self.assertEqual(pair["pair"], "E1|E2")
        self.assertEqual(pair["total"], 108500)
        self.assertEqual(pair["directions"], {"E1": 108500, "E2": 108500})
        self.assertTrue(pair["matched"])
        self.assertEqual(out["eliminations"], [
            {"entity_id": "E1", "counterparty_id": "E2", "account": "revenue", "amount": -108500},
            {"entity_id": "E2", "counterparty_id": "E1", "account": "expense", "amount": -108500},
        ])
        self.assertEqual(out["eliminated_total"], 217000)
        self.assertEqual(out["external_retained"], [{"entity_id": "E3", "counterparty_id": "E1", "account": "consulting", "amount": 5000}])

    def test_intercompany_mismatch_raises(self):
        entries = [
            {"entity_id": "E1", "counterparty_id": "E2", "account": "revenue", "amount_minor": 100000, "rate_micro": 1085000, "intercompany": True},
            {"entity_id": "E2", "counterparty_id": "E1", "account": "expense", "amount_minor": 100000, "rate_micro": 1000000, "intercompany": True},
        ]
        self.assert_code("E_RECON", eliminate, entries)
        one_sided = entries[:1]
        self.assert_code("E_RECON", eliminate, one_sided)

    def test_self_trade_and_validation(self):
        entries = [{"entity_id": "E1", "counterparty_id": "E1", "account": "revenue", "amount_minor": 100, "rate_micro": 1000000, "intercompany": True}]
        self.assert_code("E_VALIDATION", eliminate, entries)
        bad_rate = [{"entity_id": "E1", "counterparty_id": "E2", "account": "revenue", "amount_minor": 100, "rate_micro": 0, "intercompany": True}]
        self.assert_code("E_VALIDATION", eliminate, bad_rate)


class Case08Close(Base):
    def _ledger(self):
        ledger = KelpLedger()
        ledger.add_entity("E1")
        ledger.add_entity("E2")
        ledger.add_principal(self.p("maker", "E1", "maker"))
        ledger.add_principal(self.p("reviewer", "E1", "reviewer"))
        ledger.add_principal(self.p("poster", "E1", "poster"))
        ledger.add_principal(self.p("closer", "E1", "closer"))
        ledger.add_principal(self.p("boss2", "E2", "closer", "poster"))
        return ledger

    def _posted_jan(self, ledger):
        entry = ledger.create_entry("maker", "E1", "2024-01", self.lines("rent", "payable", 500), "rent")
        ledger.review_entry("reviewer", entry["entry_id"])
        return ledger.post_entry("poster", entry["entry_id"])

    def test_lock_permissions_and_duplicate(self):
        ledger = self._ledger()
        self._posted_jan(ledger)
        locked = ledger.lock_period("closer", "E1", "2024-01")
        self.assertTrue(locked["locked"])
        self.assertEqual(locked["locked_by"], "closer")
        self.assert_code("E_VERSION", ledger.lock_period, "closer", "E1", "2024-01")
        self.assert_code("E_FORBIDDEN", ledger.lock_period, "maker", "E1", "2024-02")
        self.assert_code("E_NOT_FOUND", ledger.lock_period, "boss2", "E1", "2024-02")
        self.assert_code("E_LOCKED", ledger.close.assert_open, "E1", "2024-01")

    def test_locked_period_blocks_new_entries_and_post(self):
        ledger = self._ledger()
        self._posted_jan(ledger)
        pending = ledger.create_entry("maker", "E1", "2024-01", self.lines("rent", "payable", 50), "draft")
        ledger.review_entry("reviewer", pending["entry_id"])
        ledger.lock_period("closer", "E1", "2024-01")
        self.assert_code("E_LOCKED", ledger.create_entry, "maker", "E1", "2024-01", self.lines())
        self.assert_code("E_LOCKED", ledger.post_entry, "poster", pending["entry_id"])

    def test_late_adjustment_books_in_open_period_with_audit(self):
        ledger = self._ledger()
        base = self._posted_jan(ledger)
        ledger.lock_period("closer", "E1", "2024-01")
        adj = ledger.late_adjustment("poster", "E1", "2024-01", "2024-02", self.lines("expense_adj", "payable", 100), "late invoice", base["entry_id"])
        self.assertEqual(adj["adjustment_id"], "ADJ-0001")
        self.assertEqual(adj["booked_period"], "2024-02")
        self.assertEqual(adj["locked_period"], "2024-01")
        self.assertEqual(adj["reverses"], base["entry_id"])
        self.assertTrue(adj["balanced"])
        tb = ledger.trial_balance("E1", "2024-02")
        self.assertTrue(tb["balanced"])
        self.assertEqual((tb["total_debit"], tb["total_credit"]), (600, 600))
        self.assertEqual(tb["accounts"]["rent"], {"debit": 500, "credit": 0, "net": 500})
        self.assertEqual(tb["accounts"]["expense_adj"], {"debit": 100, "credit": 0, "net": 100})
        self.assertEqual(tb["accounts"]["payable"], {"debit": 0, "credit": 600, "net": -600})
        before = ledger.trial_balance("E1", "2024-01")
        self.assertEqual((before["total_debit"], before["total_credit"]), (500, 500))
        second = ledger.late_adjustment("poster", "E1", "2024-01", "2024-02", self.lines("expense_adj", "payable", 25))
        self.assertEqual(second["adjustment_id"], "ADJ-0002")
        self.assertEqual(ledger.trial_balance("E1", "2024-02")["total_debit"], 625)

    def test_adjustment_validation(self):
        ledger = self._ledger()
        self._posted_jan(ledger)
        self.assert_code("E_VALIDATION", ledger.late_adjustment, "poster", "E1", "2024-01", "2024-02", self.lines())
        ledger.lock_period("closer", "E1", "2024-01")
        unbalanced = [{"account": "expense_adj", "debit": 100}, {"account": "payable", "credit": 99}]
        self.assert_code("E_VALIDATION", ledger.late_adjustment, "poster", "E1", "2024-01", "2024-02", unbalanced)
        self.assert_code("E_VALIDATION", ledger.late_adjustment, "poster", "E1", "2024-01", "2024-01", self.lines())
        self.assert_code("E_FORBIDDEN", ledger.late_adjustment, "maker", "E1", "2024-01", "2024-02", self.lines())
        self.assert_code("E_NOT_FOUND", ledger.late_adjustment, "boss2", "E1", "2024-01", "2024-02", self.lines())
        ledger.lock_period("closer", "E1", "2024-02")
        self.assert_code("E_LOCKED", ledger.late_adjustment, "poster", "E1", "2024-01", "2024-02", self.lines())

    def test_close_service_trial_balance_empty(self):
        wf = JournalWorkflow()
        cs = CloseService(wf)
        tb = cs.trial_balance("E1", "2024-01")
        self.assertTrue(tb["balanced"])
        self.assertEqual((tb["total_debit"], tb["total_credit"]), (0, 0))


class Case09Outbox(Base):
    def test_outbox_visibility_commit_and_rollback(self):
        ob = Outbox()
        ev = ob.stage("tx1", "contract.created", "C1", {"price": 100})
        self.assertEqual(ev["event_id"], "evt-0001")
        self.assertEqual(ob.pending(), [])
        self.assertEqual(ob.rollback("tx1"), 1)
        self.assertEqual(ob.pending(), [])
        self.assert_code("E_NOT_FOUND", ob.commit, "tx1")
        self.assert_code("E_NOT_FOUND", ob.rollback, "tx1")
        ob.stage("tx2", "contract.created", "C1", {"price": 100})
        committed = ob.commit("tx2")
        self.assertEqual(len(committed), 1)
        self.assertEqual(len(ob.pending()), 1)
        self.assert_code("E_NOT_FOUND", ob.mark_relayed, "evt-9999")

    def test_relay_crash_publishes_duplicate_id(self):
        ob = Outbox()
        broker = Broker()
        ob.stage("tx1", "contract.created", "C1", {"price": 100}, event_id="evt-A")
        ob.commit("tx1")
        with self.assertRaises(RelayCrash):
            relay(ob, broker, crash_after=1)
        self.assertEqual([e["event_id"] for e in ob.pending()], ["evt-A"])
        delivered = broker.deliver("kelpl.ledger", "audit")
        self.assertEqual(len(delivered), 1)
        self.assertEqual(delivered[0]["seq"], 1)
        self.assertEqual(relay(ob, broker), 1)
        self.assertEqual(ob.pending(), [])
        delivered = broker.deliver("kelpl.ledger", "audit")
        self.assertEqual(len(delivered), 2)
        self.assertEqual([m["event"]["event_id"] for m in delivered], ["evt-A", "evt-A"])

    def test_consumer_is_idempotent_across_redelivery(self):
        ob = Outbox()
        broker = Broker()
        ob.stage("tx1", "invoice.issued", "B1", {"amount": 100}, event_id="evt-A")
        ob.commit("tx1")
        with self.assertRaises(RelayCrash):
            relay(ob, broker, crash_after=1)
        relay(ob, broker)
        effects = []
        consumer = Consumer(broker, "kelpl.ledger", "revenue-poster", lambda ev: effects.append(ev["payload"]))
        self.assertEqual(consumer.run_once(), 1)
        self.assertEqual(len(effects), 1)
        self.assertEqual(consumer.run_once(), 0)
        self.assertEqual(len(effects), 1)
        self.assertEqual(broker.deliver("kelpl.ledger", "revenue-poster"), [])
        self.assertEqual(consumer.calls, ["evt-A"])

    def test_duplicate_stage_and_failed_handler(self):
        ob = Outbox()
        broker = Broker()
        ob.stage("tx1", "x", "A", {}, event_id="evt-A")
        ob.commit("tx1")
        self.assert_code("E_DUPLICATE", ob.stage, "tx2", "x", "B", {}, "evt-A")
        self.assert_code("E_NOT_FOUND", ob.commit, "tx2")
        relay(ob, broker)
        failing = Consumer(broker, "kelpl.ledger", "ledger", lambda ev: (_ for _ in ()).throw(ValueError("boom")))
        with self.assertRaises(ValueError):
            failing.run_once()
        self.assertEqual(len(broker.deliver("kelpl.ledger", "ledger")), 1)
        effects = []
        good = Consumer(broker, "kelpl.ledger", "ledger", lambda ev: effects.append(ev["event_id"]))
        self.assertEqual(good.run_once(), 1)
        self.assertEqual(effects, ["evt-A"])
        self.assertEqual(broker.deliver("kelpl.ledger", "ledger"), [])

    def test_new_consumer_skips_duplicate_event_ids(self):
        broker = Broker()
        broker.publish("s", {"event_id": "evt-X", "payload": 1})
        broker.publish("s", {"event_id": "evt-X", "payload": 1})
        effects = []
        consumer = Consumer(broker, "s", "c1", lambda ev: effects.append(ev["payload"]))
        self.assertEqual(consumer.run_once(), 1)
        self.assertEqual(effects, [1])
        self.assertEqual(broker.deliver("s", "c1"), [])


class Case10Migration(Base):
    def test_parse_legacy_amount(self):
        self.assertEqual(parse_legacy_amount("1,234.50"), 123450)
        self.assertEqual(parse_legacy_amount(" 900.5 "), 90050)
        self.assertEqual(parse_legacy_amount("1.005"), 101)
        self.assertEqual(parse_legacy_amount("0.004"), 0)
        self.assertEqual(parse_legacy_amount("-12.345"), -1235)
        self.assertEqual(parse_legacy_amount("1\u00a0234.50"), 123450)
        self.assert_code("E_VALIDATION", parse_legacy_amount, "abc")
        self.assert_code("E_VALIDATION", parse_legacy_amount, None)
        self.assert_code("E_VALIDATION", parse_legacy_amount, True)

    def row(self, bill_id, entity="E1", amount="100.00", period="2024-01", batch="b1", status="posted", contract="C1"):
        return {"bill_id": bill_id, "entity": entity, "contract_id": contract, "period": period,
                "amount_nvarchar": amount, "currency": "USD", "batch": batch, "status": status}

    def test_dedupe_identical_and_conflict(self):
        rows = [
            self.row("B1", entity=" E1 ", amount="1,234.50"),
            self.row("B1", entity="E1", amount="1234.5"),
            self.row("B2", amount="100.00"),
            self.row("B2", amount="200.00"),
        ]
        out = dedupe_bills(rows)
        self.assertEqual(len(out["bills"]), 2)
        self.assertEqual(out["identical_duplicates"], 1)
        self.assertEqual(len(out["conflicts"]), 1)
        self.assertEqual(out["conflicts"][0]["bill_id"], "B2")
        self.assertEqual(out["bills"][0]["entity"], "E1")

    def test_migrate_quarantine_and_approve(self):
        legacy = {
            "bills": [
                self.row("B1", amount="1,000.00"),
                self.row("B2", amount="200.50"),
                self.row("B3", amount="300.00", period="2024-02", batch="inflight-x"),
                self.row("B4", amount="999.00", status="pending"),
            ],
            "inflight_batches": [" inflight-x "],
            "trial_balances": {" E1 | 2024-01 ": {"receivable_debit": 120050, "revenue_credit": 120050}},
        }
        out = migrate(legacy)
        self.assertEqual(out["inflight_batches"], ["inflight-x"])
        self.assertEqual(out["loaded"]["E1|2024-01"]["count"], 2)
        self.assertEqual(out["loaded"]["E1|2024-01"]["total_minor"], 120050)
        self.assertEqual(out["quarantine_count"], 2)
        reasons = sorted(q["reason"] for q in out["quarantined"])
        self.assertEqual(reasons, ["inflight_batch", "status_pending"])
        self.assertEqual(out["mismatch_count"], 0)
        self.assertEqual(out["cutover_state"], "approved")
        self.assertEqual(out["legacy_mode"], "read_only")
        self.assertEqual(out["reconciliation"][0]["status"], "match")

    def test_migrate_conflict_and_mismatch_refused(self):
        conflicting = {
            "bills": [
                self.row("B1", amount="100.00"),
                self.row("B2", amount="200.00"),
                self.row("B2", amount="250.00"),
            ],
            "trial_balances": {"E1|2024-01": {"receivable_debit": 30000, "revenue_credit": 30000}},
        }
        out = migrate(conflicting)
        self.assertEqual(len(out["conflicts"]), 1)
        self.assertEqual(out["mismatch_count"], 0)
        self.assertEqual(out["cutover_state"], "refused")
        mismatched = {
            "bills": [self.row("B1", amount="100.00")],
            "trial_balances": {"E1|2024-01": {"receivable_debit": 99999, "revenue_credit": 10000}},
        }
        out2 = migrate(mismatched)
        self.assertEqual(out2["mismatch_count"], 1)
        self.assertEqual(out2["cutover_state"], "refused")
        self.assertEqual(out2["reconciliation"][0]["status"], "mismatch")
        missing_side = {"bills": [self.row("B1", amount="100.00")], "trial_balances": {}}
        out3 = migrate(missing_side)
        self.assertEqual(out3["cutover_state"], "refused")
        self.assertEqual(out3["mismatch_count"], 1)

    def test_legacy_write_always_read_only(self):
        for mode in ("read_only", "read_write", "admin"):
            with self.assertRaises(KelpError) as ctx:
                legacy_write(mode)
            self.assertEqual(ctx.exception.code, "E_LEGACY_READ_ONLY")
            self.assertEqual(ctx.exception.http, 403)
        svc = MigrationService()
        self.assert_code("E_LEGACY_READ_ONLY", svc.legacy_write)
        self.assertEqual(svc.parse_amount("1,000.00"), 100000)
        self.assertEqual(svc.migrate({"bills": [], "trial_balances": {}})["cutover_state"], "approved")

    def test_facade_migration_passthrough(self):
        ledger = KelpLedger()
        legacy = {"bills": [self.row("B1", amount="100.00")],
                  "trial_balances": {"E1|2024-01": {"receivable_debit": 10000, "revenue_credit": 10000}}}
        out = ledger.migrate_legacy(legacy, dry_run=True)
        self.assertTrue(out["dry_run"])
        self.assertEqual(out["cutover_state"], "approved")


if __name__ == "__main__":
    unittest.main()
