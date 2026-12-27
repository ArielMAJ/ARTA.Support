import logging
import sys
import time

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from loguru import logger
from starlette.exceptions import HTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from src.config.env import Config
from src.entrypoints import monitoring, tickets
from src.exceptions import errors
from src.services import jira, mail
from src.services.files import MAX_BYTES

logger.remove()
logging.getLogger("httpx").setLevel(logging.WARNING)
# `diagnose` would write the values of the variables, which can be of people
logger.add(sys.stderr, level=Config.LOG_LEVEL, diagnose=False, backtrace=False)

MAX_JSON = 512 * 1024


class Protection:
    """The size of what arrives, and a line in the log without what people wrote."""

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        began, status, size, has_answered = time.monotonic(), 500, 0, False
        allowed = MAX_JSON + (MAX_BYTES if request.url.path == "/files" else 0)

        async def count() -> Message:
            """Counts what arrives, as the size that a request says can be a lie."""
            nonlocal size
            message = await receive()
            size += len(message.get("body", b""))
            if size > allowed:
                raise HTTPException(413)
            return message

        async def answer(message: Message) -> None:
            nonlocal status, has_answered
            if message["type"] == "http.response.start":
                has_answered, status = True, message["status"]
                message.setdefault("headers", []).append(
                    (b"cache-control", b"no-store")
                )
            await send(message)

        try:
            await self.app(scope, count, answer)
        except Exception as error:
            if has_answered:
                raise
            await errors.on_surprise(request.method, error)(scope, receive, answer)
        finally:
            spent = (time.monotonic() - began) * 1000
            route = getattr(scope.get("route"), "path", "?")
            logger.info(f"{request.method} {route} {status} {spent:.0f}ms")


def get_app() -> FastAPI:
    # Only other services call this one, never a browser, so it has no CORS headers
    app = FastAPI(
        title="ARTA.Support",
        version=Config.VERSION,
        openapi_url="/openapi.json" if Config.ENABLE_DOCS else None,
    )
    app.add_middleware(Protection)
    app.add_exception_handler(errors.ApiError, errors.on_api_error)
    app.add_exception_handler(RequestValidationError, errors.on_wrong_input)
    app.add_exception_handler(HTTPException, errors.on_http_error)
    app.include_router(monitoring.router)
    app.include_router(tickets.router)
    if not Config.PROJECTS:
        logger.error("PROJECTS is missing, so nobody can use this service")
    if not jira.is_on():
        logger.warning("Without the settings of Jira, the tickets stay only here")
    if not mail.is_on():
        logger.warning("Without the settings of ARTA.Notifications, no email is sent")
    return app
