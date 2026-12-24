# HTTP API guide

[فارسی](api.fa.md)

Version 1 runs with the app at `http://127.0.0.1:8790/v1`, on this computer only. The OpenAPI document is at `/v1/openapi.json` and in [openapi.json](openapi.json). The app's own page uses nothing else.

| Method and path | What it does |
|---|---|
| `GET /v1/health` | State of the database, Ollama and the model |
| `GET /v1/schema` | Tables and columns that may be read |
| `POST /v1/questions` | Question to SQL, with explanation and preview |
| `POST /v1/questions/stream` | The same, reporting each stage; one JSON object per line |
| `POST /v1/queries/validate` | Check and explain SQL without running it |
| `POST /v1/queries/run` | Run a `SELECT` |
| `GET`, `PATCH /v1/settings` | Read the settings; change `preview` or `model` |

Bodies are JSON with `Content-Type: application/json`. Messages follow `Accept-Language` (`en` or `fa`); without it, the language of the question.

## The usual way

```json
POST /v1/questions
{"question": "How many orders were returned?"}
```

Part of the reply:

```json
{
  "kind": "ready",
  "sql": "SELECT count(*) FROM orders WHERE status = ?",
  "params": ["returned"],
  "tables": {"orders": ["status"]},
  "warnings": [],
  "needs_confirmation": false,
  "result": null
}
```

Show it, then send the same `sql` and `params`:

```json
POST /v1/queries/run
{"sql": "SELECT count(*) FROM orders WHERE status = ?", "params": ["returned"]}
```

Every run repeats all checks. A preview is not a permission.

## Kinds of reply

These are not HTTP errors; the status is 200.

| `kind` | Meaning | Next |
|---|---|---|
| `ready` | The SQL is there | Show it, then run it. Show `warnings` first if `needs_confirmation` is true. |
| `clarify` | The question is vague | Ask the user `message`; send the answer as `clarification` with the same `question` |
| `refused` | It would change data or read something closed | Show `message` |
| `unsupported` | This version cannot answer it | Show `message` |

When the preview is switched off in the settings, a query without warnings runs at once and fills `result`. A request can ask for a preview with `"preview": true`, but `false` does not switch it off.

## Errors

```json
{"error": {"code": "forbidden_data", "message": "This table or column is not on the allowed list.", "details": ["Access to staff_accounts.id is not allowed."]}}
```

| Status | `code` |
|---|---|
| 403 | `not_select`, `multiple_statements`, `forbidden_data`, `forbidden_function`, `forbidden_action`, `forbidden_host`, `forbidden_origin` |
| 404, 405 | `not_found`, `method_not_allowed` |
| 413, 415 | `too_large`, `json_only` |
| 422 | `invalid_request`, `syntax`, `empty`, `too_long`, `parameters`, `query_failed`, `unknown_model` |
| 429, 500 | `busy`, `internal` |
| 503, 504 | `database_unavailable`, `model_unavailable`, `timeout` |

## Notes

- A local model may need more than a minute. Give your client enough time.
- Integers beyond 2^53 and infinity arrive as text.
- There is no login. Any program on this computer can call the API; foreign web pages cannot.
