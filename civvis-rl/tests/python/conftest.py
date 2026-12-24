import pytest


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", "test_profiles: requires an extension built with --features test-profiles"
    )
