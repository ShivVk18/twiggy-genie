from sqlalchemy import inspect, text
from sqlmodel import SQLModel

from alembic import command
from app.db import engine


def tables() -> set[str]:
    return set(inspect(engine).get_table_names()) - {"alembic_version"}


def test_migration_runs_down_and_up(migrated, alembic_config):
    assert tables() == set(SQLModel.metadata.tables)
    command.downgrade(alembic_config, "base")
    assert tables() == set()
    command.upgrade(alembic_config, "head")
    assert tables() == set(SQLModel.metadata.tables)


def test_accounts_survive_the_second_migration(migrated, alembic_config):
    command.downgrade(alembic_config, "0001")
    with engine.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO users (id, email, name, diet) "
                "VALUES (gen_random_uuid(), 'old@example.com', 'Old', 'egg')"
            )
        )
        for token_hash in ("a", "b"):
            connection.execute(
                text(
                    "INSERT INTO api_tokens (token_hash, user_id, kind) "
                    "SELECT :h, id, 'x' FROM users"
                ),
                {"h": token_hash},
            )
    command.upgrade(alembic_config, "head")
    with engine.begin() as connection:
        assert connection.execute(text("SELECT diet FROM users")).scalar_one() == "eggetarian"
        assert len(set(connection.execute(text("SELECT id FROM api_tokens")).scalars())) == 2
        connection.execute(text("DELETE FROM users"))


def test_models_and_migrations_match(migrated, alembic_config):
    command.check(alembic_config)  # raises if a model changed without a migration


def test_every_timestamp_has_a_timezone(migrated):
    with engine.connect() as connection:
        naive = connection.execute(
            text(
                "SELECT table_name, column_name FROM information_schema.columns "
                "WHERE table_schema = 'public' AND data_type = 'timestamp without time zone'"
            )
        ).all()
    assert naive == []


def test_description_is_marked_untrusted(migrated):
    columns = {c["name"]: c for c in inspect(engine).get_columns("restaurants")}
    assert "Never send it to an LLM" in columns["description"]["comment"]
