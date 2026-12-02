"""Shared fixtures. Engine tests need nothing; integration tests need the HA plugin."""

import pytest


@pytest.fixture(autouse=True)
def _enable_custom_integrations(request):
    """Allow loading custom_components/ — only for the Home Assistant tests."""
    if request.module.__name__.endswith("test_integration"):
        request.getfixturevalue("enable_custom_integrations")
    yield
