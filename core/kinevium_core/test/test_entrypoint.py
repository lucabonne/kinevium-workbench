from kinevium_core import __version__
from kinevium_core.__main__ import main


def test_version_is_set() -> None:
    assert __version__


def test_version_flag(capsys) -> None:  # type: ignore[no-untyped-def]
    assert main(["--version"]) == 0
    assert capsys.readouterr().out.strip() == __version__


def test_not_implemented_returns_2() -> None:
    assert main([]) == 2
