import pytest

from kinevium_agent.cli import main


def test_pair_refuses_non_interactive_output(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("sys.stdout.isatty", lambda: False)
    assert main(["pair"]) == 1


def test_serve_not_implemented() -> None:
    assert main(["serve"]) == 2


def test_command_required() -> None:
    with pytest.raises(SystemExit):
        main([])
