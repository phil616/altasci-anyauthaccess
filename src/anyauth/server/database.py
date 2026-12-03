from sqlalchemy import create_engine, event, func, select
from sqlalchemy.orm import Session, sessionmaker


def make_engine(
    url, *, pool_size=5, max_overflow=5, statement_timeout_ms=10000, lock_timeout_ms=3000
):
    if not url.startswith("postgresql+psycopg://"):
        raise ValueError("AnyAuth requires PostgreSQL with psycopg 3")
    engine = create_engine(
        url,
        pool_pre_ping=True,
        pool_size=pool_size,
        max_overflow=max_overflow,
        pool_timeout=5,
        connect_args={"connect_timeout": 5},
        hide_parameters=True,
    )

    @event.listens_for(engine, "connect")
    def configure_connection(connection, record):
        # SET outside a transaction preserves URL-provided search_path and survives rollback.
        previous = connection.autocommit
        connection.autocommit = True
        try:
            with connection.cursor() as cursor:
                cursor.execute(f"SET statement_timeout = {int(statement_timeout_ms)}")
                cursor.execute(f"SET lock_timeout = {int(lock_timeout_ms)}")
                cursor.execute("SET idle_in_transaction_session_timeout = 30000")
        finally:
            connection.autocommit = previous

    return engine


def session_factory(engine):
    return sessionmaker(engine, expire_on_commit=False)


def db_now(session: Session):
    return session.scalar(select(func.clock_timestamp()))
