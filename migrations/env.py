from alembic import context

from anyauth.server.config import Settings
from anyauth.server.database import make_engine
from anyauth.server.models import Base
from anyauth.server.schema import compare_server_default

config = context.config
target_metadata = Base.metadata


def run(connection):
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
        compare_server_default=compare_server_default,
    )
    with context.begin_transaction():
        context.run_migrations()


if context.is_offline_mode():
    context.configure(
        url=Settings().database_url, target_metadata=target_metadata, literal_binds=True
    )
    with context.begin_transaction():
        context.run_migrations()
elif config.attributes.get("connection") is not None:
    run(config.attributes["connection"])
else:
    with make_engine(Settings().database_url).connect() as connection:
        run(connection)
