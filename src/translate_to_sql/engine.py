"""The one path from a question to a result. The API, MCP and the web page only call this.

propose() never runs anything. run() checks the SQL again, whatever a preview said.
"""

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from translate_to_sql.database.address import is_server, parse_address
from translate_to_sql.database.catalog import read_catalog
from translate_to_sql.database.mysql import read_mysql
from translate_to_sql.database.postgres import read_postgres
from translate_to_sql.database.schema import read_schema
from translate_to_sql.language import intent
from translate_to_sql.language.explain import Operation, explain
from translate_to_sql.language.grounding import find_doubts, find_problems
from translate_to_sql.language.links import Links, with_words
from translate_to_sql.language.locale import current, language_of, t, use
from translate_to_sql.language.model import Model
from translate_to_sql.language.plan import PlanError, build_sql, tidy_plan
from translate_to_sql.language.prompt import answer_schema, system_prompt, user_message
from translate_to_sql.security import (
    AccessPolicy,
    Limits,
    QueryFailed,
    QueryRejected,
    QueryResult,
    Reason,
    SQLiteGate,
)
from translate_to_sql.security.mysql import MySQLGate
from translate_to_sql.security.postgres import PostgresGate

logger = logging.getLogger("translate_to_sql.language")

MAX_QUESTION = 1000
SERVERS = {"postgres": (read_postgres, PostgresGate), "mysql": (read_mysql, MySQLGate)}


def _read_only(kind: str) -> str:
    return t(
        f"این درخواست داده‌ها را تغییر می‌دهد ({kind}) و انجام نشد. "
        "نسخهٔ فعلی فقط اجازهٔ خواندن اطلاعات (SELECT) را دارد.",
        f"This request would change data ({kind}), so nothing was done. "
        "This version can only read (SELECT).",
    )


def _credentials() -> str:
    return t(
        "دسترسی به رمزها و توکن‌ها بسته است و از این ابزار قابل خواندن نیست.",
        "Passwords and tokens are closed and cannot be read with this tool.",
    )


def _out_of_scope() -> str:
    return t(
        "این محاسبه در نسخهٔ فعلی پشتیبانی نمی‌شود. جست‌وجو و فیلتر، شمارش و جمع و میانگین، "
        "و مرتب‌سازی و مقایسه ممکن است.",
        "This calculation is not supported yet. Searching and filtering, counts, sums and "
        "averages, and sorting and comparing are.",
    )


def _not_in_data() -> str:
    return t(
        "اطلاعات مربوط به این سؤال در جدول‌های مجاز این دیتابیس پیدا نشد.",
        "The tables that may be read hold nothing about this question.",
    )


def _unclear() -> str:
    return t(
        "منظور سؤال روشن نیست. موضوع و معیار را دقیق‌تر بنویسید.",
        "The question is not clear. Name the subject and the condition more exactly.",
    )


def _no_plan() -> str:
    return t(
        "این سؤال به یک پرس‌وجوی قابل‌اطمینان تبدیل نشد. آن را ساده‌تر یا دقیق‌تر بنویسید.",
        "No reliable query came out of this question. Try simpler or more exact wording.",
    )


def rejection(reason: Reason) -> str:
    """Why SQL was turned away, for the user."""
    return t(*_REJECTIONS[reason])


_REJECTIONS = {
    Reason.NOT_SELECT: ("فقط دستور SELECT مجاز است.", "Only SELECT is allowed."),
    Reason.MULTIPLE_STATEMENTS: (
        "در هر درخواست فقط یک دستور پذیرفته می‌شود.",
        "Only one statement per request is accepted.",
    ),
    Reason.FORBIDDEN_DATA: (
        "این جدول یا ستون در فهرست مجاز نیست.",
        "This table or column is not on the allowed list.",
    ),
    Reason.FORBIDDEN_FUNCTION: ("این تابع مجاز نیست.", "This function is not allowed."),
    Reason.FORBIDDEN_ACTION: ("این عملیات مجاز نیست.", "This operation is not allowed."),
    Reason.PARAMETERS: (
        "پارامترها با پرس‌وجو نمی‌خوانند.",
        "The values do not fit the query.",
    ),
    Reason.TOO_LONG: ("پرس‌وجو بیش از حد طولانی است.", "The query is too long."),
    Reason.SYNTAX: ("این متن یک SQL معتبر نیست.", "This text is not valid SQL."),
    Reason.EMPTY: ("پرس‌وجو خالی است.", "The query is empty."),
}


Watcher = Callable[[str], None]  # told each stage as it starts; may raise to stop the work


def nobody(stage: str) -> None:
    pass


@dataclass(frozen=True)
class Proposal:
    """What the system understood. Only kind "ready" has SQL."""

    kind: str  # "ready", "clarify", "refused" or "unsupported"
    message: str = ""  # the question to answer, or why nothing can run
    sql: str = ""
    params: tuple = ()
    explanation: str = ""
    operations: tuple[Operation, ...] = ()
    tables: dict[str, tuple[str, ...]] = field(default_factory=dict)
    warnings: tuple[str, ...] = ()

    @property
    def needs_confirmation(self) -> bool:
        """A person must look first, even when the preview is switched off."""
        return bool(self.warnings)


class Engine:
    def __init__(
        self,
        database: Path | str,
        model: Model,
        tables: list[str] | None = None,
        limits: Limits | None = None,
        hidden_columns: tuple[str, ...] = (),
        words: tuple[str, ...] = (),
    ):
        self.model = model
        if is_server(database):
            address = parse_address(database)
            read, gate = SERVERS[address.dialect]
            structure = read(address)
            schema = structure.schema
            policy = AccessPolicy.from_schema(schema, tables, hidden_columns)
            self.gate = gate(address, structure, policy, limits)
        else:
            schema = read_schema(database)
            policy = AccessPolicy.from_schema(schema, tables, hidden_columns)
            self.gate = SQLiteGate(database, policy, limits)
        self.catalog = with_words(read_catalog(schema, self.gate), words)
        self._system = system_prompt(self.catalog)
        self._schema = answer_schema(self.catalog)

    def answer(
        self,
        question: str,
        clarification: str = "",
        *,
        preview: bool = True,
        watch: Watcher = nobody,
    ) -> tuple[Proposal, QueryResult | None]:
        """With preview off, run at once, but only a query without open doubts."""
        proposal = self.propose(question, clarification, watch)
        if preview or proposal.kind != "ready" or proposal.needs_confirmation:
            return proposal, None
        watch("running")
        return proposal, self.run(proposal.sql, proposal.params)

    def run(self, sql: str, params: tuple | list = ()) -> QueryResult:
        return self.gate.run(sql, params)

    def inspect(self, sql: str, params: tuple | list = (), warnings: tuple = ()) -> Proposal:
        """Check and explain SQL from anywhere: a plan, the user's edits or an agent."""
        try:
            checked = self.gate.check(sql, params)
        except QueryRejected as error:
            broken = error.reason in (Reason.SYNTAX, Reason.EMPTY, Reason.PARAMETERS)
            kind = "unsupported" if broken else "refused"
            return Proposal(kind, rejection(error.reason))
        except QueryFailed as error:
            return Proposal("unsupported", t(
                f"دیتابیس این پرس‌وجو را نپذیرفت. {error}",
                f"The database did not accept this query. {error}",
            ))
        operations, text = explain(sql, tuple(params), self.gate.dialect)
        return Proposal(
            "ready", "", sql, tuple(params), text, operations, checked.reads, tuple(warnings)
        )

    def propose(
        self, question: str, clarification: str = "", watch: Watcher = nobody
    ) -> Proposal:
        """Turn a question into a checked query, or say why not. Runs nothing."""
        with use(current() or language_of(question)):
            return self._propose(question, clarification, watch)

    def _propose(self, question: str, clarification: str, watch: Watcher) -> Proposal:
        watch("checking")
        question, clarification = question.strip(), clarification.strip()
        if stopped := self._before_model(question, clarification):
            return stopped
        whole = f"{question} {clarification}".strip()
        links = Links(whole, self.catalog)
        messages = [
            {"role": "user", "content": user_message(question, clarification, self.catalog)}
        ]
        for attempt in (1, 2):
            before = "reading" if attempt == 1 else "correcting"
            watch(before)
            reply = self.model.complete(
                self._system,
                messages,
                self._schema,
                lambda writing, before=before: watch("writing" if writing else before),
            )
            watch("matching")
            try:
                plan = json.loads(reply)
                status = plan["status"]
                if status == "not_in_data":
                    return self._stop("unsupported", _not_in_data(), "not_in_data")
                if status != "ok":
                    return self._stop("clarify", _unclear(), "unclear")
                plan = tidy_plan(links.correct(plan), self.catalog)
                sql, params = build_sql(plan, self.catalog)
                problems = find_problems(plan, whole, self.catalog)
            except (ValueError, KeyError, TypeError, AttributeError, PlanError) as error:
                plan, problems, feedback = None, [], [str(error)]
            else:
                doubts = find_doubts(plan, whole, self.catalog)
                feedback = [p.feedback for p in problems + doubts]
            if not feedback:
                break
            if attempt == 1:
                notes = "\n".join(f"- {f}" for f in feedback)
                messages += [
                    {"role": "assistant", "content": reply[:3000]},
                    {
                        "role": "user",
                        "content": f"That plan has problems:\n{notes}\n"
                        "Answer the same question again with a full corrected plan.",
                    },
                ]
        if plan is None:
            return self._stop("unsupported", _no_plan(), "no_plan")
        if blocking := [p.message for p in problems if p.must_ask]:
            return self._stop("clarify", "\n".join(blocking), "ungrounded")
        warnings = dict.fromkeys(p.message for p in problems + doubts)
        if len(warnings) > 1:  # one mismatch is a remark; several mean a misunderstanding
            return self._stop("clarify", "\n".join([_unclear(), *warnings]), "misunderstood")
        watch("validating")
        return self.inspect(sql, params, tuple(warnings))

    def _before_model(self, question: str, clarification: str) -> Proposal | None:
        for text in (question, clarification):
            if kind := intent.write_intent(text):
                return self._stop("refused", _read_only(kind), "write_intent")
            if intent.asks_for_credentials(text):
                return self._stop("refused", _credentials(), "credentials")
            if len(text) > MAX_QUESTION:
                message = t(
                    f"سؤال نباید بیشتر از {MAX_QUESTION} نویسه باشد.",
                    f"A question can have at most {MAX_QUESTION} characters.",
                )
                return self._stop("unsupported", message, "too_long")
            if intent.out_of_scope(text):
                return self._stop("unsupported", _out_of_scope(), "out_of_scope")
        known = [v for values in self.catalog.values.values() for v in values if len(v) > 1]
        if clarification:
            # The user defines the words of the question; the definition itself must be clear.
            missing = intent.missing_definition(
                clarification, [*known, *intent.vague_terms(question)]
            )
        else:
            missing = intent.missing_definition(question, known)
        return self._stop("clarify", missing, "ambiguous") if missing else None

    def _stop(self, kind: str, message: str, reason: str) -> Proposal:
        # The question may hold private values, so only the reason is logged.
        logger.info("question stopped: %s", reason)
        return Proposal(kind, message)
