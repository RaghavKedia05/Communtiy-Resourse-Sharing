from werkzeug.security import check_password_hash, generate_password_hash

from ..errors import ConflictError, ValidationError
from ..repositories import UserRepository
from .validation import require_email, require_text


class AuthService:
    def __init__(self, conn, users: UserRepository):
        self.conn = conn
        self.users = users

    def register(self, name, email, password, community) -> int:
        name = require_text(name, "Name", max_len=80)
        email = require_email(email)
        password = require_text(password, "Password", max_len=128, min_len=8)
        community = require_text(community, "Community", max_len=80)

        if self.users.get_by_email(email):
            raise ConflictError("An account with this email already exists.")
        with self.conn.transaction():
            return self.users.create(name, email, generate_password_hash(password), community)

    def authenticate(self, email, password) -> dict:
        user = self.users.get_by_email((email or "").strip().lower())
        # Same message for both cases so we don't reveal which emails are registered.
        if not user or not check_password_hash(user["password_hash"], password or ""):
            raise ValidationError("Invalid email or password.")
        return user
