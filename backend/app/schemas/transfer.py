
from uuid import UUID

from pydantic import BaseModel, Field, model_validator


class TransferCreate(BaseModel):
    source_account_id: UUID
    destination_account_id: UUID | None = None
    destination_account_number: str | None = Field(default=None, min_length=15, max_length=34)
    amount_cents: int = Field(gt=0, strict=True)
    description: str = Field(
        default="Simulated transfer",
        max_length=255
    )

    @model_validator(mode="after")
    def _require_destination(self) -> "TransferCreate":
        if self.destination_account_id is None and not (self.destination_account_number and self.destination_account_number.strip()):
            raise ValueError("Either destination_account_id or destination_account_number is required")
        return self


class TransferResponse(BaseModel):
    transaction_id: str
    status: str
    amount_cents: int
    source_account_id: str
    destination_account_id: str
    created_at: str
    # Multi-currency FX fields (optional)
    is_fx: bool = False
    target_currency: str | None = None
    converted_amount_cents: int | None = None
    fee_cents: int | None = None
    exchange_rate: float | None = None
