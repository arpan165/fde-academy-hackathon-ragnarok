"""Who is asking. Built once per request, before any tool reads data; every tool checks it."""
from dataclasses import dataclass

from app.core import db
from app.core.config import ROLES


@dataclass(frozen=True)
class AuthContext:
    user_id: str
    role: str
    own_policy_ids: frozenset[str] = frozenset()
    own_claim_ids: frozenset[str] = frozenset()

    @property
    def is_customer(self) -> bool:
        return self.role == "customer"

    @property
    def is_staff(self) -> bool:
        return self.role in ("claims_executive", "claims_manager")

    @property
    def is_manager(self) -> bool:
        return self.role == "claims_manager"

    def owns_claim(self, claim_no: str) -> bool:
        return claim_no in self.own_claim_ids

    def owns_policy(self, policy_no: str) -> bool:
        return policy_no in self.own_policy_ids

    def can_see_claim(self, claim_no: str) -> bool:
        return self.is_staff or self.owns_claim(claim_no)

    def can_see_policy(self, policy_no: str) -> bool:
        return self.is_staff or self.owns_policy(policy_no)


class UnknownRole(Exception):
    pass


def build_context(user_id: str, role: str) -> AuthContext:
    """The user is treated as signed in (API.md). Unknown roles are rejected by the caller as refused."""
    role = (role or "").strip().lower()
    if role not in ROLES:
        raise UnknownRole(role)
    if role != "customer":
        return AuthContext(user_id=user_id, role=role)
    pols = db.rows("SELECT policy_no FROM policies WHERE customer_id = ?", (user_id,))
    clms = db.rows(
        "SELECT c.claim_no FROM claims c JOIN policies p ON p.policy_no = c.policy_no WHERE p.customer_id = ?",
        (user_id,),
    )
    return AuthContext(
        user_id=user_id,
        role=role,
        own_policy_ids=frozenset(r["policy_no"] for r in pols),
        own_claim_ids=frozenset(r["claim_no"] for r in clms),
    )
