from sqlalchemy import CHAR, Column, Enum, Integer, SmallInteger
from sqlalchemy.dialects.mysql import MEDIUMINT
from sqlmodel import Field, SQLModel


class Video(SQLModel, table=True):
    __tablename__ = "videos"

    # CHAR 需要显式指定长度 12，保留 sa_column 以避免退化为 VARCHAR。
    bvid: str = Field(
        sa_column=Column(CHAR(12), primary_key=True, comment="BV号"),
    )
    title: str = Field(
        max_length=100,
        nullable=False,
        sa_column_kwargs={"comment": "视频标题"},
    )
    duration: int = Field(
        sa_type=MEDIUMINT,
        nullable=False,
        sa_column_kwargs={"comment": "视频时长（秒）"},
    )
    collection_id: int = Field(
        sa_type=Integer,
        foreign_key="collections.season_id",
        ondelete="CASCADE",
        nullable=False,
        sa_column_kwargs={"comment": "所属合集ID"},
    )
    watched_count: int = Field(
        default=0,
        sa_type=SmallInteger,
        nullable=True,
        sa_column_kwargs={"comment": "观看次数"},
    )
    order_index: int = Field(
        default=0,
        sa_type=SmallInteger,
        nullable=True,
        sa_column_kwargs={"comment": "排序索引，用于视频在合集内的排序"},
    )
    status: str = Field(
        default="not_watched",
        sa_type=Enum("not_watched", "watched", "partially_watched"),
        nullable=True,
        sa_column_kwargs={"comment": "观看状态"},
    )
