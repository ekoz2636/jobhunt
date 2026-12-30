import unittest

from jobhunt.rules import Verdict, decide

GOOD = {"php_role": True, "seniority": "senior", "remote": "full", "geo_ok": "yes", "geo_note": "Worldwide", "russia": False,
        "employment": ["full_time"], "salary_min_usd_month": 5000, "salary_max_usd_month": 7000}


def d(**kw):
    return decide({**GOOD, **kw}, 3000, ("full_time", "contract"))


class RulesTest(unittest.TestCase):
    def test_good_vacancy_is_accepted_without_flags(self):
        self.assertEqual(d(), Verdict(True, "", ()))

    def test_no_php_wins_over_everything(self):
        self.assertEqual(d(php_role=False, russia=True).reason, "не тот стек")

    def test_each_rejection(self):
        self.assertEqual(d(russia=True).reason, "РФ")
        self.assertEqual(d(remote="hybrid").reason, "не удалёнка")
        self.assertEqual(d(remote="onsite").reason, "не удалёнка")
        self.assertEqual(d(geo_ok="no", geo_note="US only").reason, "география: US only")
        self.assertEqual(d(employment=["part_time", "internship"]).reason, "занятость: part_time, internship")
        self.assertEqual(d(salary_min_usd_month=2000, salary_max_usd_month=2999).reason, "зарплата ниже $3000")
        self.assertEqual(d(seniority="junior").reason, "junior")

    def test_salary_boundary_and_partial_salary(self):
        self.assertTrue(d(salary_max_usd_month=3000).accepted)
        self.assertTrue(d(salary_min_usd_month=2000, salary_max_usd_month=None).accepted)
        self.assertTrue(d(salary_min_usd_month=None, salary_max_usd_month=9000).accepted)

    def test_mixed_employment_is_accepted(self):
        self.assertTrue(d(employment=["part_time", "contract"]).accepted)

    def test_unknowns_become_flags_in_order(self):
        v = d(salary_min_usd_month=None, salary_max_usd_month=None, geo_ok="unclear", remote="unclear", employment=[])
        self.assertEqual(v, Verdict(True, "", ("зарплата не указана", "география неясна", "удалёнка неясна", "занятость не указана")))

    def test_middle_and_lead_are_accepted(self):
        self.assertTrue(d(seniority="middle").accepted)
        self.assertTrue(d(seniority="lead").accepted)

    def test_php_role_fails_closed(self):
        for value in (None, "true", 1):
            self.assertEqual(d(php_role=value).reason, "не тот стек", value)
        facts = {k: v for k, v in GOOD.items() if k != "php_role"}
        self.assertEqual(decide(facts, 3000, ("full_time",)).reason, "не тот стек")

    def test_fullstack_typescript_is_accepted_with_a_note(self):
        self.assertEqual(d(php_role=False, ts_fullstack_role=True), Verdict(True, "", ("TypeScript fullstack",)))
        self.assertEqual(d(php_role=True, ts_fullstack_role=True).flags, ())  # a PHP role needs no note
        for value in (None, "true", 1):
            self.assertEqual(d(php_role=False, ts_fullstack_role=value).reason, "не тот стек", value)

    def test_go_is_accepted_unless_commercial_experience_is_required(self):
        def go(**kw):
            return d(php_role=False, go_role=True, **kw)
        self.assertEqual(go(go_experience="learn").flags, ("Go: можно без опыта",))
        self.assertEqual(go(go_experience="basic").flags, ("Go: хватит базового уровня",))
        for value in ("unclear", None):
            self.assertEqual(go(go_experience=value).flags, ("Go: требования к опыту неясны",))
        for value in ("required", "none", "whatever"):
            self.assertEqual(go(go_experience=value).reason, "Go: нужен коммерческий опыт", value)
        self.assertEqual(d(php_role=False, go_experience="learn").reason, "не тот стек")

    def test_go_requirement_does_not_reject_a_php_or_typescript_role(self):
        self.assertTrue(d(go_role=True, go_experience="required").accepted)
        self.assertTrue(d(php_role=False, ts_fullstack_role=True, go_role=True, go_experience="required").accepted)

    def test_other_rules_hold_for_the_new_stacks(self):
        self.assertEqual(d(php_role=False, ts_fullstack_role=True, russia=True).reason, "РФ")
        self.assertEqual(d(php_role=False, go_role=True, go_experience="learn", seniority="junior").reason, "junior")

    def test_empty_dict_does_not_raise(self):
        v = decide({}, 3000, ("full_time",))
        self.assertEqual(v, Verdict(False, "не тот стек", ()))

    def test_only_php_role_is_accepted_with_all_flags(self):
        v = decide({"php_role": True}, 3000, ("full_time",))
        self.assertEqual(v, Verdict(True, "", ("зарплата не указана", "география неясна", "удалёнка неясна", "занятость не указана")))

    def test_none_employment_counts_as_empty(self):
        self.assertIn("занятость не указана", d(employment=None).flags)

    def test_old_georgia_fact_is_not_read(self):
        facts = {k: v for k, v in GOOD.items() if k != "geo_ok"}
        v = decide({**facts, "georgia_ok": "no"}, 3000, ("full_time",))
        self.assertEqual(v, Verdict(True, "", ("география неясна",)))

    def test_only_english_and_russian_postings_are_read(self):
        self.assertEqual(d(language="other").reason, "язык вакансии")
        self.assertEqual(d(language="portuguese").reason, "язык вакансии")
        for language in ("english", "russian", None):
            self.assertTrue(d(language=language).accepted, language)
        facts = {k: v for k, v in GOOD.items() if k != "language"}
        self.assertTrue(decide(facts, 3000, ("full_time",)).accepted)  # facts of the model from before the field

    def test_ukraine_and_cms_are_rejections(self):
        self.assertEqual(d(ukraine=True).reason, "Украина")
        self.assertEqual(d(cms_role=True).reason, "CMS, не фреймворк")
        for value in (False, None, "true", 1):
            self.assertTrue(d(ukraine=value, cms_role=value).accepted, value)

    def test_rejection_order(self):
        self.assertEqual(d(php_role=False, language="other", ukraine=True, cms_role=True).reason, "не тот стек")
        self.assertEqual(d(language="other", ukraine=True, cms_role=True, russia=True).reason, "язык вакансии")
        self.assertEqual(d(ukraine=True, cms_role=True, russia=True).reason, "Украина")
        self.assertEqual(d(cms_role=True, russia=True).reason, "CMS, не фреймворк")

    def test_fit_threshold(self):
        def f(fit, **kw):
            return decide({**GOOD, **kw}, 3000, ("full_time",), fit, 40, 20)

        self.assertEqual(f(40), Verdict(True, "", (), 40))
        self.assertEqual(f(39), Verdict(False, "оценка 39 ниже 40", (), 39))
        self.assertEqual(f(10, php_role=False), Verdict(False, "не тот стек", (), 10))  # a hard reason wins
        self.assertEqual(decide(GOOD, 3000, ("full_time",)).fit, 0)  # no threshold without min_fit

    def test_europe_loses_points_and_is_noted(self):
        def f(fit, **kw):
            return decide({**GOOD, "europe_only": True, **kw}, 3000, ("full_time",), fit, 40, 20)

        self.assertEqual(f(70), Verdict(True, "", ("только Европа: −20",), 50))
        self.assertEqual(f(60, geo_ok="unclear").flags, ("география неясна", "только Европа: −20"))
        self.assertEqual(f(55), Verdict(False, "оценка 35 ниже 40 (только Европа: −20)", (), 35))
        self.assertEqual(f(5, php_role=False), Verdict(False, "не тот стек", (), 0))
        self.assertEqual(f(70, europe_only=False).fit, 70)
        self.assertEqual(f(70, europe_only="true").fit, 70)
        no_penalty = decide({**GOOD, "europe_only": True}, 3000, ("full_time",), 70, 40, 0)
        self.assertEqual(no_penalty, Verdict(True, "", ("только Европа",), 70))

    def test_geo_no_with_empty_note_has_no_colon(self):
        self.assertEqual(d(geo_ok="no", geo_note="").reason, "география")
        self.assertEqual(d(geo_ok="no", geo_note=None).reason, "география")
