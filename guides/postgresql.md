# PostgreSQL guide

[فارسی](postgresql.fa.md)

## Make a user that can only read

The app opens a read-only transaction whatever the account may do. A read-only account is still the best protection, because it holds even if this program has a fault. Run this once as the owner of the database:

```sql
CREATE ROLE reader LOGIN PASSWORD 'choose-a-password';
GRANT CONNECT ON DATABASE shop TO reader;
GRANT USAGE ON SCHEMA public TO reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO reader;
```

To keep a personal column out, grant the other columns only: `GRANT SELECT (id, city) ON customers TO reader;`

A superuser, or an account that may reach files of the server, is refused.

## Connect

```
.\start.bat postgresql://reader@localhost:5432/shop
```

On Linux: `sh start.sh postgresql://...`. The address is remembered in `config.toml`; the password never is. The app asks for it at each start and keeps it in memory only. For programs that start without a terminal, such as MCP clients, use a [password file](https://www.postgresql.org/docs/current/libpq-pgpass.html) or the variable `TRANSLATE_TO_SQL_DB_PASSWORD`.

| Part of the address | Meaning |
|---|---|
| `?schema=sales` | The schema to read. One schema at a time; `public` by default. |
| `?sslmode=verify-full` | Any mode of libpq. For other computers than this one, `require` is the default. |
| `?sslrootcert=...` | Certificate file for `verify-ca` and `verify-full` |

`require` encrypts the connection but does not prove who the server is. `verify-full` does.

## What stands between a question and your data

1. The text must parse as one `SELECT`, made only of known-safe syntax and functions.
2. The text that runs is written anew from that parsed form. Table names get their schema. A table with hidden columns is replaced by a subquery that does not contain them.
3. PostgreSQL's own `EXPLAIN` must name no table outside the allowed list.
4. The query runs in a `READ ONLY` transaction, with an empty search path and time limits.

So the SQL on the screen and the SQL in your server log can differ in form: names are qualified and quoted.

## Limits

- Tables, partitioned tables, views and materialized views are read. Foreign tables are not offered.
- A view that reads a closed table or a hidden column is closed too.
- Only common functions are allowed. JSON operators, arrays, full-text search and your own functions are refused.
- Types from extensions, such as `citext`, may compare differently, because the search path is empty.
