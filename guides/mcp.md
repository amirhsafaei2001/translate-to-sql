# MCP guide

[فارسی](mcp.fa.md)

For PostgreSQL, see how to supply the password in the [PostgreSQL guide](postgresql.md). For MySQL, see the [MySQL guide](mysql.md).

The MCP server gives an AI assistant the same engine and the same limits as the app. Only a single `SELECT` can run.

## Connect over stdio

Start the app once so that it is installed. Then:

```
.\start.bat --mcp
```

On Linux: `sh start.sh --mcp`. The output is a finished configuration with the real paths of your computer. Paste it into the MCP settings of your client:

```json
{
  "mcpServers": {
    "translate-to-sql": {
      "command": "PROJECT/.venv/Scripts/python.exe",
      "args": ["-X", "utf8", "-m", "translate_to_sql.mcp_server"]
    }
  }
}
```

If you move the project folder, start the app once and get the configuration again.

## Connect over HTTP

While the app runs, MCP is also at `http://127.0.0.1:8790/mcp` (Streamable HTTP, this computer only).

## Tools

| Tool | Input | What it does |
|---|---|---|
| `get_schema` | | Tables, columns, links and category values that may be read |
| `question_to_sql` | `question`, `clarification` | A question in English or Persian becomes checked SQL. Runs nothing. |
| `preview_query` | `sql`, `params`, `language` | Explains a query in words. Runs nothing. |
| `validate_query` | `sql`, `params` | Says whether a query is allowed, and why not |
| `run_select` | `sql`, `params`, `max_rows` | Runs one `SELECT`. 100 rows unless you ask for more. |

Only `question_to_sql` needs Ollama. Errors look like `forbidden_data: Access to staff_accounts.id is not allowed.` The reply shapes are those of the [API](api.md).

## Privacy

A cloud assistant sees the table structure, the category values and the rows it asks for. Close personal columns in `config.toml` before you connect one:

```toml
hidden_columns = ["customers.phone", "customers.email"]
```

A hidden column cannot be used anywhere, not even in a condition. A misspelled name closes the whole database, so that no column stays open by accident.

## Preview and approval

`question_to_sql` never runs anything. Running is a separate call to `run_select`. While the preview is on, the server asks the assistant to show the SQL and wait for you. That is a request, not a technical barrier. The `SELECT` limit is a barrier.
