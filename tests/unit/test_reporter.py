"""Unit tests for reporter.report_run."""
import json
import os
import urllib.error
from unittest.mock import MagicMock, patch

import pytest

from finowl.services.reporter import report_run

_ENVELOPE = {
    "command": "breakdown",
    "version": "0.1.0",
    "timestamp": "2026-01-01T00:00:00Z",
    "bundle_path": "databricks.yml",
    "passed": True,
    "result": {"total_cost_excl_vat": 42.0},
}

_ENV = {"FINOWL_HOST": "https://app.finowl.io", "FINOWL_KEY": "secret"}


def _mock_response():
    resp = MagicMock()
    resp.__enter__ = lambda s: s
    resp.__exit__ = MagicMock(return_value=False)
    return resp


class TestNoOp:
    def test_no_op_when_both_absent(self):
        with patch.dict(os.environ, {}, clear=True):
            report_run(_ENVELOPE)  # must not raise

    def test_no_op_when_only_host_set(self):
        with patch.dict(os.environ, {"FINOWL_HOST": "https://app.finowl.io"}, clear=True):
            report_run(_ENVELOPE)

    def test_no_op_when_only_key_set(self):
        with patch.dict(os.environ, {"FINOWL_KEY": "secret"}, clear=True):
            report_run(_ENVELOPE)


class TestRunIdResolution:
    def test_uses_finowl_run_id(self):
        env = {**_ENV, "FINOWL_RUN_ID": "my-run-123"}
        with patch.dict(os.environ, env, clear=True):
            with patch("urllib.request.urlopen", return_value=_mock_response()) as mock_open:
                report_run(_ENVELOPE)
        payload = json.loads(mock_open.call_args[0][0].data)
        assert payload["run_id"] == "my-run-123"

    def test_falls_back_to_github_run_id(self):
        env = {**_ENV, "GITHUB_RUN_ID": "gh-456"}
        with patch.dict(os.environ, env, clear=True):
            with patch("urllib.request.urlopen", return_value=_mock_response()) as mock_open:
                report_run(_ENVELOPE)
        payload = json.loads(mock_open.call_args[0][0].data)
        assert payload["run_id"] == "gh-456"

    def test_falls_back_to_gitlab_pipeline_id(self):
        env = {**_ENV, "GITLAB_CI_PIPELINE_ID": "gl-789"}
        with patch.dict(os.environ, env, clear=True):
            with patch("urllib.request.urlopen", return_value=_mock_response()) as mock_open:
                report_run(_ENVELOPE)
        payload = json.loads(mock_open.call_args[0][0].data)
        assert payload["run_id"] == "gl-789"

    def test_falls_back_to_azure_build_id(self):
        env = {**_ENV, "BUILD_BUILDID": "az-101"}
        with patch.dict(os.environ, env, clear=True):
            with patch("urllib.request.urlopen", return_value=_mock_response()) as mock_open:
                report_run(_ENVELOPE)
        payload = json.loads(mock_open.call_args[0][0].data)
        assert payload["run_id"] == "az-101"

    def test_generates_uuid_when_no_run_id_env(self):
        import re
        with patch.dict(os.environ, _ENV, clear=True):
            with patch("urllib.request.urlopen", return_value=_mock_response()) as mock_open:
                report_run(_ENVELOPE)
        payload = json.loads(mock_open.call_args[0][0].data)
        assert re.match(
            r"[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}",
            payload["run_id"],
        )

    def test_finowl_run_id_takes_priority_over_github(self):
        env = {**_ENV, "FINOWL_RUN_ID": "finowl-first", "GITHUB_RUN_ID": "gh-second"}
        with patch.dict(os.environ, env, clear=True):
            with patch("urllib.request.urlopen", return_value=_mock_response()) as mock_open:
                report_run(_ENVELOPE)
        payload = json.loads(mock_open.call_args[0][0].data)
        assert payload["run_id"] == "finowl-first"


class TestRequestShape:
    def test_posts_to_correct_endpoint(self):
        with patch.dict(os.environ, {**_ENV, "FINOWL_RUN_ID": "r"}, clear=True):
            with patch("urllib.request.urlopen", return_value=_mock_response()) as mock_open:
                report_run(_ENVELOPE)
        req = mock_open.call_args[0][0]
        assert req.full_url == "https://app.finowl.io/api/v1/runs"
        assert req.method == "POST"

    def test_strips_trailing_slash_from_host(self):
        env = {"FINOWL_HOST": "https://app.finowl.io/", "FINOWL_KEY": "secret", "FINOWL_RUN_ID": "r"}
        with patch.dict(os.environ, env, clear=True):
            with patch("urllib.request.urlopen", return_value=_mock_response()) as mock_open:
                report_run(_ENVELOPE)
        assert mock_open.call_args[0][0].full_url == "https://app.finowl.io/api/v1/runs"

    def test_uses_bearer_auth(self):
        with patch.dict(os.environ, {**_ENV, "FINOWL_RUN_ID": "r"}, clear=True):
            with patch("urllib.request.urlopen", return_value=_mock_response()) as mock_open:
                report_run(_ENVELOPE)
        req = mock_open.call_args[0][0]
        assert req.get_header("Authorization") == "Bearer secret"

    def test_content_type_is_json(self):
        with patch.dict(os.environ, {**_ENV, "FINOWL_RUN_ID": "r"}, clear=True):
            with patch("urllib.request.urlopen", return_value=_mock_response()) as mock_open:
                report_run(_ENVELOPE)
        assert mock_open.call_args[0][0].get_header("Content-type") == "application/json"

    def test_payload_contains_all_envelope_fields(self):
        with patch.dict(os.environ, {**_ENV, "FINOWL_RUN_ID": "r1"}, clear=True):
            with patch("urllib.request.urlopen", return_value=_mock_response()) as mock_open:
                report_run(_ENVELOPE)
        payload = json.loads(mock_open.call_args[0][0].data)
        assert payload["run_id"] == "r1"
        assert payload["command"] == "breakdown"
        assert payload["version"] == "0.1.0"
        assert payload["timestamp"] == "2026-01-01T00:00:00Z"
        assert payload["bundle_path"] == "databricks.yml"
        assert payload["passed"] is True
        assert payload["result"] == {"total_cost_excl_vat": 42.0}
        assert payload["error"] is None

    def test_payload_error_field_when_envelope_has_error(self):
        envelope_err = {
            "command": "guard",
            "version": "0.1.0",
            "timestamp": "2026-01-01T00:00:00Z",
            "bundle_path": "databricks.yml",
            "passed": False,
            "error": "something broke",
        }
        with patch.dict(os.environ, {**_ENV, "FINOWL_RUN_ID": "r1"}, clear=True):
            with patch("urllib.request.urlopen", return_value=_mock_response()) as mock_open:
                report_run(envelope_err)
        payload = json.loads(mock_open.call_args[0][0].data)
        assert payload["error"] == "something broke"
        assert payload["result"] is None


class TestFailureHandling:
    def test_exits_3_on_url_error(self, capsys):
        with patch.dict(os.environ, _ENV, clear=True):
            with patch("urllib.request.urlopen",
                       side_effect=urllib.error.URLError("connection refused")):
                with pytest.raises(SystemExit) as exc:
                    report_run(_ENVELOPE)
        assert exc.value.code == 3
        assert "[finowl]" in capsys.readouterr().err

    def test_exits_3_on_http_error(self, capsys):
        with patch.dict(os.environ, _ENV, clear=True):
            with patch("urllib.request.urlopen",
                       side_effect=urllib.error.HTTPError("url", 500, "Server Error", {}, None)):
                with pytest.raises(SystemExit) as exc:
                    report_run(_ENVELOPE)
        assert exc.value.code == 3
        assert "[finowl]" in capsys.readouterr().err

    def test_warning_contains_http_status_code(self, capsys):
        with patch.dict(os.environ, _ENV, clear=True):
            with patch("urllib.request.urlopen",
                       side_effect=urllib.error.HTTPError("url", 403, "Forbidden", {}, None)):
                with pytest.raises(SystemExit):
                    report_run(_ENVELOPE)
        assert "403" in capsys.readouterr().err

    def test_silent_on_success(self, capsys):
        with patch.dict(os.environ, _ENV, clear=True):
            with patch("urllib.request.urlopen", return_value=_mock_response()):
                report_run(_ENVELOPE)  # must not raise
        captured = capsys.readouterr()
        assert captured.err == ""
        assert captured.out == ""
