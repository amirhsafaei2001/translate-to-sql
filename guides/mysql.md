# MySQL guide

[فارسی](mysql.fa.md)

MySQL 8.0 or newer. MariaDB is refused for now, because it has not been tested.

## Make a user that can only read

The app opens a read-only transaction whatever the account may do. A read-only account is still the best protection, because it holds even if this program has a fault. Run this once as an administrator:

```sql
CREATE USER 'reader'@'%' IDENTIFIED BY 'choose-a-password';
GRANT SELECT, SHOW VIEW ON shop.* TO 'reader'@'%';
```

If the app runs on the same computer as MySQL, use `'reader'@'localhost'`. Without `SHOW VIEW` everything works except views: the app cannot see what they read, so it leaves them out.

To keep a personal column out, grant the other columns only: `GRANT SELECT (id, city) ON shop.customers TO 'reader'@'%';`

`root`, and any account with rights such as `FILE` or `SUPER`, is refused.

## Connect

```
.\start.bat mysql://reader@localhost:3306/shop
```

On Linux: `sh start.sh mysql://...`. The address is remembered in `config.toml`; the password never is. The app asks for it at each start and keeps it in memory only. For programs that start without a terminal, such as MCP clients, set the variable `TRANSLATE_TO_SQL_DB_PASSWORD`.

| Part of the address | Meaning |
|---|---|
| `?ssl-mode=REQUIRED` | Encrypt. The default for other computers than this one. |
| `?ssl-mode=VERIFY_IDENTITY` | Also prove that the server is the right one. `VERIFY_CA` checks its certificate but not its name. |
| `?ssl-ca=...` | Certificate file for the two `VERIFY` modes |

## What stands between a question and your data

1. The text must parse as one `SELECT`, made only of known-safe syntax and functions. Comments that MySQL would execute (`/*! ... */`) and hints are refused.
2. The text that runs is written anew from that parsed form. A table with hidden columns is replaced by a subquery that does not contain them.
3. MySQL's own account of the query (`EXPLAIN`, then `SHOW WARNINGS`) must name no table outside the allowed list and no stored function.
4. The query runs in a `READ ONLY` transaction with time limits. MySQL then refuses even a function that writes.

Layer 3 is weaker than on PostgreSQL: MySQL leaves out a table that it has already reduced to a constant.

## Limits

- One database at a time.
- A view that reads a closed table, a hidden column, another database or a stored function is closed too.
- Only common functions are allowed. JSON operators, full-text search, variables and your own functions are refused.
- Text is compared by the rules of your columns. With the usual ones, `Ali` equals `ali`.
