import unittest
from datetime import date

from jobhunt import prefilter as module
from jobhunt.filters import REJECT, Filters
from jobhunt.model import Vacancy
from jobhunt.prefilter import (
    mentions_fullstack_ts,
    mentions_go,
    cms_without_framework,
    mentions_php,
    non_russian_cyrillic,
    other_latin_language,
    ukraine_in_location,
)


def prefilter(vacancy, today, max_age_days, **filters):
    """The filter with every reject switch on, unless the test says otherwise."""
    return module.prefilter(vacancy, today, Filters(**{"max_age_days": max_age_days, "reject": REJECT, **filters}))


class PrefilterTest(unittest.TestCase):
    def test_mentions_php_language_and_frameworks(self):
        for t in ("Senior PHP developer", "php8.4", "PHPUnit, PHPStan", "Laravel 13", "Symfony", "Yii2", "CodeIgniter", "CakePHP", "Laminas", "Zend Framework", "Phalcon"):
            self.assertTrue(mentions_php(t), t)

    def test_mentions_php_rejects_peso_amounts_and_unrelated(self):
        for t in ("Salary: PHP 65,000 - PHP 75,000", "PHP 30000 monthly", "PHP 45k", "Senior Go engineer", "APHP hospital network"):
            self.assertFalse(mentions_php(t), t)

    def test_php_version_is_not_a_peso_amount(self):
        self.assertTrue(mentions_php("PHP 8.4 and MySQL"))
        self.assertTrue(mentions_php("PHP 8"))

    def test_mentions_fullstack_typescript(self):
        for title, text in (("Senior Full-Stack Engineer", "React and TypeScript"), ("Fullstack Developer", "Node.js, Vue"),
                            ("Full Stack (NestJS)", ""), ("Fullstack-разработчик", "TypeScript"),
                            ("Фуллстек разработчик", "Nest.js"), ("TypeScript Engineer", "a full-stack role")):
            self.assertTrue(mentions_fullstack_ts(title, text), title)
        for title, text in (("Full-Stack Engineer", "Java and Angular"), ("Frontend Developer", "TypeScript, React"),
                            ("Data Engineer", "our full-stack team writes TypeScript")):
            self.assertFalse(mentions_fullstack_ts(title, text), title)

    def test_mentions_go_in_the_title(self):
        for title in ("Senior Go Developer", "Backend Engineer (Go)", "Golang developer", "Go-разработчик", "PHP/Go",
                      "Backend Engineer - Transition to Go", "Team Lead GO"):
            self.assertTrue(mentions_go(title, ""), title)
        for title in ("Go-To-Market Engineer", "Go to Market Lead", "Go Live Manager", "Django Developer", "MongoDB DBA",
                      "Go-Live Consultant", "Let's go!", "Game Engineer - MONOPOLY GO!"):
            self.assertFalse(mentions_go(title, "learn"), title)

    def test_mentions_go_in_the_text_needs_a_sign_that_it_may_be_learned(self):
        self.assertTrue(mentions_go("Backend Engineer", "Our services are in Go. You are willing to learn it."))
        self.assertTrue(mentions_go("Backend Engineer", "Experience in Python, Go or similar"))
        self.assertTrue(mentions_go("Бэкенд-разработчик", "Пишем на Go, желание изучить язык"))
        self.assertFalse(mentions_go("Backend Engineer", "5 years of Go, Kafka"))
        self.assertFalse(mentions_go("Backend Engineer", "Services in Go. " + "x " * 100 + "Bonus and time to learn."))
        for title in ("Site Reliability Engineer", "Product Manager", "Data Engineer", "DevOps Engineer"):
            self.assertFalse(mentions_go(title, "Python, Go or similar"), title)
        self.assertFalse(mentions_go("Backend Engineer", "Go beyond the brief and learn a lot. Go for it."))

    def test_prefilter_passes_the_new_stacks(self):
        today = date(2026, 12, 15)
        for title, text in (("Full-Stack Engineer", "TypeScript"), ("Go Developer", "")):
            self.assertEqual(prefilter(Vacancy("s", "1", "u", title, description=text), today, 30), "", title)
        self.assertEqual(prefilter(Vacancy("s", "1", "u", "Junior Go Developer"), today, 30), "junior")

    def test_prefilter_looks_at_title_and_description_only(self):
        today = date(2026, 12, 15)
        self.assertEqual(prefilter(Vacancy("s", "1", "u", "Backend Engineer", tags="php, laravel"), today, 30), "wrong stack")
        self.assertEqual(prefilter(Vacancy("s", "1", "u", "Senior PHP Engineer"), today, 30), "")
        self.assertEqual(prefilter(Vacancy("s", "1", "u", "Backend Engineer", description="We use Symfony"), today, 30), "")
        self.assertEqual(prefilter(Vacancy("s", "1", "u", "Backend Engineer", description="Go, Rust"), today, 30), "wrong stack")

    def test_prefilter_age_and_junior(self):
        today = date(2026, 12, 15)
        self.assertEqual(prefilter(Vacancy("s", "1", "u", "PHP dev", posted_at="2026-11-14"), today, 30), "older than 30 days")
        self.assertEqual(prefilter(Vacancy("s", "1", "u", "PHP dev", posted_at="2026-11-15"), today, 30), "")
        self.assertEqual(prefilter(Vacancy("s", "1", "u", "PHP dev", posted_at=""), today, 30), "")
        for title in ("Junior PHP Developer", "PHP Intern", "PHP Internship", "Trainee PHP dev", "Entry-level PHP dev"):
            self.assertEqual(prefilter(Vacancy("s", "1", "u", title), today, 30), "junior")
        self.assertEqual(prefilter(Vacancy("s", "1", "u", "PHP dev for international team"), today, 30), "")

    def test_prefilter_drops_postings_written_in_another_script(self):
        today = date(2026, 12, 15)

        def check(title, description=""):
            return prefilter(Vacancy("s", "1", "u", title, description=description), today, 30)

        self.assertEqual(check("PHPエンジニア", "自動車整備予約システムの開発。Laravel、MySQLを使用します。"), "posting language")
        self.assertEqual(check("PHP 后端开发", "负责后端开发，熟悉 Laravel、MySQL、Redis"), "posting language")
        self.assertEqual(check("PHP 개발자", "백엔드 개발, Laravel 경험 우대"), "posting language")
        self.assertEqual(check("Senior PHP Engineer (東京)", "Remote team, Laravel and MySQL, English only."), "")
        self.assertEqual(check("Senior PHP Engineer", "Удалённо, Laravel. µ-services, ª"), "")
        self.assertEqual(check("PHP разработчик", "Удалённая работа на Laravel."), "")
        self.assertEqual(check("PHP დეველოპერი", "დისტანციური სამუშაო Laravel"), "")
        self.assertEqual(check("PHP", ""), "")

    def test_prefilter_does_not_judge_the_location(self):
        v = Vacancy("s", "1", "u", "PHP dev", location="Philippines")
        self.assertEqual(prefilter(v, date(2026, 12, 15), 30), "")

    def test_latin_postings_in_another_language_are_dropped(self):
        portuguese = ("Desenvolvedor PHP Sênior", "A empresa é uma healthtech que está transformando a forma como médicos e pacientes "
                      "se conectam. Buscamos uma pessoa desenvolvedora para atuar com PHP e Laravel no nosso time de produto, "
                      "com foco em APIs, filas e performance. Você vai trabalhar em um ambiente remoto, com autonomia e com "
                      "pessoas incríveis. Requisitos: experiência com PHP, Laravel, MySQL e Redis; vivência com testes.")
        german = ("Software Engineer (m/w/d)", "Als Teil unseres Teams baust du verlässliche Anwendungen in unserem Laravel/PHP-Stack. "
                  "Du arbeitest mit uns an der Weiterentwicklung der Software und bist für die Qualität des Codes verantwortlich. "
                  "Wir bieten dir ein modernes Arbeitsumfeld, flexible Arbeitszeiten und die Möglichkeit, im Homeoffice zu arbeiten. "
                  "Du hast Erfahrung mit PHP und Symfony oder Laravel und sprichst gut Deutsch.")
        english = ("Senior PHP Engineer", "We are a product company looking for a senior engineer to join our team. You will work "
                   "with PHP 8 and Laravel on our core platform, own features from design to release and help the team with "
                   "reviews. Our stack: PHP, Laravel, MySQL, Redis, Docker. We offer remote work from anywhere, flexible hours "
                   "and a yearly budget for learning. Nice to have: experience with Vue, queues and de-facto standards.")
        for title, text in (portuguese, german):
            self.assertTrue(other_latin_language(title + "\n" + text), title)
            self.assertEqual(prefilter(Vacancy("s", "1", "u", title, description=text), date(2026, 12, 15), 30), "posting language")
        self.assertFalse(other_latin_language(english[0] + "\n" + english[1]))
        self.assertEqual(prefilter(Vacancy("s", "1", "u", english[0], description=english[1]), date(2026, 12, 15), 30), "")
        self.assertFalse(other_latin_language("Desenvolvedor PHP para o time de produto em São Paulo"))  # too short to tell
        russian = "Ищем PHP-разработчика в команду. " * 10 + " ".join(["Laravel, Symfony, de la, en el, der die das"] * 3)
        self.assertFalse(other_latin_language(russian))  # mostly Cyrillic: not this check's business

    def test_ukrainian_text_is_another_language(self):
        ukrainian = ("Ми шукаємо PHP розробника в нашу команду. Ви будете працювати з Laravel та MySQL, "
                     "розвивати наш продукт і допомагати колегам. Що ми пропонуємо: віддалену роботу, гнучкий графік.")
        russian = ("Мы ищем PHP разработчика в нашу команду. Вы будете работать с Laravel и MySQL, "
                   "развивать наш продукт и помогать коллегам. Офис в Київі не нужен, только удалённо.")
        self.assertTrue(non_russian_cyrillic(ukrainian))
        self.assertFalse(non_russian_cyrillic(russian))  # one Ukrainian word in a Russian text
        self.assertFalse(non_russian_cyrillic("PHP розробник"))  # too short to tell
        self.assertEqual(prefilter(Vacancy("s", "1", "u", "PHP Developer", description=ukrainian), date(2026, 12, 15), 30), "posting language")
        self.assertEqual(prefilter(Vacancy("s", "1", "u", "PHP разработчик", description=russian), date(2026, 12, 15), 30), "")

    def test_ukraine_in_a_short_location_line(self):
        for location in ("Ukraine", "Poland, Ukraine", "Europe or Ukraine", "Remote (Kyiv or abroad)", "Львів", "Odesa"):
            self.assertTrue(ukraine_in_location(location), location)
            self.assertEqual(prefilter(Vacancy("s", "1", "u", "PHP dev", location=location), date(2026, 12, 15), 30), "Ukraine")
        long_list = "Albania, Andorra, Austria, Belarus, Belgium, Georgia, Poland, Ukraine"
        for location in (long_list, "Odessa, TX", "Worldwide", ""):
            self.assertFalse(ukraine_in_location(location), location)

    def test_cms_in_the_title_without_a_framework(self):
        today = date(2026, 12, 15)
        for title in ("Senior WordPress Developer", "PHP Developer (Drupal)", "Magento 2 Backend Engineer", "1C-Bitrix developer",
                      "Битрикс24 разработчик", "Shopify + WooCommerce dev", "Craft CMS developer", "TYPO3 PHP Entwickler"):
            self.assertTrue(cms_without_framework(title, "PHP, MySQL, themes and plugins"), title)
            self.assertEqual(prefilter(Vacancy("s", "1", "u", title, description="PHP, MySQL"), today, 30), "CMS, no framework")
        self.assertFalse(cms_without_framework("Senior Craft CMS / PHP Developer", "Craft CMS and Laravel"))
        self.assertFalse(cms_without_framework("Senior PHP Developer", "We also run a WordPress blog"))  # the model decides
        self.assertEqual(prefilter(Vacancy("s", "1", "u", "WordPress + Symfony developer"), today, 30), "")


if __name__ == "__main__":
    unittest.main()
