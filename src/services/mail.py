"""The email to who takes care of the support, which ARTA.Notifications sends."""

import httpx
from loguru import logger

from src.config.env import Config
from src.config.projects import Project

_client = httpx.AsyncClient(
    transport=httpx.AsyncHTTPTransport(retries=2),
    # It waits for the mail server
    timeout=25,
)


def is_on() -> bool:
    return bool(Config.NOTIFICATIONS_URL and Config.NOTIFICATIONS_API_KEY)


async def report(
    project: Project,
    *,
    key: str,
    subject: str,
    title: str,
    text: str,
    rows: list[tuple[str, str]],
    jira_key: str | None,
) -> bool:
    body: dict = {
        "sender": f"Suporte {project.name}",
        "subject": subject[:200],
        "title": title[:200],
        "text": text[:1000],
        "language": "pt-BR",
        "idempotency_key": key,
    }
    if Config.REPORTS_TO:
        body["to"] = Config.REPORTS_TO
    if rows:
        shown = [(name, value) for name, value in rows if value][:30]
        body["parts"] = [{"title": "Quem abriu", "rows": shown}]
    if jira_key and Config.JIRA_SITE:
        body |= {
            "link": f"{Config.JIRA_SITE}/browse/{jira_key}",
            "button": f"Abrir {jira_key} no Jira",
        }
    headers = {"API-KEY": Config.NOTIFICATIONS_API_KEY}
    if Config.NOTIFICATIONS_BYPASS_SECRET:
        headers["x-vercel-protection-bypass"] = Config.NOTIFICATIONS_BYPASS_SECRET
    try:
        url = f"{Config.NOTIFICATIONS_URL}/reports"
        response = await _client.post(url, json=body, headers=headers)
    except httpx.HTTPError as error:
        logger.error(f"ARTA.Notifications failed: {type(error).__name__}")
        return False
    if not response.is_success:
        logger.error(f"ARTA.Notifications answered {response.status_code}")
    return response.is_success
