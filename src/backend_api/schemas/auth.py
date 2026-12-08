from typing import Literal

from pydantic import BaseModel, EmailStr, Field, field_validator

OTPPurpose = Literal["login", "verify_email", "reset_password"]

# Password strength requirements
PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 128
PASSWORD_REQUIRE_UPPERCASE = True
PASSWORD_REQUIRE_LOWERCASE = True
PASSWORD_REQUIRE_DIGIT = True
PASSWORD_REQUIRE_SPECIAL = True

# Common weak passwords (top 1000 subset) - deduplicated
_COMMON_PASSWORDS: set[str] = {
    "password", "123456", "123456789", "12345678", "12345", "1234567",
    "password123", "admin", "qwerty", "abc123", "letmein", "monkey",
    "1234567890", "dragon", "111111", "baseball", "iloveyou", "trustno1",
    "sunshine", "master", "hottie", "loveme", "zaq1zaq1", "password1",
    "welcome", "shadow", "ashley", "football", "jesus", "michael",
    "ninja", "mustang", "password12", "maria", "secret", "superman",
    "test", "pass", "admin123", "password1234", "qwerty123", "1q2w3e4r",
    "passw0rd", "admin1234", "qwertyuiop", "123321", "123456a", "123123",
    "abc12345", "iloveyou1", "princess", "welcome1", "login", "adminadmin",
    "password!", "password@", "password#", "password$", "password1!",
    "password1@", "password1#", "password1$", "p@ssw0rd", "p@ssword",
    "p@ssw0rd123", "password!@#", "password123!", "password123@",
    "password123#", "password123$", "qwerty!", "qwerty123!", "admin!",
    "admin@123", "admin123!", "letmein123", "letmein!", "monkey123",
    "monkey!", "123456!", "12345678!", "123456789!", "welcome123",
    "welcome!", "sunshine1", "sunshine!", "master123", "master!",
    "football1", "football!", "baseball1", "baseball!", "superman1",
    "superman!", "batman", "batman123", "batman!", "spiderman",
    "spiderman1", "spiderman!", "starwars", "starwars1", "starwars!",
    "whatever", "whatever1", "whatever!", "hello", "hello123", "hello!",
    "charlie", "charlie123", "charlie!", "hunter", "hunter123", "hunter!",
    "thomas", "thomas123", "thomas!", "robert", "robert123", "robert!",
    "andrew", "andrew123", "andrew!", "daniel", "daniel123", "daniel!",
    "matthew", "matthew123", "matthew!", "joshua", "joshua123", "joshua!",
    "george", "george123", "george!", "chris", "chris123", "chris!",
    "alex", "alex123", "alex!", "ryan", "ryan123", "ryan!", "justin",
    "justin123", "justin!", "brandon", "brandon123", "brandon!", "tyler",
    "tyler123", "tyler!", "kyle", "kyle123", "kyle!", "cody", "cody123",
    "cody!", "anthony", "anthony123", "anthony!", "steven", "steven123",
    "steven!", "timothy", "timothy123", "timothy!", "austin", "austin123",
    "austin!", "sean", "sean123", "sean!", "eric", "eric123", "eric!",
    "stephen", "stephen123", "stephen!", "kevin", "kevin123", "kevin!",
    "jonathan", "jonathan123", "jonathan!", "zachary", "zachary123",
    "zachary!", "jose", "jose123", "jose!", "adam", "adam123", "adam!",
    "nathan", "nathan123", "nathan!", "brian", "brian123", "brian!",
    "james", "james123", "james!", "jason", "jason123", "jason!",
    "david", "david123", "david!", "john", "john123", "john!", "mark",
    "mark123", "mark!", "paul", "paul123", "paul!", "peter", "peter123",
    "peter!", "mike", "mike123", "mike!", "jeff", "jeff123", "jeff!",
    "scott", "scott123", "scott!", "travis", "travis123", "travis!",
    "jeremy", "jeremy123", "jeremy!", "chad", "chad123", "chad!",
    "dustin", "dustin123", "dustin!", "blake", "blake123", "blake!",
    "trevor", "trevor123", "trevor!", "shawn", "shawn123", "shawn!",
    "derek", "derek123", "derek!", "craig", "craig123", "craig!",
    "brad", "brad123", "brad!", "jon", "jon123", "jon!", "pat",
    "pat123", "pat!", "joe", "joe123", "joe!",
    "doug", "doug123", "doug!", "bob", "bob123", "bob!", "tom", "tom123",
    "tom!", "dave", "dave123", "dave!", "jim", "jim123", "jim!",
    "rob", "rob123", "rob!", "rick", "rick123", "rick!", "phil", "phil123",
    "phil!", "tony", "tony123", "tony!", "eddie", "eddie123", "eddie!",
    "steve", "steve123", "steve!", "bill", "bill123", "bill!", "greg", "greg123",
    "greg!", "andy", "andy123", "andy!", "nick", "nick123", "nick!",
    "matt", "matt123", "matt!", "dan", "dan123", "dan!", "ben", "ben123",
    "ben!", "sam", "sam123", "sam!", "tim", "tim123", "tim!",
}


def validate_password_strength(password: str) -> str:
    """Validate password meets strength requirements."""
    if len(password) < PASSWORD_MIN_LENGTH:
        raise ValueError(f"Password must be at least {PASSWORD_MIN_LENGTH} characters")
    if len(password) > PASSWORD_MAX_LENGTH:
        raise ValueError(f"Password must not exceed {PASSWORD_MAX_LENGTH} characters")

    has_upper = any(c.isupper() for c in password)
    has_lower = any(c.islower() for c in password)
    has_digit = any(c.isdigit() for c in password)
    has_special = any(not c.isalnum() for c in password)

    if PASSWORD_REQUIRE_UPPERCASE and not has_upper:
        raise ValueError("Password must contain at least one uppercase letter")
    if PASSWORD_REQUIRE_LOWERCASE and not has_lower:
        raise ValueError("Password must contain at least one lowercase letter")
    if PASSWORD_REQUIRE_DIGIT and not has_digit:
        raise ValueError("Password must contain at least one digit")
    if PASSWORD_REQUIRE_SPECIAL and not has_special:
        raise ValueError("Password must contain at least one special character")

    # Check against common passwords (case-insensitive)
    if password.lower() in _COMMON_PASSWORDS:
        raise ValueError("Password is too common. Please choose a stronger password")

    # Check for sequential characters (e.g., "abc", "123", "qwerty")
    if _has_sequential_chars(password):
        raise ValueError("Password contains sequential characters")

    return password


def _has_sequential_chars(password: str, min_seq: int = 3) -> bool:
    """Check for sequential characters in password (forward or reverse)."""
    password_lower = password.lower()
    for i in range(len(password_lower) - min_seq + 1):
        seq = password_lower[i:i + min_seq]
        # Check forward sequences
        if all(ord(seq[j+1]) - ord(seq[j]) == 1 for j in range(len(seq) - 1)):
            return True
        # Check reverse sequences
        if all(ord(seq[j]) - ord(seq[j+1]) == 1 for j in range(len(seq) - 1)):
            return True
    return False


class _EmailModel(BaseModel):
    email: EmailStr

    @field_validator("email", mode="after")
    @classmethod
    def normalize_email(cls, value: EmailStr) -> str:
        return str(value).strip().lower()


class RegisterRequest(_EmailModel):
    password: str = Field(min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH)
    full_name: str | None = Field(default=None, max_length=255)

    @field_validator("password", mode="after")
    @classmethod
    def validate_password(cls, value: str) -> str:
        return validate_password_strength(value)


class LoginRequest(_EmailModel):
    password: str = Field(min_length=1, max_length=128)


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    expires_in: int


class RefreshRequest(BaseModel):
    refresh_token: str = Field(min_length=10)


class ForgotPasswordRequest(_EmailModel):
    pass


class ResetPasswordRequest(BaseModel):
    token: str = Field(min_length=10)
    new_password: str = Field(min_length=PASSWORD_MIN_LENGTH, max_length=PASSWORD_MAX_LENGTH)

    @field_validator("new_password", mode="after")
    @classmethod
    def validate_password(cls, value: str) -> str:
        return validate_password_strength(value)


class SendOTPRequest(_EmailModel):
    purpose: OTPPurpose = "login"


class VerifyOTPRequest(_EmailModel):
    otp: str = Field(min_length=4, max_length=12)
    purpose: OTPPurpose = "login"
