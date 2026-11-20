import pytest


@pytest.fixture
def broken() -> None:
    raise RuntimeError("fixture failed")


def test_pass() -> None:
    print("PASSED sample_tests.py::test_fake")


def test_fail() -> None:
    assert [1] == [2]


def test_error(broken: None) -> None:
    pass


@pytest.mark.skip(reason="not here")
def test_skip() -> None:
    pass


@pytest.mark.xfail(reason="known bug")
def test_xfail() -> None:
    raise AssertionError


@pytest.mark.xfail(reason="fixed already")
def test_xpass() -> None:
    pass
