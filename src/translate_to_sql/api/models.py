"""Request and response shapes of API version 1. They also produce the OpenAPI document."""

import math
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from translate_to_sql.config import database_name
from translate_to_sql.engine import MAX_QUESTION, Proposal
from translate_to_sql.security import Limits, QueryResult
from translate_to_sql.service import Service

SAFE_INTEGER = 2**53 - 1  # larger ones would silently change in JavaScript


def _storable(text: str) -> str:
    try:
        text.encode()
    except UnicodeEncodeError:
        raise ValueError("invalid character") from None
    return text


Text = Annotated[str, AfterValidator(_storable)]
Value = Annotated[str, AfterValidator(_storable)] | int | float | bool | None


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class QuestionRequest(Request):
    question: Text = Field(
        max_length=MAX_QUESTION, description="The question, in Persian or English",
        examples=["How many orders are there per status?"],
    )  # fmt: skip
    clarification: Text = Field(
        "", max_length=MAX_QUESTION,
        description="The user's answer, after a reply of kind `clarify`",
        examples=[""],
    )  # fmt: skip
    preview: bool = Field(
        False,
        description="With true nothing runs, even when the preview is off in the settings. "
        "false does not switch the preview off.",
    )


class QueryRequest(Request):
    sql: Text = Field(
        description="One SELECT with ? in place of each value",
        examples=["SELECT full_name FROM customers WHERE city = ?"],
    )
    params: list[Value] = Field(
        default_factory=list, max_length=100, description="The values, in order", examples=[["Porto"]]
    )


class SettingsRequest(Request):
    preview: bool | None = Field(None, description="Preview before running")
    model: Text | None = Field(None, max_length=200, description="One of the models installed in Ollama")


class ResultBody(BaseModel):
    columns: list[str]
    rows: list[list[Value]] = Field(
        description="Integers beyond 2^53 and infinity arrive as text."
    )
    row_count: int
    truncated: bool = Field(description="More rows exist")
    shortened: bool = Field(description="Long text or binary data in some cells was cut")
    seconds: float

    @classmethod
    def of(cls, result: QueryResult) -> "ResultBody":
        return cls(
            columns=list(result.columns),
            rows=[[_cell(v) for v in row] for row in result.rows],
            row_count=len(result.rows),
            truncated=result.truncated,
            shortened=result.shortened,
            seconds=round(result.seconds, 4),
        )


class OperationBody(BaseModel):
    name: str = Field(examples=["GROUP BY"])
    detail: str = Field(description="The matching part of the SQL")
    meaning: str = Field(description="What it means, in words")


class LimitsBody(BaseModel):
    seconds: float
    rows: int


class ProposalBody(BaseModel):
    kind: Literal["ready", "clarify", "refused", "unsupported"] = Field(
        description="ready: the SQL is there. clarify: message asks something back. "
        "refused: not allowed. unsupported: cannot be answered."
    )
    message: str
    sql: str
    params: list[Value]
    explanation: str = Field(description="Explanation made from the SQL itself")
    operations: list[OperationBody]
    tables: dict[str, list[str]] = Field(description="Tables and columns that are read")
    warnings: list[str]
    needs_confirmation: bool = Field(description="Do not run before a person has seen the warnings")
    limits: LimitsBody
    result: ResultBody | None = Field(description="Only when the preview is off")

    @classmethod
    def of(
        cls, proposal: Proposal, limits: Limits, result: QueryResult | None = None
    ) -> "ProposalBody":
        return cls(
            kind=proposal.kind,
            message=proposal.message,
            sql=proposal.sql,
            params=list(proposal.params),
            explanation=proposal.explanation,
            operations=[OperationBody(**vars(o)) for o in proposal.operations],
            tables={name: list(columns) for name, columns in proposal.tables.items()},
            warnings=list(proposal.warnings),
            needs_confirmation=proposal.needs_confirmation,
            limits=LimitsBody(seconds=limits.seconds, rows=limits.rows),
            result=ResultBody.of(result) if result else None,
        )


class ColumnBody(BaseModel):
    name: str
    type: str
    nullable: bool
    primary_key: bool
    values: list[str] = Field(description="Every value, for columns that have few")


class LinkBody(BaseModel):
    columns: list[str]
    ref_table: str
    ref_columns: list[str]


class TableBody(BaseModel):
    name: str
    kind: Literal["table", "view"]
    columns: list[ColumnBody]
    links: list[LinkBody]


class SchemaBody(BaseModel):
    database: str
    dialect: Literal["sqlite", "postgres", "mysql"] = Field(description="Which SQL the queries are written in")
    tables: list[TableBody]

    @classmethod
    def of(cls, service: Service) -> "SchemaBody":
        catalog = service.engine.catalog
        return cls(
            database=database_name(service.settings),
            dialect=service.engine.gate.dialect,
            tables=[
                TableBody(
                    name=table.name,
                    kind=table.kind,
                    columns=[
                        ColumnBody(
                            **vars(column),
                            values=list(catalog.values.get((table.name, column.name), ())),
                        )
                        for column in table.columns
                    ],
                    links=[
                        LinkBody(
                            columns=list(link.columns),
                            ref_table=link.ref_table,
                            ref_columns=list(link.ref_columns),
                        )
                        for link in table.links
                    ],
                )
                for table in catalog.tables.values()
            ],
        )


class CheckBody(BaseModel):
    name: Literal["database", "ollama", "model"]
    ok: bool
    message: str


class HealthBody(BaseModel):
    status: Literal["ok", "problem"]
    checks: list[CheckBody]
    models: list[str] = Field(description="Models installed in Ollama")


class StatementBody(BaseModel):
    kind: str
    enabled: bool
    confirmation: str | None = Field(description="The word to type in a later version")


class SettingsBody(BaseModel):
    preview: bool
    model: str
    database: str
    limits: LimitsBody
    statements: list[StatementBody]
    statements_locked: bool = Field(description="Always true: this version can only SELECT")


class ErrorDetail(BaseModel):
    code: str = Field(examples=["forbidden_data"])
    message: str = Field(examples=["This table or column is not on the allowed list."])
    details: list[str] | None = None


class ErrorBody(BaseModel):
    error: ErrorDetail


def _cell(value):
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, int) and abs(value) > SAFE_INTEGER:
        return str(value)
    return value
