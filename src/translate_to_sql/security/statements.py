"""Which kinds of SQL statement exist for this product, and which may run.

Version 1 runs SELECT only. This is a constant: no setting, request or model output can
change it, and the validator, authorizer and read-only connection enforce it on their own.
Phase 2 will enable other kinds here, each with the word the user must type to confirm,
together with its own execution path.
"""

from dataclasses import dataclass
from types import MappingProxyType


@dataclass(frozen=True)
class StatementPolicy:
    kind: str
    enabled: bool
    confirmation: str | None  # typed by the user before running; None: not needed


POLICIES = MappingProxyType(
    {
        "SELECT": StatementPolicy("SELECT", enabled=True, confirmation=None),
        **{
            kind: StatementPolicy(kind, enabled=False, confirmation=kind)
            for kind in ("INSERT", "UPDATE", "DELETE", "CREATE", "ALTER", "DROP")
        },
    }
)
