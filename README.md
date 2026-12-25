# Translate To SQL

[Project page](https://amirhsafaei2001.github.io/translate-to-sql/) · English · [فارسی](README.fa.md)

Ask a SQLite, PostgreSQL or MySQL database a question in English or Persian (Farsi). You get the SQL, what each part of it means, and the rows. The language model runs on your own computer, through [Ollama](https://ollama.com).

![The question on one side, the SQL on the other, each clause facing its meaning](docs/assets/app-en.jpg)

- **It only reads.** One `SELECT` at a time. The lock is in the code, not in an instruction to the model.
- **It asks instead of guessing.** "Show the old orders" gets a question back until you say what old means.
- **It shows its work.** The SQL is explained clause by clause before it runs. You can run it, change it or drop it.
- **It has an API and an MCP server**, under the same limits.

## Start

You need [Python 3.12](https://www.python.org/downloads/) or newer and [Ollama](https://ollama.com/download).

```
ollama pull llama3.1:8b
git clone https://github.com/amirhsafaei2001/translate-to-sql
cd translate-to-sql
```

| Windows | Linux |
|---|---|
| `.\start.bat`, or double-click it | `sh start.sh` |

The first start takes a minute or two. It installs the packages into the project's own `.venv` folder, builds a sample shop and opens the page in your browser.

Installing from nothing was tested on Windows 11 and, without Ollama, on Ubuntu in [GitHub Actions](https://github.com/amirhsafaei2001/translate-to-sql/actions).

### Your own database

Drop a SQLite file on `start.bat`, or name it once:

```
.\start.bat C:\data\my-shop.db
```

The file is opened read-only and the choice is remembered.

For PostgreSQL or MySQL, give the address. The app asks for the password and never stores it:

```
.\start.bat postgresql://reader@localhost:5432/shop
.\start.bat mysql://reader@localhost:3306/shop
```

The [PostgreSQL](guides/postgresql.md) and [MySQL](guides/mysql.md) guides show how to make a read-only user first.

| Command | What it does |
|---|---|
| `.\start.bat` | Start |
| `.\start.bat FILE.db` | Use this file, or `postgresql://` or `mysql://` address, from now on |
| `.\start.bat --check` | Check the database, Ollama and the model |
| `.\start.bat --mcp` | Print the MCP configuration for this computer |
| `.\start.bat --no-browser` | Start without opening the browser |

On Linux, write `sh start.sh` instead of `.\start.bat`.

## What you can ask

| Kind | Example |
|---|---|
| Search and filter | Which cancelled orders were above 500 euros? |
| Counts, sums, averages | How many customers are there in each city? |
| Sorting, comparing, ranking | Which three products have the most stock? |

Percentages, ratios, medians and Persian calendar dates are not supported. The app says so instead of trying.

## How often it is right

Questions the model had not seen, each asked once with `llama3.1:8b`, compared with SQL written by hand:

| Test | Right | Wrong without a warning |
|---|---|---|
| Persian, the sample shop | 19 of 20 | 1 |
| Persian, a clinic nothing was tuned on | 8 of 10 | 0 |
| English, the sample shop (an earlier version) | 9 of 10 | 1 |

Our own bar is 18 of 20 and 9 of 10, so the clinic falls one short. An earlier round with other questions gave 16 of 20 and 9 of 10; its faults were corrected before this one. All questions were written by the author of the app.

The test ran on SQLite. The recorded plans of the stronger model give the same 40 Persian answers on PostgreSQL and MySQL. Claude Sonnet was used only to test the engine; the app itself works with Ollama. With the local model, read the explanation before you run a query. It usually needs 20 to 90 seconds per question on a processor from 2013.

[Every question with its SQL and result](reports/step-13-results.md), [report in Persian](reports/step-13.md), [the English test](reports/step-10-results.md)

## How it works

The model does not write SQL. It fills in a small plan: which table, which conditions, what to calculate, how to sort. Code compares the plan with your question, ties its words to tables and columns, corrects what the question settles, asks the model once about the rest, and builds the SQL itself.

Every query, whoever wrote it, then passes these layers:

1. A parser accepts exactly one `SELECT`.
2. The database itself confirms it: SQLite's authorizer, or the `EXPLAIN` of PostgreSQL and MySQL, must name nothing outside the allowed list.
3. The file is open read-only, or the transaction is `READ ONLY`.
4. Values are bound as parameters. On MySQL they are escaped into the text instead.
5. Time and row limits.

The app has no login and listens on `127.0.0.1` only. Do not put it on a network.

## Use it from other programs

- **MCP:** run `.\start.bat --mcp` and paste the output into your client's configuration. Five read-only tools. [MCP guide](guides/mcp.md)
- **HTTP:** `http://127.0.0.1:8790/v1` while the app runs. [API guide](guides/api.md), [OpenAPI](guides/openapi.json)

If a cloud assistant connects over MCP, it sees the rows it asks for. Close personal columns first:

```toml
hidden_columns = ["customers.phone", "customers.email"]
```

## Settings

The preview, the model and the language can be changed on the page. The rest is in `config.toml`; [config.example.toml](config.example.toml) explains every value.

If a word leads to the wrong table or column, teach it:

```toml
words = ["client = customers", "turnover = orders.total_amount"]
```

## When something is missing

Run `.\start.bat --check` first.

| Message | What to do |
|---|---|
| Python was not found | Install 3.12 or newer with "Add to PATH" |
| Ollama is installed but not running | Open the Ollama app |
| The model is not installed | `ollama pull llama3.1:8b` |
| Another program uses the port | Change `port` in `config.toml` |
| Creating the Python environment failed (Ubuntu) | `sudo apt install python3-venv` |

To remove the app, delete its folder.

## Develop

```
.venv\Scripts\python -m unittest            all tests, without Ollama
.venv\Scripts\python -m sample.build        rebuild the sample shops
.venv\Scripts\python site/build.py          rebuild the project page
```

| Folder | Content |
|---|---|
| `src/translate_to_sql/security` | The query gate |
| `src/translate_to_sql/language` | Intent, vagueness, plans, explanations |
| `src/translate_to_sql/engine.py` | The one path from a question to rows |
| `web` | The app's page |
| `acceptance`, `reports` | Test questions and recorded results |

## Licence

[MIT](LICENSE). The sample data is made up. The Vazirmatn typeface is under the [OFL](web/Vazirmatn-OFL.txt).
