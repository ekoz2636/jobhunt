"""The switches of filters.toml: reading them, and what each one changes."""
import tomllib
import unittest
from datetime import date

from jobhunt.assess import build_prompt
from jobhunt.filters import REJECT, STACKS, Filters, SettingsError, parse_filters
from jobhunt.model import Vacancy
from jobhunt.prefilter import NO_STACK, prefilter
from jobhunt.rules import decide
from jobhunt.sources import djinni, jobicy
from jobhunt.sources._common import QUERIES, FetchContext
from tests.fakes import ROOT, FakeHttp, example_config
from tests.test_rules import GOOD

TODAY = date(2026, 12, 15)
ON = "[stacks]\nphp = true\n"


def parse(text):
    return Filters(**parse_filters(tomllib.loads(text)))


def passes(title, description="", location="", **filters):
    return prefilter(Vacancy("s", "1", "u", title, description=description, location=location), TODAY, Filters(**filters))


class ReadingTest(unittest.TestCase):
    def test_example_file(self):
        f = parse((ROOT / "filters.example.toml").read_text(encoding="utf-8"))
        self.assertEqual((f.stacks, f.go_experience), (STACKS, ("learn", "basic", "unclear")))
        self.assertEqual((f.languages, f.remote_only), (("english", "russian"), True))
        self.assertEqual(f.reject, ("cms_roles", "junior"))
        self.assertEqual(f.drop_rules, ())  # the rules are on trial

    def test_what_is_left_out_is_off_or_default(self):
        f = parse(ON)
        self.assertEqual((f.stacks, f.reject, f.min_fit, f.remote_only), (("php",), (), 0, True))

    def test_mistakes_are_named(self):
        for text, message in (
            ("min_fitt = 3\n" + ON, "unknown setting 'min_fitt'"),
            (ON + "java = true", r"unknown setting 'java' in \[stacks\]"),
            (ON + "[postings]\nlanguages = ['french']", "postings.languages has an unknown value 'french'"),
            (ON + "[postings]\nlanguages = []", "postings.languages is empty"),
            (ON + "[reject]\njunior = 'yes'", "reject.junior must be true or false"),
            ("min_fit = true\n" + ON, "min_fit must be a whole number"),
            ("min_fit = -1\n" + ON, "min_fit must be a whole number"),
            ("allowed_countries = 'Georgia'\n" + ON, "allowed_countries must be a list"),
            ("summary_language = ''\n" + ON, "summary_language must be a non-empty text"),
            ("reject = 1\n" + ON, r"\[reject\] must be a section"),
            ("[stacks]\nphp = false", "no stack is switched on"),
            ("", "no stack is switched on"),
        ):
            with self.subTest(text), self.assertRaisesRegex(SettingsError, message):
                parse(text)


class StackSwitchTest(unittest.TestCase):
    def test_a_stack_that_is_off_is_not_searched_for(self):
        ctx = FetchContext(FakeHttp({}), "2026-11-15", lambda *_: False, stacks=("typescript_fullstack", "go"))
        self.assertEqual(ctx.queries(QUERIES), ("typescript", "golang"))
        http = FakeHttp({jobicy.URL.format(tag="golang"): {"jobs": []}})
        self.assertEqual(list(jobicy.fetch(FetchContext(http, "2026-11-15", lambda *_: False, stacks=("go",)))), [])
        self.assertEqual(len(http.calls), 1)
        self.assertEqual(set(djinni.KEYWORDS), set(STACKS))

    def test_a_stack_that_is_off_does_not_pass_the_local_filter(self):
        titles = {"php": "PHP developer", "typescript_fullstack": "Full-stack TypeScript developer", "go": "Go developer"}
        for stack, title in titles.items():
            self.assertEqual(passes(title, stacks=(stack,)), "", stack)
            self.assertEqual(passes(title, stacks=tuple(s for s in STACKS if s != stack)), NO_STACK, stack)

    def test_a_stack_that_is_off_is_not_accepted(self):
        go = {**GOOD, "php_role": False, "go_role": True, "go_experience": "learn"}
        self.assertEqual(decide(GOOD, Filters(stacks=("go",))).reason, NO_STACK)
        self.assertEqual(decide({**go, "php_role": True}, Filters(stacks=("go",))).flags, ("Go: no experience needed",))
        self.assertEqual(decide(go, Filters(stacks=("php",))).reason, NO_STACK)

    def test_required_go_experience(self):
        facts = {**GOOD, "php_role": False, "go_role": True, "go_experience": "required"}
        skilled = ("learn", "basic", "unclear", "required")
        self.assertFalse(decide(facts, Filters()).accepted)
        self.assertEqual(decide(facts, Filters(go_experience=skilled)).flags, ("Go: commercial experience required",))
        self.assertEqual(decide({**facts, "go_experience": "basic"}, Filters(go_experience=("required",))).reason,
                         "Go: basic level is enough")
        text = "We write services in Go, five years of experience."
        self.assertEqual(passes("Backend Engineer", text), NO_STACK)
        self.assertEqual(passes("Backend Engineer", text, go_experience=skilled), "")


class RejectSwitchTest(unittest.TestCase):
    def test_each_switch_of_the_rules(self):
        for name, facts in (("ukraine", {"ukraine": True}), ("cms_roles", {"cms_role": True}),
                            ("russian_employers", {"russia": True}), ("junior", {"seniority": "junior"})):
            self.assertFalse(decide({**GOOD, **facts}, Filters(reject=(name,))).accepted, name)
            others = tuple(n for n in REJECT if n != name)
            self.assertTrue(decide({**GOOD, **facts}, Filters(reject=others)).accepted, name)

    def test_each_switch_of_the_local_filter(self):
        for name, args in (("ukraine", ("PHP developer", "", "Kyiv")), ("junior", ("Junior PHP developer",)),
                           ("cms_roles", ("WordPress developer", "PHP"))):
            self.assertNotEqual(passes(*args, reject=(name,)), "", name)
            self.assertEqual(passes(*args, reject=()), "", name)

    def test_remote_only_off_lets_office_jobs_pass_with_a_note(self):
        for remote in ("hybrid", "onsite"):
            self.assertEqual(decide({**GOOD, "remote": remote}, Filters(remote_only=False)).flags, (remote,))

    def test_languages(self):
        russian = "Ищем разработчика в команду, пишем на PHP и Laravel, работа удалённая. " * 3
        self.assertEqual(passes("PHP разработчик", russian), "")
        self.assertEqual(passes("PHP разработчик", russian, languages=("english",)), "posting language")
        self.assertFalse(decide({**GOOD, "language": "russian"}, Filters(languages=("english",))).accepted)
        self.assertFalse(decide({**GOOD, "language": "english"}, Filters(languages=("russian",))).accepted)


class PromptSwitchTest(unittest.TestCase):
    def prompt(self, **kw):
        return build_prompt("CV", example_config(**kw), [])

    def test_criteria_with_everything_on(self):
        p = self.prompt()
        for line in ("- fully remote work only\n", "- looks for one of three kinds of role: PHP with a framework; full-stack "
                     "with TypeScript on both sides; backend in Go that a person without commercial Go experience can get\n",
                     "- does not work on a CMS or a shop platform\n", "- reads and works in English or Russian only\n",
                     "- not a Russian employer, nothing tied to Ukraine\n"):
            self.assertIn(line, p)

    def test_what_is_off_has_no_line(self):
        p = self.prompt(reject=(), remote_only=False, stacks=("php",), languages=("english",))
        for text in ("fully remote work only", "does not work on a CMS", "not a Russian employer", "nothing tied to"):
            self.assertNotIn(text, p)
        self.assertIn("- looks for one kind of role: PHP with a framework\n", p)
        self.assertIn("- reads and works in English only\n", p)
        self.assertIn("- nothing tied to Ukraine\n", self.prompt(reject=("ukraine",)))
        self.assertIn("; backend in Go\n", self.prompt(go_experience=("basic", "required")))

    def test_summary_language(self):
        p = self.prompt(summary_language="Spanish")
        self.assertIn("one or two sentences in Spanish.", p)
        self.assertIn("a short explanation in Spanish, at most 12 words", p)


if __name__ == "__main__":
    unittest.main()
