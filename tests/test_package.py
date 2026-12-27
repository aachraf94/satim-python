from importlib.metadata import version

import satim


def test_installed_version_matches_the_code() -> None:
    assert version("satim-python") == satim.__version__


def test_new_order_number() -> None:
    number = satim.new_order_number()
    assert len(number) == 10
    assert set(number) <= set("23456789ABCDEFGHJKLMNPQRSTUVWXYZ")
