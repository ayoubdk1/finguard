from uuid import UUID

from pydantic import BaseModel


class BalanceResponse(BaseModel):
    account_id: UUID
    currency: str
    balance_cents: int
    ledger_balance_cents: int
    available_balance_cents: int
    holds_total_cents: int = 0
