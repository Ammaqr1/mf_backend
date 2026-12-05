from pydantic import BaseModel, EmailStr, Field


class SignupRequest(BaseModel):
    name: str = Field(min_length=2, max_length=255)
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)

class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)

class UserResponse(BaseModel):
    id: str
    name: str
    email: EmailStr
    email_verified: bool
    is_admin: bool = False
    # admin approval is switched on and this account hasn't been let in yet
    access_pending: bool = False

    model_config = {"from_attributes": True}
