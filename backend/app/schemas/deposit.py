from uuid import UUID

from pydantic import BaseModel, Field

MAX_DEPOSIT_CENTS = 100_000_000


class DepositCreate(BaseModel):
    account_id: UUID
    amount_cents: int = Field(gt=0, le=MAX_DEPOSIT_CENTS, strict=True)
    description: str = Field(
        default="Simulated deposit",
        max_length=255,
    )
