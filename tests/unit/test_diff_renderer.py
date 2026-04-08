"""Unit tests for new diff arrow-notation render helpers."""
import pytest
from dbcost.cli.renderers import (
    _diff_arrow,
    _diff_instance_arrow,
    _diff_workers_arrow,
)


class TestDiffArrow:
    def test_same_value_no_arrow(self):
        assert _diff_arrow("D4s_v3", "D4s_v3") == "D4s_v3"

    def test_different_values_shows_arrow(self):
        result = _diff_arrow("D4s_v3", "D8s_v3")
        assert "→" in result
        assert "D4s_v3" in result
        assert "D8s_v3" in result

    def test_before_none_shows_after_only(self):
        assert _diff_arrow(None, "D4s_v3") == "D4s_v3"

    def test_after_none_shows_before_only(self):
        assert _diff_arrow("D4s_v3", None) == "D4s_v3"

    def test_both_none_shows_dash(self):
        assert _diff_arrow(None, None) == "—"


class TestDiffInstanceArrow:
    def test_same_instance_no_arrow(self):
        result = _diff_instance_arrow("Standard_D4s_v3", False, "Standard_D4s_v3", False)
        assert "→" not in result
        assert "D4s_v3" in result

    def test_instance_change_shows_arrow(self):
        result = _diff_instance_arrow("Standard_D4s_v3", False, "Standard_D8s_v3", False)
        assert "→" in result
        assert "D4s_v3" in result
        assert "D8s_v3" in result

    def test_photon_after_adds_icon(self):
        result = _diff_instance_arrow("Standard_D4s_v3", False, "Standard_D4s_v3", True)
        assert "⚡" in result

    def test_none_instance_before(self):
        result = _diff_instance_arrow(None, False, "Standard_D4s_v3", False)
        assert "D4s_v3" in result
        assert "→" not in result

    def test_none_instance_after(self):
        result = _diff_instance_arrow("Standard_D4s_v3", False, None, False)
        assert "D4s_v3" in result
        assert "→" not in result

    def test_photon_removed_shows_arrow(self):
        result = _diff_instance_arrow("Standard_D4s_v3", True, "Standard_D4s_v3", False)
        assert "→" in result
        assert "⚡" in result  # photon icon was present before


class TestDiffWorkersArrow:
    def test_same_workers_no_arrow(self):
        result = _diff_workers_arrow(4.0, 4.0)
        assert "→" not in result
        assert "4" in result

    def test_workers_change_shows_arrow(self):
        result = _diff_workers_arrow(2.0, 4.0)
        assert "→" in result
        assert "2" in result
        assert "4" in result

    def test_none_before(self):
        result = _diff_workers_arrow(None, 4.0)
        assert "4" in result

    def test_none_after(self):
        result = _diff_workers_arrow(4.0, None)
        assert "4" in result

    def test_both_none(self):
        result = _diff_workers_arrow(None, None)
        assert result == "—"
