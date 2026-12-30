import tomllib
from dataclasses import dataclass
from pathlib import Path

from jobhunt.filters import MOVED_KEYS, Filters, SettingsError, read_filters


@dataclass(frozen=True, kw_only=True)
class Config(Filters):
    """The filters of filters.toml and the technical settings of config.toml."""
    root: Path
    db_path: Path
    out_dir: Path
    llm_cwd: Path
    lock_path: Path
    cv_path: Path
    sources: tuple[str, ...]
    llm_command: str
    llm_model: str
    llm_effort: str
    llm_batch_size: int
    llm_max_batches: int
    llm_timeout_sec: int
    user_agent: str
    telegram_channels: tuple[str, ...] = ()  # public channels read through t.me/s/<channel>
    llm_parallel: int = 1  # batches the model reads at the same time


def load(path: Path, filters_path: Path | None = None) -> Config:
    """Read config.toml and the filters; without filters_path they are filters.toml in the same directory."""
    path = Path(path)
    with path.open("rb") as f:
        data = tomllib.load(f)
    moved = sorted(MOVED_KEYS & data.keys())
    if moved:
        raise SettingsError(f"{path}: these settings belong in filters.toml now: {', '.join(moved)}")
    filters = read_filters(filters_path or path.with_name("filters.toml"))
    llm = data["llm"]
    root = path.resolve().parent
    return Config(
        **filters,
        root=root,
        db_path=root / "var" / "jobhunt.sqlite3",
        out_dir=root / "out",
        llm_cwd=root / "var" / "llm",
        lock_path=root / "var" / "run.lock",
        cv_path=Path(data["cv_path"]),
        sources=tuple(data["sources"]),
        llm_command=llm["command"],
        llm_model=llm["model"],
        llm_effort=llm["effort"],
        llm_batch_size=int(llm["batch_size"]),
        llm_max_batches=int(llm["max_batches_per_run"]),
        llm_timeout_sec=int(llm["timeout_sec"]),
        user_agent=data["user_agent"],
        telegram_channels=tuple(data.get("telegram_channels", ())),
        llm_parallel=int(llm.get("parallel_batches", 1)),
    )
