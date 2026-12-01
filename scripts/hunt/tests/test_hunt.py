"""Tests for scripts/hunt/hunt.py. Fixtures are fake listings; nothing touches Notion.

Run: python3 -m unittest discover -s scripts/hunt/tests
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import hunt  # noqa: E402


def rj(path):
    with open(path) as f:
        return json.load(f)


def wj(obj, path):
    with open(path, "w") as f:
        json.dump(obj, f)

FIX = os.path.join(HERE, "fixtures")
CFG_PATH = os.path.join(FIX, "config.json")
CFG = rj(CFG_PATH)
TRACKER = rj(os.path.join(FIX, "tracker.json"))

OPEN_POSTING = "Summer 2027 internship in New York, NY. Open to undergraduate students pursuing a bachelor's degree. Applications are open."
SILENT_POSTING = "Summer 2027 internship in New York, NY. Join our team and build great things."


def candidates():
    simp = hunt.extract_simplify(open(os.path.join(FIX, "simplify.md"), encoding="utf-8").read())
    dc = hunt.extract_dc(rj(os.path.join(FIX, "dc_issue.json")))
    return simp, dc


def verified(c, posting=OPEN_POSTING, opened="open"):
    """What the skill records after reading the employer posting."""
    elig = hunt.classify(posting, CFG)
    return {**c, "verified": True, "term": elig["term"], "eligibility": elig,
            "location": {"status": hunt.location_status(posting, CFG["locations"], freeform=True)},
            "open": {"status": opened}, "focus": c.get("focus") or ["swe"],
            "summary": f"{c['company']} {c['title']}"}


class Run:
    """A temporary ledger plus CLI helpers, so retries can be simulated."""

    def __init__(self):
        self.dir = tempfile.mkdtemp()
        self.ledger = os.path.join(self.dir, "ledger.json")

    def cli(self, *args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            hunt.main(["--config", CFG_PATH, "--ledger", self.ledger, *args])
        return buf.getvalue()

    def plan(self, vs, tracker, save_only=False, run_id="r1"):
        vp = os.path.join(self.dir, f"verified-{run_id}.json")
        tp = os.path.join(self.dir, f"tracker-{run_id}.json")
        pp = os.path.join(self.dir, f"plan-{run_id}.json")
        wj(vs, vp)
        wj(tracker, tp)
        args = ["plan", "--verified", vp, "--tracker", tp, "--run-id", run_id, "--out", pp]
        if save_only:
            args.append("--save-only")
        self.cli(*args)
        self.tp = tp
        return pp, rj(pp)

    def save(self, pp, plan, page_ids):
        """Do what the skill does for each create: ledger creating, Notion create, ledger created."""
        for e, pid in zip([x for x in plan["entries"] if x["action"] == "create"], page_ids):
            self.cli("ledger", "creating", e["job_key"], "--plan", pp)
            if pid:
                self.cli("ledger", "created", e["job_key"], pid, "--plan", pp)

    def report(self, pp, tracker=None):
        rp = pp.replace("plan-", "results-")
        args = ["report", "--plan", pp, "--out", rp]
        if tracker is not None:
            tp = pp.replace("plan-", "tracker2-")
            wj(tracker, tp)
            args += ["--tracker", tp]
        out = self.cli(*args)
        return rj(rp), out


class Extraction(unittest.TestCase):
    def test_simplify_rows_and_flags(self):
        simp, _ = candidates()
        names = [(c["company"], c["title"]) for c in simp]
        self.assertIn(("Acme Health", "Software Engineer Intern, Platform"), names)  # ↳ keeps the company
        closed = next(c for c in simp if c["company"] == "Closed Co")
        self.assertIn("closed", closed["flags"])
        self.assertIsNone(closed["apply_url"])
        self.assertIn("advanced_degree", next(c for c in simp if c["company"] == "Grad Lab")["flags"])
        self.assertEqual(next(c for c in simp if c["company"] == "Beta Bio")["section"], "data")

    def test_dc_company_from_link_or_heading(self):
        _, dc = candidates()
        self.assertEqual([c["company"] for c in dc][:3], ["Coinbase", "Strava", "Strava"])

    def test_prefilter(self):
        simp, dc = candidates()
        res = hunt.prefilter(simp + dc, CFG)
        kept = {(c["company"], c["title"]) for c in res["kept"]}
        dropped = {c["company"]: c["drop_reasons"] for c in res["dropped"]}
        for name in ("Closed Co", "Grad Lab", "London Co", "Scout AI", "Cisco"):
            self.assertIn(name, dropped)
        self.assertIn(("Beta Bio", "Data Science Intern"), kept)
        self.assertIn(("Coinbase", "Security Engineer Intern"), kept)


class Canon(unittest.TestCase):
    def test_workday_variants_match(self):
        a = hunt.canon("https://acmehealth.wd1.myworkdayjobs.com/en-US/Careers/job/New-York/Software-Engineer-Intern---Summer-2027_R-4242/apply/autofillWithResume?utm_source=chatgpt.com")
        b = hunt.canon("https://acmehealth.wd1.myworkdayjobs.com/Careers/job/New-York/Software-Engineer-Intern---Summer-2027_R-4242?utm_source=Simplify")
        self.assertEqual(a["canonical"], b["canonical"])
        self.assertEqual(a["req_id"], "R-4242")

    def test_greenhouse_custom_domain_matches_board(self):
        a = hunt.canon("https://www.coinbase.com/careers/positions/8415869?gh_jid=8415869&utm_source=Simplify")
        b = hunt.canon("https://job-boards.greenhouse.io/coinbase/jobs/8415869?utm_source=zero2sudo")
        self.assertTrue(set(a["keys"]) & set(b["keys"]))


class Dedupe(unittest.TestCase):
    def setUp(self):
        simp, dc = candidates()
        self.cands = hunt.prefilter(simp + dc, CFG)["kept"]
        self.merged = hunt.dedupe(self.cands, TRACKER, {"jobs": {}, "dc_issues": {}})

    def test_duplicate_links_from_two_sources_merge(self):
        coin = [c for c in self.merged if c["company"] == "Coinbase"]
        self.assertEqual(len(coin), 1)
        self.assertEqual({s["name"] for s in coin[0]["sources"]}, {"Simplify Summer 2027", "Direct Consideration #fixture"})

    def test_separate_requisitions_same_title_stay_separate(self):
        strava = [c for c in self.merged if c["company"] == "Strava"]
        self.assertEqual(len(strava), 2)
        self.assertEqual(len({c["req_id"] for c in strava}), 2)

    def test_manual_row_is_matched_as_manual(self):
        acme = next(c for c in self.merged if c["title"] == "Software Engineer Intern" and c["company"] == "Acme Health")
        self.assertEqual(acme["match"]["origin"], "manual")
        self.assertEqual(acme["match"]["via"], "req")
        platform = next(c for c in self.merged if c["title"].endswith("Platform"))
        self.assertEqual(platform["match"]["kind"], "none")  # different requisition at the same company


class Eligibility(unittest.TestCase):
    def test_cases(self):
        c = lambda t: hunt.classify(t, CFG)
        self.assertEqual((c(OPEN_POSTING)["status"], c(OPEN_POSTING)["kyra_ok"]), ("open", True))
        self.assertEqual(c(SILENT_POSTING)["status"], "missing")
        r = c("Must have an expected graduation date between December 2027 and June 2028.")
        self.assertEqual((r["status"], r["kyra_ok"]), ("restricted", False))
        self.assertTrue(c("Open to rising juniors and seniors.")["kyra_ok"])
        self.assertFalse(c("This role is for rising seniors only.")["kyra_ok"])
        self.assertFalse(c("We are hiring PhD students in machine learning.")["kyra_ok"])
        self.assertEqual(c("Candidates pursuing a Bachelor's or Master's degree in CS.")["status"], "open")
        self.assertTrue(c("You will graduate by June 2029 or later.")["kyra_ok"])
        self.assertEqual(c("Fall 2027 co-op, 6 months.")["term"]["status"], "mismatch")
        self.assertEqual(c(OPEN_POSTING)["term"]["status"], "match")

    def test_amazon_wording(self):
        amazon = ("Start dates include: 1. Winter (Starts January/February 2027) 2. Summer (Starts May/June 2027). "
                  "Currently working towards a Bachelor\u2019s or Master\u2019s Degree in Computer Science, with an expected "
                  "conferral date between October 2027 \u2013 December 2030.")
        r = hunt.classify(amazon, CFG)
        self.assertEqual((r["status"], r["kyra_ok"], r["term"]["status"]), ("restricted", True, "match"))
        narrow = hunt.classify("Expected conferral date between December 2027 and June 2028.", CFG)
        self.assertFalse(narrow["kyra_ok"])


class PlanAndReport(unittest.TestCase):
    def setUp(self):
        simp, dc = candidates()
        kept = hunt.prefilter(simp + dc, CFG)["kept"]
        self.by = {(c["company"], c["title"]): c for c in kept}

    def test_manual_row_never_hands_off(self):
        run = Run()
        acme = verified(self.by[("Acme Health", "Software Engineer Intern")])
        pp, plan = run.plan([acme], TRACKER)
        e = plan["entries"][0]
        self.assertEqual((e["decision"], e["action"]), ("qualified", "none"))
        res, _ = run.report(pp, TRACKER)
        self.assertEqual(res["handoffs"], [])
        self.assertEqual(res["already_tracked"][0]["notion_page_id"], "11111111-1111-4111-1111-1111111111aa")

    def test_uncertain_eligibility_is_saved_for_review_without_handoff(self):
        run = Run()
        beta = verified(self.by[("Beta Bio", "Data Science Intern")], posting=SILENT_POSTING)
        pp, plan = run.plan([beta], TRACKER)
        e = plan["entries"][0]
        self.assertEqual((e["decision"], e["action"]), ("review", "create"))
        self.assertIn("eligibility not stated", e["reasons"])
        run.save(pp, plan, ["33333333333343333333333333333333"])
        res, _ = run.report(pp)
        self.assertEqual(res["handoffs"], [])
        self.assertEqual(len(res["review"]), 1)

    def test_qualified_new_row_hands_off_once_with_page_id(self):
        run = Run()
        coin = verified(self.by[("Coinbase", "Security Engineer Intern")])
        pp, plan = run.plan([coin], TRACKER)
        run.save(pp, plan, ["44444444444444444444444444444444"])
        res, out = run.report(pp)
        self.assertEqual(len(res["handoffs"]), 1)
        h = res["handoffs"][0]
        self.assertEqual(h["notion_page_id"], "44444444-4444-4444-4444-444444444444")
        self.assertEqual(h["job_id"], "coinbase:8415869")
        self.assertIn("eligibility open", h["reason"])
        self.assertIn('"handoffs"', out)

    def test_save_only_saves_but_returns_no_handoffs_now_or_later(self):
        run = Run()
        coin = verified(self.by[("Coinbase", "Security Engineer Intern")])
        pp, plan = run.plan([coin], TRACKER, save_only=True, run_id="s1")
        self.assertEqual(plan["entries"][0]["action"], "create")
        run.save(pp, plan, ["55555555555555555555555555555555"])
        res, _ = run.report(pp)
        self.assertEqual((res["mode"], res["handoffs"], res["counts"]["qualified_saved"]), ("save-only", [], 1))
        # A later normal run rediscovers the row: reuse it, still no handoff.
        row = {"url": "https://app.notion.com/55555555555555555555555555555555", "Name": "Coinbase Security Engineer Intern",
               "Link": "https://www.coinbase.com/careers/positions/8415869?gh_jid=8415869", "Status": "Inbox", "Stage": None, "applied": None}
        pp2, plan2 = run.plan([coin], TRACKER + [row], run_id="n2")
        self.assertEqual(plan2["entries"][0]["action"], "reuse")
        res2, _ = run.report(pp2, TRACKER + [row])
        self.assertEqual(res2["handoffs"], [])

    def test_retry_after_save_keeps_handoff_without_duplicate_row(self):
        run = Run()
        coin = verified(self.by[("Coinbase", "Security Engineer Intern")])
        pp, plan = run.plan([coin], TRACKER, run_id="a")
        run.save(pp, plan, ["66666666666666666666666666666666"])
        # The run stops here, before any output. Retry with a fresh tracker snapshot.
        row = {"url": "https://app.notion.com/66666666666666666666666666666666", "Name": "Coinbase Security Engineer Intern",
               "Link": "https://www.coinbase.com/careers/positions/8415869?gh_jid=8415869", "Status": "Inbox", "Stage": None, "applied": None}
        pp2, plan2 = run.plan([coin], TRACKER + [row], run_id="b")
        self.assertEqual([e["action"] for e in plan2["entries"]], ["reuse"])
        res, _ = run.report(pp2, TRACKER + [row])
        self.assertEqual([h["notion_page_id"] for h in res["handoffs"]], ["66666666-6666-6666-6666-666666666666"])

    def test_retry_when_stop_came_between_notion_create_and_ledger(self):
        run = Run()
        coin = verified(self.by[("Coinbase", "Security Engineer Intern")])
        pp, plan = run.plan([coin], TRACKER, run_id="c")
        run.save(pp, plan, [None])  # ledger says creating; the Notion row exists but its ID was never recorded
        row = {"url": "https://app.notion.com/77777777777777777777777777777777", "Name": "Coinbase Security Engineer Intern",
               "Link": "https://www.coinbase.com/careers/positions/8415869?gh_jid=8415869", "Status": "Inbox", "Stage": None, "applied": None}
        pp2, plan2 = run.plan([coin], TRACKER + [row], run_id="d")
        e = plan2["entries"][0]
        self.assertEqual((e["action"], e["match"]["origin"]), ("reuse", "hunt"))
        res, _ = run.report(pp2, TRACKER + [row])
        self.assertEqual([h["notion_page_id"] for h in res["handoffs"]], ["77777777-7777-7777-7777-777777777777"])

    def test_rediscovered_hunt_row_reuses_saved_decision_without_reverifying(self):
        run = Run()
        coin = verified(self.by[("Coinbase", "Security Engineer Intern")])
        pp, plan = run.plan([coin], TRACKER, run_id="g")
        run.save(pp, plan, ["99999999999999999999999999999999"])
        unverified = {k: v for k, v in coin.items() if k not in ("verified", "term", "eligibility", "location", "open")}
        row = {"url": "https://app.notion.com/99999999999999999999999999999999", "Name": "Coinbase Security Engineer Intern",
               "Link": "https://www.coinbase.com/careers/positions/8415869?gh_jid=8415869", "Status": "Inbox", "Stage": None, "applied": None}
        pp2, plan2 = run.plan([unverified], TRACKER + [row], run_id="h")
        self.assertEqual((plan2["entries"][0]["decision"], plan2["entries"][0]["action"]), ("qualified", "reuse"))
        res, _ = run.report(pp2, TRACKER + [row])
        self.assertEqual(len(res["handoffs"]), 1)

    def test_question_implying_earlier_graduation_sends_to_review(self):
        run = Run()
        coin = verified(self.by[("Coinbase", "Security Engineer Intern")])
        coin["questions"] = [{"text": "I am available to begin a potential full-time role in 2028", "type": "select",
                              "choices": ["Yes", "No"], "required": True, "limit": None}]
        _, plan = run.plan([coin], TRACKER, run_id="q")
        e = plan["entries"][0]
        self.assertEqual((e["decision"], e["action"]), ("review", "create"))
        self.assertTrue(any("2028" in r for r in e["reasons"]))
        coin["questions"] = [{"text": "What is your availability for Summer 2027? This is a full-time internship at 40 hours per week.",
                              "type": "text", "choices": [], "required": True, "limit": None}]
        _, plan = run.plan([coin], TRACKER, run_id="q2")
        self.assertEqual(plan["entries"][0]["decision"], "qualified")

    def test_judgment_reasons_from_verification(self):
        run = Run()
        coin = verified(self.by[("Coinbase", "Security Engineer Intern")])
        _, plan = run.plan([{**coin, "review_reasons": ["role is accounting-focused"]}], TRACKER, run_id="j")
        self.assertEqual(plan["entries"][0]["decision"], "review")
        _, plan = run.plan([{**coin, "skip_reasons": ["requires security clearance"]}], TRACKER, run_id="k")
        self.assertEqual(plan["entries"][0]["decision"], "skip")

    def test_louisiana_is_not_los_angeles(self):
        self.assertEqual(hunt.location_status("USA LA Bossier City", CFG["locations"]), "mismatch")
        self.assertEqual(hunt.location_status("LA", CFG["locations"]), "match")

    def test_unverified_new_listing_is_not_saved(self):
        run = Run()
        beta = dict(self.by[("Beta Bio", "Data Science Intern")])
        pp, plan = run.plan([beta], TRACKER, run_id="i")
        self.assertEqual(plan["entries"][0]["action"], "none")

    def test_row_touched_by_kyra_is_not_handed_off_again(self):
        run = Run()
        coin = verified(self.by[("Coinbase", "Security Engineer Intern")])
        pp, plan = run.plan([coin], TRACKER, run_id="e")
        run.save(pp, plan, ["88888888888888888888888888888888"])
        row = {"url": "https://app.notion.com/88888888888888888888888888888888", "Name": "Coinbase Security Engineer Intern",
               "Link": "https://www.coinbase.com/careers/positions/8415869?gh_jid=8415869", "Status": "Active", "Stage": "Submitted", "applied": "2026-12-01"}
        pp2, _ = run.plan([coin], TRACKER + [row], run_id="f")
        res, _ = run.report(pp2, TRACKER + [row])
        self.assertEqual(res["handoffs"], [])


if __name__ == "__main__":
    unittest.main()
