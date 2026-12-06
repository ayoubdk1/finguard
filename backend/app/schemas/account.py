from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

SupportedCurrency = Literal["TND", "USD", "EUR"]
AccountStatusLiteral = Literal["ACTIVE", "FROZEN", "DORMANT", "CLOSED"]


class AccountCreate(BaseModel):
    user_id: UUID
    name: str = Field(min_length=1, max_length=100)
    currency: SupportedCurrency = "TND"


class AccountResponse(BaseModel):
    id: UUID
    user_id: UUID
    name: str
    account_type: str
    currency: str
    account_number: str | None = None
    status: str = "ACTIVE"
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class AccountStatusUpdate(BaseModel):
    status: AccountStatusLiteral
    reason: str | None = Field(default=None, max_length=255)
