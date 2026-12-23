import pytest
from pydantic import ValidationError

from app.config import ConfigError
from tests.conftest import FAKE_TOKEN, make_settings


def test_admin_ids_are_parsed():
    s = make_settings(ADMIN_IDS="11, 22 33")
    assert s.admin_ids == frozenset({11, 22, 33})


def test_invalid_admin_ids_rejected():
    with pytest.raises(ValidationError):
        make_settings(ADMIN_IDS="abc")


def test_valid_settings_pass():
    make_settings().ensure_valid()


def test_missing_token_and_admins_reported():
    s = make_settings(BOT_TOKEN="", ADMIN_IDS="")
    with pytest.raises(ConfigError) as exc:
        s.ensure_valid()
    assert "BOT_TOKEN" in str(exc.value) and "ADMIN_IDS" in str(exc.value)


def test_bad_token_format_rejected():
    with pytest.raises(ConfigError):
        make_settings(BOT_TOKEN="not-a-token").ensure_valid()


def test_production_requires_non_sqlite():
    s = make_settings(APP_ENV="production")
    with pytest.raises(ConfigError):
        s.ensure_valid()


def test_token_not_leaked_in_repr():
    assert FAKE_TOKEN not in repr(make_settings())
    assert FAKE_TOKEN not in str(make_settings())


def test_business_prices_and_card_are_not_environment_fields():
    s = make_settings(PRICE_MONTHLY=123, CARD_NUMBER="6037997000000000")
    assert not hasattr(s, "price_monthly")
    assert not hasattr(s, "card_number")
    assert not hasattr(s, "price_credits_20")
