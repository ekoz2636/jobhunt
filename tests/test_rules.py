import unittest

from jobhunt import rules
from jobhunt.filters import REJECT, Filters
from jobhunt.rules import Verdict

GOOD = {"php_role": True, "seniority": "senior", "remote": "full", "geo_ok": "yes", "geo_note": "Worldwide", "russia": False,
        "employment": ["full_time"], "salary_min_usd_month": 5000, "salary_max_usd_month": 7000}


def decide(facts, salary, employment, fit=0, min_fit=0, europe_penalty=0, **filters):
    """The rules with every reject switch on, unless the test says otherwise."""
    return rules.decide(facts, Filters(**{"salary_min_usd_month": salary, "employment": employment, "min_fit": min_fit,
                                          "europe_penalty": europe_penalty, "reject": REJECT, **filters}), fit)


def d(**kw):
    return decide({**GOOD, **kw}, 3000, ("full_time", "contract"))


class RulesTest(unittest.TestCase):
    def test_good_vacancy_is_accepted_without_flags(self):
        self.assertEqual(d(), Verdict(True, "", ()))

    def test_no_php_wins_over_everything(self):
        self.assertEqual(d(php_role=False, russia=True).reason, "wrong stack")

    def test_each_rejection(self):
        self.assertEqual(d(russia=True).reason, "Russian employer")
        self.assertEqual(d(remote="hybrid").reason, "not remote")
        self.assertEqual(d(remote="onsite").reason, "not remote")
        self.assertEqual(d(geo_ok="no", geo_note="US only").reason, "location: US only")
        self.assertEqual(d(employment=["part_time", "internship"]).reason, "employment: part_time, internship")
        self.assertEqual(d(salary_min_usd_month=2000, salary_max_usd_month=2999).reason, "salary below $3000")
        self.assertEqual(d(seniority="junior").reason, "junior")

    def test_salary_boundary_and_partial_salary(self):
        self.assertTrue(d(salary_max_usd_month=3000).accepted)
        self.assertTrue(d(salary_min_usd_month=2000, salary_max_usd_month=None).accepted)
        self.assertTrue(d(salary_min_usd_month=None, salary_max_usd_month=9000).accepted)

    def test_mixed_employment_is_accepted(self):
        self.assertTrue(d(employment=["part_time", "contract"]).accepted)

    def test_unknowns_become_flags_in_order(self):
        v = d(salary_min_usd_month=None, salary_max_usd_month=None, geo_ok="unclear", remote="unclear", employment=[])
        self.assertEqual(v, Verdict(True, "", ("salary not stated", "location unclear", "remote unclear", "employment not stated")))

    def test_middle_and_lead_are_accepted(self):
        self.assertTrue(d(seniority="middle").accepted)
        self.assertTrue(d(seniority="lead").accepted)

    def test_php_role_fails_closed(self):
        for value in (None, "true", 1):
            self.assertEqual(d(php_role=value).reason, "wrong stack", value)
        facts = {k: v for k, v in GOOD.items() if k != "php_role"}
        self.assertEqual(decide(facts, 3000, ("full_time",)).reason, "wrong stack")

    def test_fullstack_typescript_is_accepted_with_a_note(self):
        self.assertEqual(d(php_role=False, ts_fullstack_role=True), Verdict(True, "", ("TypeScript fullstack",)))
        self.assertEqual(d(php_role=True, ts_fullstack_role=True).flags, ())  # a PHP role needs no note
        for value in (None, "true", 1):
            self.assertEqual(d(php_role=False, ts_fullstack_role=value).reason, "wrong stack", value)

    def test_go_is_accepted_unless_commercial_experience_is_required(self):
        def go(**kw):
            return d(php_role=False, go_role=True, **kw)
        self.assertEqual(go(go_experience="learn").flags, ("Go: no experience needed",))
        self.assertEqual(go(go_experience="basic").flags, ("Go: basic level is enough",))
        for value in ("unclear", None):
            self.assertEqual(go(go_experience=value).flags, ("Go: experience requirements unclear",))
        for value in ("required", "none", "whatever"):
            self.assertEqual(go(go_experience=value).reason, "Go: commercial experience required", value)
        self.assertEqual(d(php_role=False, go_experience="learn").reason, "wrong stack")

    def test_go_requirement_does_not_reject_a_php_or_typescript_role(self):
        self.assertTrue(d(go_role=True, go_experience="required").accepted)
        self.assertTrue(d(php_role=False, ts_fullstack_role=True, go_role=True, go_experience="required").accepted)

    def test_other_rules_hold_for_the_new_stacks(self):
        self.assertEqual(d(php_role=False, ts_fullstack_role=True, russia=True).reason, "Russian employer")
        self.assertEqual(d(php_role=False, go_role=True, go_experience="learn", seniority="junior").reason, "junior")

    def test_empty_dict_does_not_raise(self):
        v = decide({}, 3000, ("full_time",))
        self.assertEqual(v, Verdict(False, "wrong stack", ()))

    def test_only_php_role_is_accepted_with_all_flags(self):
        v = decide({"php_role": True}, 3000, ("full_time",))
        self.assertEqual(v, Verdict(True, "", ("salary not stated", "location unclear", "remote unclear", "employment not stated")))

    def test_none_employment_counts_as_empty(self):
        self.assertIn("employment not stated", d(employment=None).flags)

    def test_old_georgia_fact_is_not_read(self):
        facts = {k: v for k, v in GOOD.items() if k != "geo_ok"}
        v = decide({**facts, "georgia_ok": "no"}, 3000, ("full_time",))
        self.assertEqual(v, Verdict(True, "", ("location unclear",)))

    def test_only_english_and_russian_postings_are_read(self):
        self.assertEqual(d(language="other").reason, "posting language")
        self.assertEqual(d(language="portuguese").reason, "posting language")
        for language in ("english", "russian", None):
            self.assertTrue(d(language=language).accepted, language)
        facts = {k: v for k, v in GOOD.items() if k != "language"}
        self.assertTrue(decide(facts, 3000, ("full_time",)).accepted)  # facts of the model from before the field

    def test_ukraine_and_cms_are_rejections(self):
        self.assertEqual(d(ukraine=True).reason, "Ukraine")
        self.assertEqual(d(cms_role=True).reason, "CMS, no framework")
        for value in (False, None, "true", 1):
            self.assertTrue(d(ukraine=value, cms_role=value).accepted, value)

    def test_rejection_order(self):
        self.assertEqual(d(php_role=False, language="other", ukraine=True, cms_role=True).reason, "wrong stack")
        self.assertEqual(d(language="other", ukraine=True, cms_role=True, russia=True).reason, "posting language")
        self.assertEqual(d(ukraine=True, cms_role=True, russia=True).reason, "Ukraine")
        self.assertEqual(d(cms_role=True, russia=True).reason, "CMS, no framework")

    def test_fit_threshold(self):
        def f(fit, **kw):
            return decide({**GOOD, **kw}, 3000, ("full_time",), fit, 40, 20)

        self.assertEqual(f(40), Verdict(True, "", (), 40))
        self.assertEqual(f(39), Verdict(False, "fit 39 below 40", (), 39))
        self.assertEqual(f(10, php_role=False), Verdict(False, "wrong stack", (), 10))  # a hard reason wins
        self.assertEqual(decide(GOOD, 3000, ("full_time",)).fit, 0)  # no threshold without min_fit

    def test_europe_loses_points_and_is_noted(self):
        def f(fit, **kw):
            return decide({**GOOD, "europe_only": True, **kw}, 3000, ("full_time",), fit, 40, 20)

        self.assertEqual(f(70), Verdict(True, "", ("Europe only: −20",), 50))
        self.assertEqual(f(60, geo_ok="unclear").flags, ("location unclear", "Europe only: −20"))
        self.assertEqual(f(55), Verdict(False, "fit 35 below 40 (Europe only: −20)", (), 35))
        self.assertEqual(f(5, php_role=False), Verdict(False, "wrong stack", (), 0))
        self.assertEqual(f(70, europe_only=False).fit, 70)
        self.assertEqual(f(70, europe_only="true").fit, 70)
        no_penalty = decide({**GOOD, "europe_only": True}, 3000, ("full_time",), 70, 40, 0)
        self.assertEqual(no_penalty, Verdict(True, "", ("Europe only",), 70))

    def test_geo_no_with_empty_note_has_no_colon(self):
        self.assertEqual(d(geo_ok="no", geo_note="").reason, "location")
        self.assertEqual(d(geo_ok="no", geo_note=None).reason, "location")
