"""Play recorded model replies through the current engine: python -m acceptance.replay SET LOG

Shows what later corrections change, without asking a model. A case whose recorded replies no
longer suffice, because the engine now asks for a correction, is shown as "asks again".
"""

import json
import os
import sys
from collections import Counter

os.environ["SET"] = sys.argv[1]

from acceptance.run import CASES, ENGLISH_PATH, Server, Tape, examine  # noqa: E402
from translate_to_sql.language.locale import language_of  # noqa: E402

tape = Tape()
servers = {"fa": Server(tape), "en": Server(tape, ENGLISH_PATH)}
cases, counts = {c.id: c for c in CASES}, Counter()
with open(sys.argv[2], encoding="utf-8") as log:
    for line in log:
        old = json.loads(line)
        new = examine(servers[language_of(old["question"])], tape, cases[old["id"]], old["replies"])
        outcome = new["outcome"].replace("no reply", "asks again")
        counts[outcome] += 1
        if outcome != old["outcome"]:
            print(old["id"], old["outcome"], "->", outcome)
print(dict(counts))
