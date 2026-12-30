import datetime
import re
import unicodedata

from jobhunt.model import Vacancy

# "PHP" is also the Philippine peso code: cut such amounts out before searching.
# Matches PHP + thousands-separated number, 4+ digit number, or number with "k".
# A version like "PHP 8.4" or "PHP 8" is deliberately not matched.
_PESO_AMOUNT = re.compile(
    r"\bphp\s*(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d{4,}(?:\.\d+)?|\d+(?:\.\d+)?k\b)",
    re.IGNORECASE,
)
_PHP_WORD = re.compile(r"\bphp", re.IGNORECASE)
_FRAMEWORKS = re.compile(
    r"\b(?:laravel|symfony|yii2?|codeigniter|cakephp|laminas|zend|phalcon)\b",
    re.IGNORECASE,
)
# Postings written mostly in another script (Japanese, Chinese, Korean, Arabic...) address a local market.
# A stray kanji or Greek letter in an English text stays far below the share: postings fall on 0-1% or 50-95%.
_READABLE_SCRIPTS = frozenset({"LATIN", "CYRILLIC", "GEORGIAN"})
FOREIGN_SCRIPT_SHARE = 0.3
NO_STACK = "не тот стек"  # neither PHP, nor full-stack TypeScript, nor Go
_JUNIOR = re.compile(r"\b(?:junior|intern|internship|trainee|entry[- ]level)\b", re.IGNORECASE)

# A posting in Latin script that is not English: the common words of other languages outnumber the English ones.
# On the stored postings English texts carry 15-30% of these English words and German, French, Spanish,
# Portuguese, Italian or Dutch ones 0-8% of them against 10-30% of their own; mixed postings go to the model.
_ENGLISH_WORDS = frozenset("the and of to for with you we our are will your this that have from at by be can it or who".split())
_OTHER_WORDS = frozenset("""
    de da do das dos em para com uma um que os na no ao pela pelo você sua seu mais ou ser nossa nosso como
    la el los las y en con una del por es tu su nuestro nuestra se al
    der die und mit für zu ist wir sie ein eine von den im auf bei dich du unser unsere oder sind wird werden auch nicht
    le les et des du pour avec une vous nous dans sur au aux votre notre qui
    il di per che della gli sono siamo nel nella
    het een en van voor met je wij ons onze op te bij zijn naar
""".split()) - _ENGLISH_WORDS
MIN_LATIN_WORDS = 40
OTHER_TO_ENGLISH = 2
_WORD = re.compile(r"[^\W\d_]+")
# Russian has none of the letters і ї є ґ ў and the like: Ukrainian texts carry 7-9% of them, Russian ones none.
_RUSSIAN_LETTERS = frozenset("абвгдеёжзийклмнопрстуфхцчшщъыьэюя")
MIN_CYRILLIC_LETTERS = 50
NON_RUSSIAN_SHARE = 0.02
# Ukraine in a short location line ties the company to it; a long list of countries open to the role does not.
_UKRAINE = re.compile(r"ukrain|україн|украин|kyiv|kiev|київ|киев|lviv|львів|львов|kharkiv|kharkov|харків|харьков"
                      r"|\bodesa\b|одес", re.IGNORECASE)
MAX_LOCATION_PLACES = 3
_CMS = re.compile(r"\b(?:wordpress|woocommerce|drupal|joomla|bitrix\w*|битрикс\w*|craft\s*cms|typo3|modx|magento"
                  r"|adobe\s+commerce|shopify|prestashop|opencart|shopware)\b", re.IGNORECASE)


def mentions_php(text: str) -> bool:
    cleaned = _PESO_AMOUNT.sub(" ", text)
    return bool(_PHP_WORD.search(cleaned) or _FRAMEWORKS.search(cleaned))


_FULLSTACK = re.compile(r"\bfull[\s-]?stack|\bфул+[\s-]?ст[еэ]к", re.IGNORECASE)
_TYPESCRIPT = re.compile(r"\btypescript|\bnode\.?\s?js\b|\bnest\.?js\b", re.IGNORECASE)
_GOLANG = re.compile(r"\bgolang", re.IGNORECASE)
# The language, not the verb: a capital "Go" that no "to", "live" and the like follows (Go-To-Market, Go live).
_GO_WORD = r"(?<![\w-])(?:Go|GO)(?![\w'’!])(?![\s-]*(?i:to|live|beyond|above|ahead|further|for|through|green|team)\b)"
_GO_TITLE = re.compile(_GO_WORD)
# In running text a sentence may start with the verb: there "Go" must stand in a list or next to a word about code.
_GO_TEXT = re.compile(
    r"(?:(?:[,/(•]|\b(?i:in|with|using|know|learn|learning|use|or|and|на|изучить|освоить|и|или))\s*)" + _GO_WORD
    + r"|" + _GO_WORD + r"(?=\s*[,/)]|\s+(?i:developer|engineer|backend|services?|microservices|language|experience)\b)")
# Go only in the text: the title must be a developer's, not an administrator's, an analyst's or a manager's.
_BACKEND_TITLE = re.compile(r"develop|engineer|programmer|architect|tech(?:nical)?\s?lead|backend|разработ|программист"
                            r"|бэк[еэ]нд|бек[еэ]нд|техлид|тимлид", re.IGNORECASE)
_OTHER_TITLE = re.compile(r"\bsre\b|reliability|devops|devsecops|infrastructure|security|\bdata\b|front[\s-]?end|фронт[еэ]нд"
                          r"|\bqa\b|\btest|mobile|android|\bios\b|support|sales|solutions?\b|network|systems? engineer"
                          r"|manager|machine learning|\bml\b|research", re.IGNORECASE)
LEARN_DISTANCE = 150  # characters around "Go" where such a sign counts
# Signs that people without Go experience are welcome; the model reads the text and decides.
_LEARN = re.compile(
    r"\blearn(?:ing)?\b|\btransition|\bramp[\s-]?up|\bpick(?:ing)? up\b|\bnice[\s-]to[\s-]have|\ba plus\b|\bbonus\b"
    r"|\bpreferred\b|\bbasic\b|\bfamiliar|\bnot required|\bno (?:prior|previous) |\bor (?:a )?(?:similar|comparable|another|other)\b"
    r"|\bsimilar language|\bизуч|\bосво|\bпереход|\bперейти|\bпереучи|\bбазов|\bбудет плюсом|\bжелани|\bготовност",
    re.IGNORECASE)


def mentions_fullstack_ts(title: str, description: str) -> bool:
    """A full-stack role and TypeScript (or Node.js), at least one of the two in the title."""
    text = title + "\n" + description
    return bool((_FULLSTACK.search(title) and _TYPESCRIPT.search(text))
                or (_TYPESCRIPT.search(title) and _FULLSTACK.search(text)))


def mentions_go(title: str, description: str) -> bool:
    """Go in the title, or a developer role with Go in the text next to a sign that it may be learned on the job."""
    if _GOLANG.search(title) or _GO_TITLE.search(title):
        return True
    if not _BACKEND_TITLE.search(title) or _OTHER_TITLE.search(title):
        return False
    return any(_LEARN.search(description[max(0, m.start() - LEARN_DISTANCE):m.end() + LEARN_DISTANCE])
               for pattern in (_GOLANG, _GO_TEXT) for m in pattern.finditer(description))


def _script(char: str) -> str:
    return unicodedata.name(char, "").split(" ", 1)[0]


def foreign_script_share(text: str) -> float:
    """The share of letters outside Latin, Cyrillic and Georgian script; 0 when there are no letters."""
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return 0.0
    foreign = sum(1 for c in letters if _script(c) not in _READABLE_SCRIPTS)
    return foreign / len(letters)


def other_latin_language(text: str) -> bool:
    """True when a text written mostly in Latin script is clearly in a language other than English."""
    words = _WORD.findall(text.lower())
    latin = [w for w in words if _script(w[0]) == "LATIN"]
    if len(latin) < MIN_LATIN_WORDS or 2 * len(latin) <= len(words):
        return False
    english = sum(1 for w in latin if w in _ENGLISH_WORDS)
    other = sum(1 for w in latin if w in _OTHER_WORDS)
    return other > OTHER_TO_ENGLISH * max(english, 1)


def non_russian_cyrillic(text: str) -> bool:
    """True when the Cyrillic part of a text is Ukrainian (or another language that is not Russian)."""
    cyrillic = [c for c in text.lower() if c.isalpha() and _script(c) == "CYRILLIC"]
    if len(cyrillic) < MIN_CYRILLIC_LETTERS:
        return False
    other = sum(1 for c in cyrillic if c not in _RUSSIAN_LETTERS)
    return other >= NON_RUSSIAN_SHARE * len(cyrillic)


def ukraine_in_location(location: str) -> bool:
    places = len(re.split(r"[,;]", location))
    return places <= MAX_LOCATION_PLACES and _UKRAINE.search(location) is not None


def cms_without_framework(title: str, description: str) -> bool:
    """A CMS or a shop platform in the title and no PHP framework anywhere: a CMS role."""
    return _CMS.search(title) is not None and not _FRAMEWORKS.search(title + "\n" + description)


def prefilter(v: Vacancy, today: datetime.date, max_age_days: int) -> str:
    """Return "" if the vacancy passes, otherwise the rejection reason."""
    # Tags do not count.
    if not (mentions_php(v.title) or mentions_php(v.description) or mentions_fullstack_ts(v.title, v.description)
            or mentions_go(v.title, v.description)):
        return NO_STACK
    if v.posted_at:
        try:
            posted = datetime.date.fromisoformat(v.posted_at)
        except ValueError:
            posted = None
        if posted is not None and (today - posted).days > max_age_days:
            return f"старше {max_age_days} дней"
    text = v.title + "\n" + v.description
    if foreign_script_share(text) >= FOREIGN_SCRIPT_SHARE or other_latin_language(text) or non_russian_cyrillic(text):
        return "язык вакансии"
    if ukraine_in_location(v.location):
        return "Украина"
    if _JUNIOR.search(v.title):
        return "junior"
    if cms_without_framework(v.title, v.description):
        return "CMS, не фреймворк"
    return ""
