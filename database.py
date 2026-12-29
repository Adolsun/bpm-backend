from sqlmodel import create_engine, Session
from contextlib import contextmanager
from config import DATABASE_URL

# 创建数据库引擎
# 空闲连接可能已被 MySQL wait_timeout 或服务重启断开：取连接前先探活，
# 并定期回收，避免空闲后的首个请求复用失效连接而返回 500。
engine = create_engine(
    DATABASE_URL,
    echo=False,
    pool_pre_ping=True,
    pool_recycle=3600,
)


def get_session():
    """获取数据库会话"""
    with Session(engine) as session:
        yield session
