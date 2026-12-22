import re
from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

MAX_PASSWORD_UTF8_BYTES = 72


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=55)
    email: EmailStr
    password: str = Field(min_length=8)

    @field_validator("password")
    @classmethod
    def validate_password_policy(cls, value: str) -> str:
        problems: list[str] = []

        if len(value.encode("utf-8")) > MAX_PASSWORD_UTF8_BYTES:
            problems.append(f"be at most {MAX_PASSWORD_UTF8_BYTES} bytes long")
        if not re.search(r"[A-Z]", value):
            problems.append("contain an uppercase letter")
        if not re.search(r"[a-z]", value):
            problems.append("contain a lowercase letter")
        if not re.search(r"\d", value):
            problems.append("contain a digit")
        if not re.search(r"[^A-Za-z0-9\s]", value):
            problems.append("contain a special character")

        if problems:
            raise ValueError(f"Password must {'; '.join(problems)}")

        return value


class UserRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    email: str
    role: str
    is_active: bool
    created_at: datetime
    updated_at: datetime


class RefreshToken(BaseModel):
    refresh_token: str


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "Bearer"
