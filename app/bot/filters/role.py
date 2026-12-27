from aiogram.filters import BaseFilter

from app.database.models import Role


class RoleFilter(BaseFilter):
    """فقط اگر نقش مؤثر کاربر (که AuthMiddleware تعیین کرده) مجاز باشد عبور می‌دهد."""

    def __init__(self, *roles: Role) -> None:
        self.roles = frozenset(roles)

    async def __call__(self, event, role: Role | None = None) -> bool:  # noqa: ARG002
        return role is not None and role in self.roles
