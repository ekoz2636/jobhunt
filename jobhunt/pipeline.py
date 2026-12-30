"""One pass of the job hunt: fetch, filter, store, assess, decide, export.

Runs unattended from a timer, so no single failure may stop the pass or damage
stored data: every phase catches what it can and reports it in the summary.
"""
import datetime
import fcntl
import re
import shutil
import subprocess
from collections import deque
from collections.abc import Callable, Iterator, Sequence, Set
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field, replace
from pathlib import Path

from jobhunt import assess, export, rules, shadow
from jobhunt.config import Config
from jobhunt.http import Http
from jobhunt.model import Vacancy
from jobhunt.prefilter import prefilter
from jobhunt.profile import ProfileError, load_profile
from jobhunt.sources import AFTER_OTHERS, SOURCES, FetchContext
from jobhunt.store import Store, StoredVacancy
from jobhunt.textutil import dedupe_key

ERROR_LIMIT = 200
PARALLEL_SOURCES = 8  # sources downloaded at the same time; each site still gets one request a second
_SPACE = re.compile(r"\s+")
_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f]")


class AlreadyRunning(Exception):
    pass


@dataclass
class RunSummary:
    fetched: dict[str, int] = field(default_factory=dict)
    errors: dict[str, str] = field(default_factory=dict)
    added: int = 0
    filtered: int = 0
    duplicates: int = 0
    dropped: int = 0  # by the rules switched on in drop_rules
    assessed: int = 0
    accepted: int = 0
    rejected: int = 0
    failed: int = 0
    queued: int = 0
    exported: int = 0


def clean(text: object) -> str:
    """One line, no control characters."""
    return _CONTROL.sub("", _SPACE.sub(" ", str(text))).strip()


def describe_error(exc: BaseException) -> str:
    return clean(f"{type(exc).__name__}: {exc}")[:ERROR_LIMIT]


# ------------------------------------------------------------ fetch and store

def _classify(v: Vacancy, store: Store, cfg: Config, today: datetime.date, cutoff: str) -> tuple[str, str]:
    reason = prefilter(v, today, cfg.max_age_days)
    if reason:
        return "filtered", reason
    if store.has_dedupe_key(dedupe_key(v.company, v.title), cutoff):
        return "duplicate", "та же вакансия уже проверялась"
    return "ready", ""


def _store_vacancy(v: Vacancy, store: Store, cfg: Config, today: datetime.date, cutoff: str,
                   stamp: str, summary: RunSummary) -> None:
    if not v.source_id or not v.title or store.is_known(v.source, v.source_id):
        return
    status, reason = _classify(v, store, cfg, today, cutoff)
    if store.add(v, status, reason, stamp) is None:
        return
    summary.added += 1
    if status == "filtered":
        summary.filtered += 1
    elif status == "duplicate":
        summary.duplicates += 1


def _download(fetch: Callable, ctx: FetchContext, stored: Set[tuple[str, str]]) -> tuple[list[Vacancy], Exception | None]:
    """Everything a source yields, and the exception it ended with, if any. Runs in a thread, away from the store.

    A posting counts as known when it is stored or when this source has already yielded it, as if each
    one were stored at once.
    """
    got: list[Vacancy] = []
    own: set[tuple[str, str]] = set()
    ctx = replace(ctx, is_known=lambda source, source_id: (source, source_id) in stored or (source, source_id) in own)
    try:
        for v in fetch(ctx):
            got.append(v)
            if v.source_id and v.title:
                own.add((v.source, v.source_id))
    except Exception as exc:
        return got, exc
    return got, None


def _fetch_all(cfg: Config, store: Store, http: object, sources: dict, today: datetime.date,
               stamp: str, summary: RunSummary) -> None:
    """Download the sources side by side and store them in the order of the config.

    The order matters: of two copies of a posting the first stored one goes to the model.
    """
    cutoff = (today - datetime.timedelta(days=cfg.max_age_days)).isoformat()

    def store_all(name: str, vacancies: list[Vacancy], failure: Exception | None) -> None:
        summary.fetched[name] = len(vacancies)
        try:
            for v in vacancies:
                try:
                    _store_vacancy(v, store, cfg, today, cutoff, stamp, summary)
                except (AttributeError, TypeError, ValueError) as exc:  # one odd posting, not the source
                    summary.errors.setdefault(name, describe_error(exc))
        except Exception as exc:
            failure = failure or exc
        if failure is not None:
            summary.errors[name] = describe_error(failure)

    names = []
    for name in dict.fromkeys(cfg.sources):
        if name in sources:
            names.append(name)
        else:
            summary.errors[name] = "неизвестный источник"

    def context() -> FetchContext:
        return FetchContext(http, cutoff, store.is_known, telegram_channels=cfg.telegram_channels,
                            today=today.isoformat(), store=store)

    known = store.known_ids()
    with ThreadPoolExecutor(max_workers=PARALLEL_SOURCES) as pool:
        downloads = [(name, pool.submit(_download, sources[name], context(), known))
                     for name in names if name not in AFTER_OTHERS]
        for name, download in downloads:
            store_all(name, *download.result())
    for name in names:
        if name in AFTER_OTHERS:  # in this thread: such a source works with the store itself
            store_all(name, *_download(sources[name], context(), store.known_ids()))


# ------------------------------------------------------------------ assess

def _fit(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError("fit is not a number")
    return max(0, min(100, int(value)))


def _judge(stored: StoredVacancy, facts: dict, cfg: Config, store: Store, stamp: str, summary: RunSummary) -> None:
    try:
        verdict = rules.decide(facts, cfg.salary_min_usd_month, cfg.employment, _fit(facts.get("fit")),
                               cfg.min_fit, cfg.europe_penalty)
        status = "accepted" if verdict.accepted else "rejected"
        store.save_verdict(stored.id, status, verdict.reason, facts, verdict.fit, list(verdict.flags), stamp)
    except Exception as exc:
        store.mark_failed(stored.id)
        summary.failed += 1
        summary.errors.setdefault("failed", describe_error(exc))
        return
    summary.assessed += 1
    if verdict.accepted:
        summary.accepted += 1
    else:
        summary.rejected += 1


def _ask_model(batch: list[StoredVacancy], profile: str, cfg: Config, runner: Callable) -> dict[int, dict]:
    """Assess one batch, retrying once; raises the second failure."""
    try:
        return assess.assess_batch(batch, profile, cfg, runner)
    except Exception:
        return assess.assess_batch(batch, profile, cfg, runner)


def _batches(queue: list[StoredVacancy], size: int, limit: int) -> list[list[StoredVacancy]]:
    size = max(1, size)
    batches = [queue[i:i + size] for i in range(0, len(queue), size)]
    return batches[:limit] if limit > 0 else batches


NO_BATCH_IDS = "ответ модели не содержит ни одной вакансии пачки"
NOT_IN_ANSWER = "в ответе модели нет вакансии"


def _batch_failure(batch: list[StoredVacancy], profile: str, cfg: Config, runner: Callable) -> tuple[dict, str]:
    """(answers, "") for a batch that worked, ({}, description) for a batch that failed."""
    try:
        answers = _ask_model(batch, profile, cfg, runner)
    except Exception as exc:
        return {}, describe_error(exc)
    if not any(stored.id in answers for stored in batch):
        return {}, NO_BATCH_IDS
    return answers, ""


def _mark_batch_failed(batch: list[StoredVacancy], why: str, store: Store, summary: RunSummary) -> None:
    for stored in batch:
        store.mark_failed(stored.id)
        summary.failed += 1
    summary.errors.setdefault("failed", why)


def _judge_batch(batch: list[StoredVacancy], answers: dict[int, dict], cfg: Config, store: Store, stamp: str,
                 summary: RunSummary) -> None:
    for stored in batch:
        if stored.id in answers:
            _judge(stored, answers[stored.id], cfg, store, stamp, summary)
        else:
            store.mark_failed(stored.id)
            summary.failed += 1
            summary.errors.setdefault("failed", NOT_IN_ANSWER)


def _answers(pool: ThreadPoolExecutor, batches: list[list[StoredVacancy]], profile: str, cfg: Config,
             runner: Callable, stopped: Callable[[], bool]) -> Iterator[tuple[list[StoredVacancy], tuple[dict, str]]]:
    """(batch, its outcome) in the order of the queue, with at most llm_parallel batches at the model at a time.

    A new batch is sent only after an earlier outcome was handled, and none once `stopped` says so.
    The threads only talk to the model: the store belongs to the caller's thread.
    """
    left = iter(batches)
    asked: deque = deque()

    def ask() -> None:
        batch = next(left, None)
        if batch is not None:
            asked.append((batch, pool.submit(_batch_failure, batch, profile, cfg, runner)))

    for _ in range(max(1, cfg.llm_parallel)):
        ask()
    while asked:
        batch, outcome = asked.popleft()
        yield batch, outcome.result()
        if not stopped():
            ask()


def _drop_by_rules(queue: list[StoredVacancy], cfg: Config, store: Store, stamp: str,
                   summary: RunSummary) -> list[StoredVacancy]:
    """The queue without the postings that the switched-on rules drop; those are listed on the page as rejected."""
    names = [name for name in cfg.drop_rules if name in shadow.RULES]
    unknown = [name for name in cfg.drop_rules if name not in shadow.RULES]
    if unknown:
        summary.errors["rules"] = "неизвестные имена в drop_rules: " + ", ".join(map(str, unknown))
    left = []
    for stored in queue:
        reason = shadow.dropped_by(stored.vacancy, names)
        if reason:
            store.save_verdict(stored.id, "rejected", reason, {}, 0, [], stamp)
            summary.dropped += 1
        else:
            left.append(stored)
    return left


def _assess_queue(cfg: Config, store: Store, runner: Callable, stamp: str, max_batches: int | None,
                  summary: RunSummary) -> None:
    """Send the queue to the model batch by batch.

    A batch that fails is not judged at once: the next batch tells what it was. If that one fails too,
    the model is unavailable and nothing is marked; if it works, the earlier batch was the problem.
    """
    queue = _drop_by_rules(store.ready(), cfg, store, stamp, summary)
    if not queue:
        return
    try:
        profile = load_profile(cfg.cv_path)
    except ProfileError as exc:
        summary.errors["profile"] = clean(exc)[:ERROR_LIMIT]
        return
    limit = cfg.llm_max_batches if max_batches is None else max_batches
    waiting: tuple[list[StoredVacancy], str] | None = None  # the failed batch and why, until the next one tells
    down = False  # two failures in a row: the model is unavailable, burn nothing and ask no more
    with ThreadPoolExecutor(max_workers=max(1, cfg.llm_parallel)) as pool:
        for batch, (answers, failure) in _answers(pool, _batches(queue, cfg.llm_batch_size, limit), profile, cfg,
                                                  runner, lambda: down):
            if down:  # asked before the outage was clear: an answer is kept, a failure tells nothing new
                if not failure:
                    _judge_batch(batch, answers, cfg, store, stamp, summary)
                continue
            if failure:
                if waiting is not None:
                    summary.errors["model"] = failure
                    down = True
                waiting = (batch, failure)
                continue
            if waiting is not None:  # the model works, so that batch itself was the problem
                _mark_batch_failed(*waiting, store, summary)
                waiting = None
            _judge_batch(batch, answers, cfg, store, stamp, summary)
    if waiting is not None and not down:  # nothing came after it to tell
        summary.errors["model"] = waiting[1]


# ------------------------------------------------------------------ run

def run(cfg: Config, store: Store, http: object, runner: Callable[[str, Config], dict] = assess.run_claude,
        now: datetime.datetime | None = None, sources: dict | None = None,
        max_batches: int | None = None) -> RunSummary:
    now = now or datetime.datetime.now().replace(microsecond=0)
    stamp = now.strftime(export.STORE_TIME_FORMAT)
    summary = RunSummary()
    _fetch_all(cfg, store, http, SOURCES if sources is None else sources, now.date(), stamp, summary)
    try:
        _assess_queue(cfg, store, runner, stamp, max_batches, summary)
    except Exception as exc:  # the store failing while saving, for example: still export what there is
        summary.errors.setdefault("model", describe_error(exc))
    summary.queued = len(store.ready())
    try:
        summary.exported = export.export(store, cfg, now, problem_lines(summary, cfg, store), summary.queued)
    except Exception as exc:
        summary.errors["export"] = describe_error(exc)
    return summary


@contextmanager
def run_lock(cfg: Config) -> Iterator[None]:
    """Hold the lock of a run; AlreadyRunning when another run (or export) has it."""
    cfg.lock_path.parent.mkdir(parents=True, exist_ok=True)
    with open(cfg.lock_path, "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise AlreadyRunning(str(cfg.lock_path)) from None
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def run_locked(cfg: Config, **kw) -> RunSummary:
    """Run once unless another run holds the lock; `http` may be passed in place of a real one."""
    with run_lock(cfg):
        http = kw.pop("http", None) or Http(cfg.user_agent)
        store = Store(cfg.db_path)
        try:
            return run(cfg, store, http, **kw)
        finally:
            store.close()


# ------------------------------------------------------------ presentation

_ERROR_LABELS = (("rules", "Правила"), ("profile", "Профиль"), ("model", "Модель"), ("export", "Выгрузка"))
_FAILED_LABEL = "Сбой проверки"
_PAGE_LABELS = (("rules", "Правила"), ("profile", "Профиль"), ("model", "Модель"), ("failed", _FAILED_LABEL))


def problem_lines(summary: RunSummary, cfg: Config, store: Store) -> list[str]:
    """What went wrong in the run, one line each, for the top of the page."""
    lines = [clean(f"{name}: {summary.errors[name]}") for name in cfg.sources if name in summary.errors]
    lines += [clean(f"{label}: {summary.errors[key]}") for key, label in _PAGE_LABELS if key in summary.errors]
    stuck = store.count_status("error")
    if stuck > 0:
        lines.append(clean(f"Не удалось проверить за три попытки: {stuck}"))
    return lines


def notification_problems(summary: RunSummary, cfg: Config) -> list[str]:
    """Plain sentences about the failures that deserve a notification: not a single board being down."""
    all_boards = bool(cfg.sources) and all(name in summary.errors for name in cfg.sources)
    model = "model" in summary.errors
    lines = []
    if all_boards and model:
        lines.append("Нет связи: не ответили все источники и модель")
    elif all_boards:
        lines.append("Не ответил ни один источник вакансий")
    elif model:
        lines.append("Модель не ответила, проверка вакансий отложена до следующего запуска")
    if "profile" in summary.errors:
        lines.append("Не удалось прочитать резюме, проверка вакансий не выполнена")
    if "export" in summary.errors:
        lines.append("Не удалось записать файл выгрузки")
    return lines


def format_summary(s: RunSummary, cfg: Config) -> str:
    lines = []
    for name in cfg.sources:
        if name in s.errors:
            lines.append(f"{clean(name)}: ошибка: {clean(s.errors[name])}")
        else:
            lines.append(f"{clean(name)}: {s.fetched.get(name, 0)}")
    for key, label in _ERROR_LABELS:
        if key in s.errors:
            lines.append(f"{label}: ошибка: {clean(s.errors[key])}")
    if "failed" in s.errors:
        lines.append(f"{_FAILED_LABEL}: {clean(s.errors['failed'])}")
    if s.dropped:
        lines.append(f"Отсеяно правилами до модели: {s.dropped}")
    lines += [
        f"Новых: {s.added}, отфильтровано локально: {s.filtered}, дубликатов: {s.duplicates}",
        f"Проверено: {s.assessed} (принято {s.accepted}, отклонено {s.rejected}), с ошибкой: {s.failed}",
        f"В очереди: {s.queued}",
    ]
    if "export" not in s.errors:
        lines.append(f"Файл: {cfg.out_dir / 'vacancies.html'} (новых вакансий: {s.exported})")
    return "\n".join(lines)


def notify(accepted: int, path: Path, enabled: bool = True, which: Callable = shutil.which,
           run: Callable = subprocess.run, problems: Sequence[str] = ()) -> bool:
    """Show a desktop notification; True when one was attempted. Failures are ignored."""
    if (accepted <= 0 and not problems) or not enabled:
        return False
    tool = which("notify-send")
    if not tool:
        return False
    lines = []
    if accepted > 0:
        lines.append(f"Новых вакансий: {accepted}")
    lines.extend(problems)
    lines.append(f"Подробности: {path}" if problems else str(path))
    try:
        run([tool, "jobhunt", "\n".join(lines)], check=False, timeout=10)
    except Exception:
        pass
    return True
