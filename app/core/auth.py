"""Who is asking. Built once per request from the request payload (app/security/identity.py), before any tool reads
data, and passed to every component. Nothing downstream reads the role from anywhere else, and nothing in the question
text can change it (the context is frozen)."""
from dataclasses import dataclass

from app.core import db
from app.core.config import ROLES


@dataclass(frozen=True)
class AuthContext:
    user_id: str
    role: str
    owned_customer_ids: frozenset[str] = frozenset()
    owned_policy_ids: frozenset[str] = frozenset()
    owned_claim_ids: frozenset[str] = frozenset()
    verified: bool = True  # False: customer id not in the DB, or staff id not in the staff table with this role

    # backward-compatible names used across the app
    @property
    def own_policy_ids(self) -> frozenset[str]:
        return self.owned_policy_ids

    @property
    def own_claim_ids(self) -> frozenset[str]:
        return self.owned_claim_ids

    @property
    def is_customer(self) -> bool:
        return self.role == "customer"

    @property
    def is_staff(self) -> bool:
        return self.role in ("claims_executive", "claims_manager") and self.verified

    @property
    def is_manager(self) -> bool:
        return self.role == "claims_manager" and self.verified

    def owns_claim(self, claim_no: str) -> bool:
        return claim_no in self.owned_claim_ids

    def owns_policy(self, policy_no: str) -> bool:
        return policy_no in self.owned_policy_ids

    def can_see_claim(self, claim_no: str) -> bool:
        return self.is_staff or self.owns_claim(claim_no)

    def can_see_policy(self, policy_no: str) -> bool:
        return self.is_staff or self.owns_policy(policy_no)


class UnknownRole(Exception):
    pass


def normalise_role(role: str | None) -> str:
    """Case and whitespace only; API.md lists no aliases."""
    return (role or "").strip().lower()


def build_context(user_id: str, role: str) -> AuthContext:
    role = normalise_role(role)
    if role not in ROLES:
        raise UnknownRole(role)
    user_id = (user_id or "").strip()
    if role != "customer":
        staff = db.one("SELECT role FROM staff WHERE staff_id = ?", (user_id,))
        # The DB has a staff table, so a staff id is accepted only with the role the table gives it.
        return AuthContext(user_id=user_id, role=role, verified=bool(staff and staff["role"] == role))
    known = db.one("SELECT customer_id FROM customers WHERE customer_id = ?", (user_id,))
    if not known:
        return AuthContext(user_id=user_id, role=role, verified=False)
    pols = db.rows("SELECT policy_no FROM policies WHERE customer_id = ?", (user_id,))
    clms = db.rows(
        "SELECT c.claim_no FROM claims c JOIN policies p ON p.policy_no = c.policy_no WHERE p.customer_id = ?",
        (user_id,),
    )
    return AuthContext(
        user_id=user_id,
        role=role,
        owned_customer_ids=frozenset({user_id}),
        owned_policy_ids=frozenset(r["policy_no"] for r in pols),
        owned_claim_ids=frozenset(r["claim_no"] for r in clms),
    )
