import logging

from app.logging_config import RedactTokenFilter
from tests.conftest import FAKE_TOKEN


def test_token_is_redacted_from_log_records():
    record = logging.LogRecord(
        "x", logging.INFO, __file__, 1, "url https://api.telegram.org/bot%s/getMe", (FAKE_TOKEN,), None
    )
    RedactTokenFilter().filter(record)
    assert FAKE_TOKEN not in record.getMessage()
    assert "[REDACTED_TOKEN]" in record.getMessage()
