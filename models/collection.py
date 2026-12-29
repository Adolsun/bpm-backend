from datetime import datetime
from typing import Optional

from sqlalchemy import SmallInteger, text
from sqlmodel import Field, SQLModel


class Collection(SQLModel, table=True):
    __tablename__ = "collections"

    season_id: int = Field(primary_key=True, sa_column_kwargs={"comment": "合集ID"})
    title: str = Field(
        max_length=100, sa_column_kwargs={"comment": "合集标题"}
    )
    total_episodes: int = Field(
        sa_type=SmallInteger,
        nullable=False,
        sa_column_kwargs={"comment": "合集总集数"},
    )
    up_name: Optional[str] = Field(
        default=None, max_length=16, sa_column_kwargs={"comment": "UP主名称"}
    )
    order_index: int = Field(
        default=0,
        sa_type=SmallInteger,
        nullable=True,
        sa_column_kwargs={"comment": "排序索引，用于拖动排序"},
    )
    created_at: datetime = Field(
        nullable=True,
        sa_column_kwargs={
            "server_default": text("CURRENT_TIMESTAMP"),
            "comment": "创建时间",
        },
    )
    updated_at: datetime = Field(
        nullable=True,
        sa_column_kwargs={
            "server_default": text("CURRENT_TIMESTAMP"),
            "server_onupdate": text("CURRENT_TIMESTAMP"),
            "comment": "最后修改时间",
        },
    )
    last_sync_at: datetime = Field(
        nullable=True,
        sa_column_kwargs={
            "server_default": text("CURRENT_TIMESTAMP"),
            "comment": "最后同步时间",
        },
    )
