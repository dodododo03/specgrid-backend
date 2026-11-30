from __future__ import annotations

from typing import Any

from sqlalchemy import JSON, BigInteger, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, enum_column
from app.models.enums import ActivityType


class UserActivityLog(CreatedAtMixin, Base):
    """Append-only log of views / searches / chats / trade attempts.

    user_id is nullable so anonymous visitors can be tracked via session_id.
    Chat *content* is never stored here — only minimal metadata in `detail`.
    """

    __tablename__ = "user_activity_logs"
    __table_args__ = (
        Index("ix_user_activity_logs_user_id_created_at", "user_id", "created_at"),
        # Covering indexes for the rankings: time-window scan + GROUP BY without touching the table.
        Index("ix_user_activity_logs_type_created_keyword", "activity_type", "created_at", "search_keyword"),
        Index("ix_user_activity_logs_type_created_product", "activity_type", "created_at", "product_id"),
        # No INSERT ... RETURNING: MariaDB requires SELECT on every inserted column for it, and the
        # app account may not read user_id/ip_address/... here (scripts/harden_db_privileges.sql).
        # The new id comes from the driver's lastrowid instead.
        {"implicit_returning": False},
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    user_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("users.id", ondelete="SET NULL")
    )
    session_id: Mapped[str | None] = mapped_column(String(128), index=True)
    activity_type: Mapped[ActivityType] = mapped_column(
        enum_column(ActivityType, "activity_type"), nullable=False
    )
    product_id: Mapped[int | None] = mapped_column(
        BigInteger, ForeignKey("products.id", ondelete="SET NULL"), index=True
    )
    search_keyword: Mapped[str | None] = mapped_column(String(200))
    result_count: Mapped[int | None] = mapped_column(Integer)  # searches only: how many products matched
    detail: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))  # None -> SQL NULL, not "null"
    ip_address: Mapped[str | None] = mapped_column(String(45))  # fits IPv6
    user_agent: Mapped[str | None] = mapped_column(String(512))
