import tomllib
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Config:
    root: Path
    db_path: Path
    out_dir: Path
    llm_cwd: Path
    lock_path: Path
    cv_path: Path
    max_age_days: int
    salary_min_usd_month: int
    employment: tuple[str, ...]
    sources: tuple[str, ...]
    llm_command: str
    llm_model: str
    llm_effort: str
    llm_batch_size: int
    llm_max_batches: int
    llm_timeout_sec: int
    user_agent: str
    allowed_countries: tuple[str, ...] = ()  # empty: the model is told any country
    telegram_channels: tuple[str, ...] = ()  # public channels read through t.me/s/<channel>
    min_fit: int = 0  # a fit below it is a rejection, and such a posting is never on the page
    europe_penalty: int = 0  # points of fit a role limited to Europe loses
    drop_rules: tuple[str, ...] = ()  # names from shadow.RULES that drop postings before the model
    candidate_notes: tuple[str, ...] = ()  # facts about the candidate the CV does not tell, for the prompt
    llm_parallel: int = 1  # batches the model reads at the same time


def load(path: Path) -> Config:
    path = Path(path)
    with path.open("rb") as f:
        data = tomllib.load(f)
    llm = data["llm"]
    root = path.resolve().parent
    return Config(
        root=root,
        db_path=root / "var" / "jobhunt.sqlite3",
        out_dir=root / "out",
        llm_cwd=root / "var" / "llm",
        lock_path=root / "var" / "run.lock",
        cv_path=Path(data["cv_path"]),
        max_age_days=int(data["max_age_days"]),
        salary_min_usd_month=int(data["salary_min_usd_month"]),
        employment=tuple(data["employment"]),
        sources=tuple(data["sources"]),
        llm_command=llm["command"],
        llm_model=llm["model"],
        llm_effort=llm["effort"],
        llm_batch_size=int(llm["batch_size"]),
        llm_max_batches=int(llm["max_batches_per_run"]),
        llm_timeout_sec=int(llm["timeout_sec"]),
        user_agent=data["user_agent"],
        allowed_countries=tuple(data.get("allowed_countries", ())),
        telegram_channels=tuple(data.get("telegram_channels", ())),
        min_fit=int(data.get("min_fit", 0)),
        europe_penalty=int(data.get("europe_penalty", 0)),
        drop_rules=tuple(data.get("drop_rules", ())),
        candidate_notes=tuple(data.get("candidate_notes", ())),
        llm_parallel=int(llm.get("parallel_batches", 1)),
    )
