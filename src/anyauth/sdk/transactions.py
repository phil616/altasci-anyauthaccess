"""Business-owned grant use ledger. The caller supplies its own database transaction."""

from datetime import UTC, datetime

from sqlalchemy import Column, DateTime, MetaData, String, Table

metadata = MetaData()
grant_uses = Table(
    "anyauth_grant_uses",
    metadata,
    Column("jti", String(36), primary_key=True),
    Column("request_id", String(36), nullable=False, unique=True),
    Column("used_at", DateTime(timezone=True), nullable=False),
)


def consume_and_apply(sdk, saved, connection, operation):
    """Insert JTI and apply a DB operation in the caller's active transaction.

    `operation(connection, context)` must use this connection for its DB writes.
    A unique violation rolls back the caller's transaction. External side effects need an outbox.
    """
    if not connection.in_transaction():
        raise ValueError("An explicit business database transaction is required")
    consumed = sdk.consume(saved)
    grant = sdk.verify_grant(consumed["grant_jws"], saved)
    connection.execute(
        grant_uses.insert().values(
            jti=grant["jti"], request_id=grant["request_id"], used_at=datetime.now(UTC)
        )
    )
    return operation(connection, saved["original"]["context"])
