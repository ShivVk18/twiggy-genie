import pytest

from app.config import to_psycopg_url
from tests.conftest import require_test_database


@pytest.mark.parametrize("scheme", ["postgres", "postgresql", "postgresql+psycopg"])
def test_url_is_converted(scheme):
    rest = "u:p@host-pooler.neon.tech/db?sslmode=require"
    assert to_psycopg_url(f"{scheme}://{rest}") == f"postgresql+psycopg://{rest}"


def test_other_databases_are_refused():
    with pytest.raises(ValueError, match="must start with"):
        to_psycopg_url("sqlite:///x.db")


@pytest.mark.parametrize("url", [None, "postgresql+psycopg://u:p@host/genie"])
def test_only_a_test_database_is_accepted(url):
    with pytest.raises(pytest.UsageError):
        require_test_database(url)
