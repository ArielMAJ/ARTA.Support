"""Every refusal has a code, which the project translates for its people."""

from fastapi import Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from loguru import logger
from starlette.exceptions import HTTPException


class ApiError(Exception):
    status = 400
    code = "BAD_REQUEST"
    message = "This request is not valid."

    def __init__(
        self,
        message: str | None = None,
        *,
        code: str | None = None,
        status: int | None = None,
        **details: object,
    ):
        self.message = message or self.message
        self.code = code or self.code
        self.status = status or self.status
        self.details = details
        super().__init__(self.message)


class WrongKey(ApiError):
    status, code, message = 401, "WRONG_KEY", "This key is not of any project."


class NotFound(ApiError):
    """The same for what doesn't exist and for what is of someone else."""

    status, code, message = 404, "NOT_FOUND", "There is nothing here."


class Closed(ApiError):
    status, code = 409, "TICKET_CLOSED"
    message = "This ticket ended. Open another one."


class TooMany(ApiError):
    status, code, message = 429, "TOO_MANY_REQUESTS", "Too many for one day."


class Unavailable(ApiError):
    status, code = 503, "UNAVAILABLE"
    message = "This is not available now. Try again soon."


def answer(error: ApiError) -> JSONResponse:
    body = {"code": error.code, "message": error.message, **error.details}
    headers = {"Cache-Control": "no-store"}
    if seconds := error.details.get("seconds"):
        headers["Retry-After"] = str(seconds)
    return JSONResponse(
        {"error": jsonable_encoder(body)}, error.status, headers=headers
    )


async def on_api_error(_: Request, error: ApiError) -> JSONResponse:
    return answer(error)


async def on_wrong_input(_: Request, error: RequestValidationError) -> JSONResponse:
    """Says which fields are wrong, without repeating what was sent."""
    fields = {
        ".".join(str(part) for part in problem["loc"][1:]): problem["type"]
        for problem in error.errors()
    }
    # The errors of our own checks have a code of their own
    own = next(
        (
            str(problem["ctx"]["error"])
            for problem in error.errors()
            if "error" in problem.get("ctx", {})
        ),
        "",
    )
    code = own if own.isupper() and " " not in own else "WRONG_INPUT"
    return answer(ApiError("Check the fields.", code=code, status=422, fields=fields))


async def on_http_error(_: Request, error: HTTPException) -> JSONResponse:
    if error.status_code == 404:
        return answer(NotFound())
    if error.status_code == 413:
        return answer(ApiError("This is too large.", code="TOO_LARGE", status=413))
    return answer(ApiError(status=error.status_code))


def on_surprise(route: str, error: Exception) -> JSONResponse:
    # Without the message of the error, which can have what people wrote
    logger.opt(exception=error).error(f"{route} failed")
    return answer(
        ApiError("Something went wrong. Try again.", code="UNEXPECTED", status=500)
    )
