import unittest

from jobhunt import shadow
from jobhunt.model import Vacancy
from jobhunt.store import StoredVacancy


def v(title="Senior Full Stack Engineer", description="", location=""):
    return Vacancy(source="s", source_id="1", url="https://x/1", title=title, description=description, location=location)


def judged(vacancy, status, decided_at="2027-01-10T04:30:00"):
    return StoredVacancy(1, vacancy, status, "", {"id": "1"}, 60, [], decided_at, decided_at)


class RulesTest(unittest.TestCase):
    def test_other_backend(self):
        self.assertTrue(shadow.other_backend(v(description="React and TypeScript, backend in Java and Spring.")))
        for kept in (
                v(description="TypeScript, Node.js or Python on the backend."),
                v(description="NestJS services next to Java ones."),
                v(description="React, TypeScript backend, some Python."),
                v(description="Backend services in TypeScript, Python for ML."),
                v(title="Full Stack TypeScript Engineer", description="Python too."),
                v(description="React, TypeScript, PostgreSQL."),  # the backend is not named
                v(description="Java, PHP and TypeScript."),
                v(description="Python, Go or similar; willing to learn.")):
            with self.subTest(kept.title + ": " + kept.description):
                self.assertFalse(shadow.other_backend(kept))

    def test_go_required(self):
        self.assertTrue(shadow.go_required(v("Senior Go Engineer", "5+ years of experience with Go. Kubernetes.")))
        self.assertTrue(shadow.go_required(v("Go-разработчик", "Опыт коммерческой разработки на Go от 3 лет.")))
        for kept in (
                v("Senior Go Engineer", "5+ years with Go or another language."),
                v("Senior Go Engineer", "Strong Go is a plus."),
                v("Go-разработчик", "Опыт на Go от 3 лет или готовность перейти."),
                v("Go Engineer", "We write services in Go."),
                v("Go / PHP Engineer", "5+ years with Go."),
                v("Full Stack Engineer (Go)", "5+ years with Go, TypeScript.")):
            with self.subTest(kept.title + ": " + kept.description):
                self.assertFalse(shadow.go_required(kept))

    def test_office_label(self):
        self.assertTrue(shadow.office_label(v(location="Berlin (hybrid)")))
        self.assertTrue(shadow.office_label(v(title="PHP Developer, on-site")))
        for kept in (v(location="Berlin"), v(location="Berlin (hybrid); remote"), v(title="Remote PHP dev", location="hybrid"),
                     v(location="Москва (hybrid), удалённо"), v(description="hybrid cloud")):
            with self.subTest(kept.title + ": " + kept.location):
                self.assertFalse(shadow.office_label(kept))

    def test_dropped_by_only_looks_at_the_named_rules(self):
        office = v(location="hybrid")
        self.assertEqual(shadow.dropped_by(office, ()), "")
        self.assertEqual(shadow.dropped_by(office, ("go_required",)), "")
        self.assertEqual(shadow.dropped_by(office, ("office_label",)), "rule office_label: not remote")


class ReportTest(unittest.TestCase):
    def section(self, text, name="office_label"):
        return next(part for part in text.split("\n\n") if part.startswith(name))

    def test_too_few_accepted_is_too_early(self):
        text = shadow.report([judged(v(location="hybrid"), "rejected"), judged(v(), "accepted")], [v_ready()])
        section = self.section(text)
        self.assertIn("too early to tell: accepted 1 of 100", section)
        self.assertIn("would have dropped of the new ones: 1, accepted by the model among them: 0", section)
        self.assertIn("waiting now: 1", section)

    def test_enough_accepted_without_a_loss_may_be_switched_on(self):
        text = shadow.report([judged(v(), "accepted")] * shadow.ENOUGH_ACCEPTED, [])
        self.assertIn("may be enabled", self.section(text))

    def test_verdicts_made_before_the_rules_are_no_evidence_for_them(self):
        old = [judged(v(), "accepted", "2026-12-20T04:30:00")] * shadow.ENOUGH_ACCEPTED
        self.assertIn("accepted 0 of 100", self.section(shadow.report(old, [])))

    def test_a_lost_posting_forbids_the_rule_and_is_named(self):
        for moment in ("2026-12-20T04:30:00", "2027-01-10T04:30:00"):
            lost = judged(v(title="Lost one", location="hybrid"), "accepted", moment)
            section = self.section(shadow.report([lost] + [judged(v(), "accepted")] * shadow.ENOUGH_ACCEPTED, []))
            self.assertIn("DO NOT ENABLE", section)
            self.assertIn("Lost one (60) https://x/1", section)


def v_ready():
    return StoredVacancy(2, v(location="hybrid"), "ready", "", {}, 0, [], "", "")


if __name__ == "__main__":
    unittest.main()
