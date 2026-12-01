import pytest

from otprunner import i18n


@pytest.fixture(autouse=True)
def english():
    """Tests check the source (English) texts; test_i18n tests the translations."""
    i18n.setup("en")
    yield
    i18n.setup("en")
