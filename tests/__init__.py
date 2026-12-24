import logging
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

log = logging.getLogger("translate_to_sql")  # keep test output readable
log.addHandler(logging.NullHandler())
log.propagate = False
