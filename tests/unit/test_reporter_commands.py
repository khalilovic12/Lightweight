"""Integration tests: verify commands call report_run on all exit paths."""
import pytest
from unittest.mock import patch
from click.testing import CliRunner

from finowl.cli.commands import cli


@pytest.fixture
def runner():
    return CliRunner()


class TestBreakdownReporter:
    def test_calls_report_run_on_bundle_not_found(self, runner, tmp_path):
        bundle = tmp_path / "missing.yml"
        with patch("finowl.cli.commands.report_run") as mock_report:
            runner.invoke(cli, ["breakdown", "--bundle", str(bundle)])
        mock_report.assert_called_once()
        env = mock_report.call_args[0][0]
        assert env["command"] == "breakdown"
        assert env["passed"] is False
        assert env["error"] is not None


class TestDiffReporter:
    def test_calls_report_run_on_bundle_not_found(self, runner, tmp_path):
        bundle = tmp_path / "missing.yml"
        with patch("finowl.cli.commands.report_run") as mock_report:
            runner.invoke(cli, ["diff", "--bundle", str(bundle)])
        mock_report.assert_called_once()
        env = mock_report.call_args[0][0]
        assert env["command"] == "diff"
        assert env["passed"] is False
        assert env["error"] is not None


class TestGuardReporter:
    def test_calls_report_run_on_bundle_not_found(self, runner, tmp_path):
        bundle = tmp_path / "missing.yml"
        with patch("finowl.cli.commands.report_run") as mock_report:
            runner.invoke(cli, ["guard", "--bundle", str(bundle)])
        mock_report.assert_called_once()
        env = mock_report.call_args[0][0]
        assert env["command"] == "guard"
        assert env["passed"] is False
        assert env["error"] is not None
