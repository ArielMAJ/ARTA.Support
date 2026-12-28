"""Everything that changes between one environment and another."""

import os

from sqlalchemy import URL, AsyncAdaptedQueuePool, NullPool
from sqlalchemy.engine import make_url

from src.config.projects import read_projects


def _text(name: str, default: str = "") -> str:
    return os.getenv(name, "").strip() or default


def _is_on(name: str, default: bool = False) -> bool:
    return _text(name, str(default)).lower() == "true"


def _database_url() -> URL:
    """`DATABASE_URL` is what Neon fills in on Vercel. The rest is for Docker."""
    if whole := _text("DATABASE_URL"):
        url = make_url(whole).set(drivername="postgresql+asyncpg")
        # asyncpg has other names for the options of libpq
        needs_tls = url.query.get("sslmode", "disable") != "disable"
        return url.set(query={"ssl": "require"} if needs_tls else {})
    return URL.create(
        "postgresql+asyncpg",
        username=_text("POSTGRES_USER", "postgres"),
        password=_text("POSTGRES_PASSWORD", "postgres"),
        host=_text("POSTGRES_HOST", "localhost"),
        port=int(_text("POSTGRES_PORT", "5432")),
        database=_text("POSTGRES_DATABASE", "support"),
    )


class Config:
    VERSION = "0.1.0"

    HOST = _text("APPLICATION_HOST", "127.0.0.1")
    PORT = int(_text("APPLICATION_PORT", "3000"))
    RELOAD = _is_on("RELOAD")
    LOG_LEVEL = _text("LOG_LEVEL", "INFO")
    ENABLE_DOCS = _is_on("ENABLE_DOCS")

    DATABASE_URL = _database_url()
    # False on Vercel, where each instance is short and Neon has its own pool
    POOLING = _is_on("DATABASE_ENABLE_CONNECTION_POOLING", True)
    ENGINE_ARGS: dict = {
        "pool_pre_ping": True,
        **(
            {"poolclass": AsyncAdaptedQueuePool, "pool_size": 5, "max_overflow": 10}
            if POOLING
            else {
                "poolclass": NullPool,
                # The pool of Neon gives the same connection to many, one at a time
                "connect_args": {
                    "statement_cache_size": 0,
                    "prepared_statement_cache_size": 0,
                    "prepared_statement_name_func": lambda: "",
                },
            }
        ),
    }

    PROJECTS = read_projects(_text("PROJECTS"))

    # Where the API of Jira is. A token with scopes needs the id of the site in it:
    # https://api.atlassian.com/ex/jira/{id}
    JIRA_URL = _text("JIRA_URL").rstrip("/")
    # Where people open it, for the links
    JIRA_SITE = _text("JIRA_SITE").rstrip("/")
    JIRA_EMAIL = _text("JIRA_EMAIL")
    JIRA_API_TOKEN = _text("JIRA_API_TOKEN")
    JIRA_KIND = _text("JIRA_KIND", "Task")
    """The type of the items that it creates there"""

    # The emails to who takes care of the support (ARTA.Notifications)
    NOTIFICATIONS_URL = _text("NOTIFICATIONS_URL").rstrip("/")
    NOTIFICATIONS_API_KEY = _text("NOTIFICATIONS_API_KEY")
    NOTIFICATIONS_BYPASS_SECRET = _text("NOTIFICATIONS_BYPASS_SECRET")
    # Who gets them. ARTA.Notifications has to allow it, and has its own too
    REPORTS_TO = _text("REPORTS_TO")
