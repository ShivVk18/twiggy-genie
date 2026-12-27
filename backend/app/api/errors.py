"""Every error the HTTP API answers with, in one form: a code for programs, a sentence for people.

`detail` repeats it, because that is where FastAPI puts it and some clients look there.
"""

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.applications import Starlette
from starlette.exceptions import HTTPException as AnyHTTPException

from app.services.errors import AppError

# For errors that the framework raises by itself.
STANDARD = {
    400: ("BAD_REQUEST", "The request could not be read"),
    401: ("NOT_SIGNED_IN", "Please sign in to continue"),
    403: ("FORBIDDEN", "You do not have access to this"),
    404: ("NOT_FOUND", "The page or resource you asked for does not exist"),
    405: ("METHOD_NOT_ALLOWED", "This address does not support that type of request"),
}
SERVER_ERROR = ("SERVER_ERROR", "Something went wrong on our side. Please try again")


class Refused(HTTPException):
    """An error of the API itself. Those of the business rules are AppError."""

    def __init__(
        self, status: int, code: str, message: str, headers: dict[str, str] | None = None
    ) -> None:
        super().__init__(status, message, headers)
        self.code = code


def _answer(status: int, code: str, message: str, headers=None, detail=None) -> JSONResponse:
    if not message.endswith((".", "!", "?")):
        message += "."
    body = {"code": code, "message": message, "detail": detail or message}
    return JSONResponse(body, status_code=status, headers=headers)


def app_error(_: Request, error: AppError) -> JSONResponse:
    return _answer(error.status, error.code, error.message)


def http_error(_: Request, error: AnyHTTPException) -> JSONResponse:
    if isinstance(error, Refused):
        code, message = error.code, error.detail
    else:
        code, message = STANDARD.get(error.status_code, SERVER_ERROR)
    return _answer(error.status_code, code, message, error.headers)


def validation_error(_: Request, error: RequestValidationError) -> JSONResponse:
    """FastAPI's default answer repeats the input, which could be a password. This one does not."""
    problems = [{key: e[key] for key in ("type", "loc", "msg")} for e in error.errors()]
    first = problems[0]
    if first["type"] == "json_invalid":
        message = "The request is not valid JSON"
    else:
        names = [str(part) for part in first["loc"][1:] if isinstance(part, str)]
        what = first["msg"].removeprefix("Value error, ")
        message = f"Please check {names[-1].replace('_', ' ')}: {what}" if names else what
    return _answer(422, "INVALID_REQUEST", message, detail=problems)


def server_error(_: Request, __: Exception) -> JSONResponse:
    """Says nothing about the cause. The server still logs it, with its traceback."""
    return _answer(500, *SERVER_ERROR)


def add_errors(app: FastAPI, mounted: Starlette) -> None:
    app.add_exception_handler(AppError, app_error)
    app.add_exception_handler(RequestValidationError, validation_error)
    app.add_exception_handler(AnyHTTPException, http_error)
    app.add_exception_handler(Exception, server_error)
    # An address that no route has ends in the app mounted at "/".
    mounted.add_exception_handler(AnyHTTPException, http_error)
