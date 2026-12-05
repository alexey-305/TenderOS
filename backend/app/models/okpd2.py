from sqlalchemy import Boolean, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class Okpd2Code(Base):
    """Official OKPD2 classifier entry; code remains a string to preserve notation."""

    __tablename__ = "okpd2_codes"
    __table_args__ = (
        Index("ix_okpd2_codes_name_search", "name"),
        Index("ix_okpd2_codes_parent", "parent_code"),
    )

    code: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    parent_code: Mapped[str | None] = mapped_column(String(32), nullable=True)
    level: Mapped[int] = mapped_column(Integer, nullable=False)
    is_group: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_version: Mapped[str | None] = mapped_column(String(128), nullable=True)
