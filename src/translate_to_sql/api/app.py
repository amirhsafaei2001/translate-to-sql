"""Routes of API version 1. Every one of them only calls the shared service."""

import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException

from translate_to_sql.config import database_name
from translate_to_sql.database.schema import DatabaseError
from translate_to_sql.engine import rejection
from translate_to_sql.language.locale import t
from translate_to_sql.language.model import ModelError
from translate_to_sql.mcp_server.server import create_server
from translate_to_sql.security import Limits, QueryFailed, QueryRejected, Reason, statements
from translate_to_sql.service import Busy, Service, UnknownModel

from .guard import MAX_BODY, Guard, error_body, internal
from .models import (
    CheckBody,
    ErrorBody,
    HealthBody,
    LimitsBody,
    ProposalBody,
    QueryRequest,
    QuestionRequest,
    ResultBody,
    SchemaBody,
    SettingsBody,
    SettingsRequest,
    StatementBody,
)
from .stream import stages

logger = logging.getLogger("translate_to_sql.api")

WEB = Path(__file__).resolve().parents[3] / "web"

ABOUT = """\
Turns questions in Persian or English into safe SQL for SQLite, PostgreSQL or MySQL, and runs it.

The usual way: `POST /v1/questions`, show the preview, then `POST /v1/queries/run` with the same
`sql` and `params`. Every run repeats all checks, and only one `SELECT` is possible.

A question without a SQL answer (vague, refused or unsupported) is not an HTTP error: the reply is
200 with the matching `kind`. Errors always look like `{"error": {"code", "message"}}`.

Messages follow `Accept-Language` (`fa` or `en`); without it, the language of the question.
"""
DESCRIPTIONS = {
    403: "Foreign address, or SQL that is not allowed (not_select, multiple_statements, forbidden_*)",
    413: "The body is too large (too_large)",
    415: "The body is not JSON (json_only)",
    422: "Wrong input (invalid_request, syntax, parameters, query_failed, ...)",
    429: "Too many requests at once (busy)",
    503: "Database or model unavailable (database_unavailable, model_unavailable)",
    504: "The query reached its time limit (timeout)",
}
FORBIDDEN = {
    Reason.NOT_SELECT,
    Reason.MULTIPLE_STATEMENTS,
    Reason.FORBIDDEN_DATA,
    Reason.FORBIDDEN_FUNCTION,
    Reason.FORBIDDEN_ACTION,
}


def _errors(*codes: int) -> dict:
    return {c: {"model": ErrorBody, "description": DESCRIPTIONS[c]} for c in (403, *codes)}


def create_app(service: Service) -> FastAPI:
    # The same server also speaks MCP, at /mcp, behind the same guard.
    mcp = create_server(service)
    mcp_routes = mcp.streamable_http_app(max_request_body_size=MAX_BODY).routes

    @asynccontextmanager
    async def lifespan(_):
        async with mcp.session_manager.run():
            yield

    # The built-in documentation pages load scripts from other sites, so they stay off.
    app = FastAPI(
        title="Translate To SQL", version="1.0.0", description=ABOUT,
        openapi_url="/v1/openapi.json", docs_url=None, redoc_url=None, lifespan=lifespan,
    )  # fmt: skip
    _add_error_handlers(app)

    def limits() -> Limits:
        return service.engine.gate.limits

    @app.get("/v1/health", summary="State of the prerequisites", tags=["information"], responses=_errors())
    def health() -> HealthBody:
        """Checks the database, Ollama and the model, and says what to do."""
        found = service.health()
        return HealthBody(
            status="ok" if all(c.ok for c in found.checks) else "problem",
            checks=[CheckBody(**vars(c)) for c in found.checks],
            models=list(found.models),
        )

    @app.get("/v1/schema", summary="Readable structure of the database", tags=["information"], responses=_errors(503))
    def schema() -> SchemaBody:
        """Only the tables and columns that may be read."""
        return SchemaBody.of(service)

    @app.post("/v1/questions", summary="Question to SQL", tags=["questions"],
              responses=_errors(413, 415, 422, 429, 503, 504))  # fmt: skip
    def ask(body: QuestionRequest) -> ProposalBody:
        """Gives a full preview. Only when the preview is off in the settings and nothing is in
        doubt does the query run at once and fill `result`. A local model may need over a minute."""
        proposal, result = service.ask(body.question, body.clarification, preview=body.preview)
        return ProposalBody.of(proposal, limits(), result)

    @app.post("/v1/questions/stream", summary="Question to SQL, stage by stage", tags=["questions"],
              response_class=StreamingResponse,
              responses=_errors(413, 415, 422) | {200: {
                  "description": "One JSON object with a stage per line",
                  "content": {"application/x-ndjson": {"example": '{"stage": "reading"}'}},
              }})  # fmt: skip
    def ask_in_stages(body: QuestionRequest) -> StreamingResponse:
        """Like `/v1/questions`, but every stage is reported when it starts:
        checking, waiting, reading, writing, matching, correcting, validating, running.
        The last line is `{"stage": "done", "response": ...}` or `{"stage": "error", "error": ...}`.
        Closing the connection also stops the model."""

        def work(watch):
            proposal, result = service.ask(
                body.question, body.clarification, preview=body.preview, watch=watch
            )
            return ProposalBody.of(proposal, limits(), result).model_dump()

        def describe(error: Exception) -> dict:
            known = _describe(error)
            if known is None:
                logger.error("unexpected %s", type(error).__name__)
                return error_body("internal", internal())
            return error_body(*known[1:])

        return StreamingResponse(stages(work, describe), media_type="application/x-ndjson")

    @app.post("/v1/queries/validate", summary="Check and explain SQL", tags=["queries"],
              responses=_errors(413, 415, 422, 503))  # fmt: skip
    def validate(body: QueryRequest) -> ProposalBody:
        """Checks and explains edited or own SQL without running it."""
        return ProposalBody.of(service.engine.inspect(body.sql, body.params), limits())

    @app.post("/v1/queries/run", summary="Run a SELECT safely", tags=["queries"],
              responses=_errors(413, 415, 422, 429, 503, 504))  # fmt: skip
    def run(body: QueryRequest) -> ResultBody:
        """Repeats every check, then runs the query."""
        return ResultBody.of(service.run(body.sql, body.params))

    def settings_body() -> SettingsBody:
        s = service.settings
        return SettingsBody(
            preview=s.preview,
            model=s.model,
            database=database_name(s),
            limits=LimitsBody(seconds=s.max_seconds, rows=s.max_rows),
            statements=[StatementBody(**vars(p)) for p in statements.POLICIES.values()],
            statements_locked=True,
        )

    @app.get("/v1/settings", summary="Settings", tags=["settings"], responses=_errors())
    def settings() -> SettingsBody:
        """Settings and security state, including which SQL statements are enabled and locked."""
        return settings_body()

    @app.patch("/v1/settings", summary="Change settings", tags=["settings"],
               responses=_errors(413, 415, 422, 503))  # fmt: skip
    def change(body: SettingsRequest) -> SettingsBody:
        """Only the preview and the model can change. They are saved in the settings file."""
        service.change(preview=body.preview, model=body.model)
        return settings_body()

    app.router.routes.extend(mcp_routes)
    # The web page is only files. It uses this API like any other program.
    app.mount("/", StaticFiles(directory=WEB, html=True))
    app.add_middleware(Guard)
    return app


def _add_error_handlers(app: FastAPI) -> None:
    def reply(status: int, code: str, message: str, details: list | None = None) -> JSONResponse:
        return JSONResponse(error_body(code, message, details), status)

    def known(_, error: Exception):
        return reply(*_describe(error))

    for kind in (QueryRejected, QueryFailed, ModelError, UnknownModel, DatabaseError, Busy):
        app.add_exception_handler(kind, known)

    @app.exception_handler(RequestValidationError)
    def invalid(_, error: RequestValidationError):
        # Name the wrong fields, but never repeat what was sent.
        fields = sorted({".".join(str(p) for p in e["loc"][:2]) for e in error.errors()})
        return reply(422, "invalid_request", t("ورودی درخواست درست نیست.", "The request is not valid."), fields)

    @app.exception_handler(HTTPException)
    def http(_, error: HTTPException):
        code, text = {
            404: ("not_found", t("این نشانی وجود ندارد.", "There is nothing at this address.")),
            405: ("method_not_allowed", t("این روش برای این نشانی پذیرفته نمی‌شود.", "This method is not accepted here.")),
        }.get(error.status_code, ("invalid_request", t("درخواست قابل پردازش نیست.", "The request cannot be processed.")))
        return reply(422 if code == "invalid_request" else error.status_code, code, text)


def _describe(error: Exception) -> tuple | None:
    """(status, code, message, details) of an expected error, or None."""
    match error:
        case QueryRejected():
            status = 403 if error.reason in FORBIDDEN else 422
            return status, error.reason.value, rejection(error.reason), [str(error)]
        case QueryFailed(timed_out=True):
            text = t("اجرای پرس‌وجو بیش از زمان مجاز طول کشید و متوقف شد.", "The query took too long and was stopped.")
            return 504, "timeout", text, None
        case QueryFailed():
            return 422, "query_failed", t("دیتابیس این پرس‌وجو را نپذیرفت.", "The database did not accept this query."), [str(error)]
        case ModelError():
            return 503, "model_unavailable", str(error), None
        case UnknownModel():
            return 422, "unknown_model", t("این مدل در Ollama نصب نیست.", "This model is not installed in Ollama."), None
        case DatabaseError():
            text = t("دیتابیس باز نشد. مسیر فایل و نام جدول‌ها و ستون‌ها را در تنظیمات بررسی کنید.", "The database did not open. Check its path and the table and column names in the settings.")
            return 503, "database_unavailable", error.shown or text, None
        case Busy():
            text = t("درخواست‌های هم‌زمان زیاد است. کمی بعد دوباره تلاش کنید.", "Too many requests at once. Try again shortly.")
            return 429, "busy", text, None
    return None
