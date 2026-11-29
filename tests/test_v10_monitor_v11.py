#!/usr/bin/env python3
"""
Tests for V10 Monitor v1.1
Verifies: handlers work with nested dict, flat dict, empty, None forces;
recv_multipart not called with zmq.NOBLOCK
"""
from __future__ import annotations

import sys
import json
from pathlib import Path
from unittest.mock import patch, MagicMock, call

import pytest

# Add scripts to path
sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))

from v10_monitor import (
    V10Monitor, _extract_force, format_forces, format_force, format_regime
)


class TestExtractForce:
    """Test _extract_force utility function."""

    def test_nested_dict(self):
        """Test with nested dict {'value': ...}"""
        forces = {"usd": {"value": 75.5}}
        assert _extract_force(forces, "usd") == 75.5

    def test_flat_float(self):
        """Test with flat float value"""
        forces = {"usd": 65.0}
        assert _extract_force(forces, "usd") == 65.0

    def test_flat_int(self):
        """Test with flat int value"""
        forces = {"usd": 55}
        assert _extract_force(forces, "usd") == 55.0

    def test_missing_key(self):
        """Test with missing key -> default 50.0"""
        forces = {}
        assert _extract_force(forces, "usd") == 50.0

    def test_none_value(self):
        """Test with None value -> default 50.0"""
        forces = {"usd": None}
        assert _extract_force(forces, "usd") == 50.0

    def test_dict_without_value(self):
        """Test with dict missing 'value' key -> default 50.0"""
        forces = {"usd": {"other": 10}}
        assert _extract_force(forces, "usd") == 50.0


class TestFormatForces:
    """Test format_forces with various force formats."""

    def test_nested_dict_forces(self):
        """Test with nested dict format (forming/closed messages)"""
        data = {
            "forces": {
                "usd": {"value": 75.0}, "eur": {"value": 45.0},
                "gbp": {"value": 60.0}, "jpy": {"value": 40.0},
                "cad": {"value": 50.0}, "chf": {"value": 48.0},
                "aud": {"value": 52.0}, "nzd": {"value": 47.0}
            }
        }
        result = format_forces(data)
        assert "USD=" in result
        assert "EUR=" in result
        assert "GBP=" in result

    def test_flat_float_forces(self):
        """Test with flat float format"""
        data = {
            "forces": {
                "usd": 75.0, "eur": 45.0,
                "gbp": 60.0, "jpy": 40.0,
                "cad": 50.0, "chf": 48.0,
                "aud": 52.0, "nzd": 47.0
            }
        }
        result = format_forces(data)
        assert "USD=" in result
        assert "EUR=" in result

    def test_empty_forces(self):
        """Test with empty forces dict"""
        data = {"forces": {}}
        result = format_forces(data)
        assert "USD=" in result  # defaults to 50.0
        assert "EUR=" in result

    def test_none_forces(self):
        """Test with None forces"""
        data = {"forces": None}
        result = format_forces(data)
        assert "USD=" in result  # defaults to 50.0


class TestMonitorHandlers:
    """Test monitor handler methods directly."""

    def setup_method(self):
        """Create monitor instance with mocked ZMQ."""
        with patch('zmq.Context'):
            self.monitor = V10Monitor()
            # We don't need real socket for handler tests
            self.monitor.sub = MagicMock()

    def test_handle_forming_nested_dict(self, capsys):
        """Test _handle_forming with nested dict forces."""
        topic = "forming.m15"
        data = {
            "forces": {
                "usd": {"value": 75.0, "warmup_ok": True},
                "eur": {"value": 45.0},
                "gbp": {"value": 60.0}, "jpy": {"value": 40.0},
                "cad": {"value": 50.0}, "chf": {"value": 48.0},
                "aud": {"value": 52.0}, "nzd": {"value": 47.0}
            },
            "regime": "TREND_UP",
            "context_score": 85.5,
            "regime_prob": 0.85
        }
        self.monitor._handle_forming(topic, data, "12:00:00")
        captured = capsys.readouterr()
        assert "FORMING M15" in captured.out
        assert "TREND_UP" in captured.out
        assert "ctx=85.5" in captured.out
        assert "prob=0.85" in captured.out
        assert "WARM" in captured.out

    def test_handle_forming_flat_float(self, capsys):
        """Test _handle_forming with flat float forces."""
        topic = "forming.m5"
        data = {
            "forces": {
                "usd": 75.0, "eur": 45.0,
                "gbp": 60.0, "jpy": 40.0,
                "cad": 50.0, "chf": 48.0,
                "aud": 52.0, "nzd": 47.0
            },
            "regime": "RANGE",
            "context_score": 50.0,
            "regime_prob": 0.5
        }
        self.monitor._handle_forming(topic, data, "12:00:00")
        captured = capsys.readouterr()
        assert "FORMING  M5" in captured.out
        assert "RANGE" in captured.out
        assert "COLD" in captured.out  # no warmup_ok in flat format

    def test_handle_forming_empty_forces(self, capsys):
        """Test _handle_forming with empty forces dict."""
        topic = "forming.m1"
        data = {
            "forces": {},
            "regime": "UNKNOWN",
            "context_score": 0
        }
        self.monitor._handle_forming(topic, data, "12:00:00")
        captured = capsys.readouterr()
        assert "FORMING  M1" in captured.out
        assert "UNKNOWN" in captured.out

    def test_handle_forming_none_forces(self, capsys):
        """Test _handle_forming with None forces."""
        topic = "forming.h1"
        data = {
            "forces": None,
            "regime": "CHOP",
            "context_score": 25.0
        }
        self.monitor._handle_forming(topic, data, "12:00:00")
        captured = capsys.readouterr()
        assert "FORMING  H1" in captured.out
        assert "CHOP" in captured.out

    def test_handle_closed_nested_dict(self, capsys):
        """Test _handle_closed with nested dict forces."""
        topic = "closed.m15"
        data = {
            "forces": {
                "usd": {"value": 70.0},
                "eur": {"value": 50.0},
                "gbp": {"value": 65.0}, "jpy": {"value": 35.0},
                "cad": {"value": 55.0}, "chf": {"value": 50.0},
                "aud": {"value": 60.0}, "nzd": {"value": 55.0}
            },
            "regime": "TREND_DOWN",
            "signal_id": 3,
            "regime_prob": 0.9
        }
        self.monitor._handle_closed(topic, data, "12:00:00")
        captured = capsys.readouterr()
        assert "CLOSED M15" in captured.out
        assert "TREND_DOWN" in captured.out
        assert "prob=0.90" in captured.out
        assert "SIG=3" in captured.out

    def test_handle_closed_flat_float(self, capsys):
        """Test _handle_closed with flat float forces."""
        topic = "closed.h1"
        data = {
            "forces": {
                "usd": 60.0, "eur": 55.0,
                "gbp": 70.0, "jpy": 30.0,
                "cad": 45.0, "chf": 50.0,
                "aud": 65.0, "nzd": 40.0
            },
            "regime": "RANGE",
            "signal_id": 0
        }
        self.monitor._handle_closed(topic, data, "12:00:00")
        captured = capsys.readouterr()
        assert "CLOSED  H1" in captured.out
        assert "RANGE" in captured.out

    def test_handle_closed_empty_forces(self, capsys):
        """Test _handle_closed with empty forces."""
        topic = "closed.d1"
        data = {
            "forces": {},
            "regime": "UNKNOWN"
        }
        self.monitor._handle_closed(topic, data, "12:00:00")
        captured = capsys.readouterr()
        assert "CLOSED  D1" in captured.out

    def test_handle_ticks_root_level(self, capsys):
        """Test _handle_ticks with f_ccy at root level."""
        data = {
            "f_usd": 70.0, "f_eur": 50.0,
            "f_gbp": 65.0, "f_jpy": 35.0,
            "f_cad": 55.0, "f_chf": 50.0,
            "f_aud": 60.0, "f_nzd": 55.0,
            "v_usd": 1.5, "v_gbp": -0.8
        }
        self.monitor._handle_ticks(data, "12:00:00")
        captured = capsys.readouterr()
        assert "TICKS  M1" in captured.out
        assert "v_USD=1.50" in captured.out
        assert "v_GBP=-0.80" in captured.out

    def test_handle_ticks_fallback_ccy(self, capsys):
        """Test _handle_ticks falls back to ccy key."""
        data = {
            "usd": 70.0, "eur": 50.0,
            "gbp": 65.0, "jpy": 35.0,
            "cad": 55.0, "chf": 50.0,
            "aud": 60.0, "nzd": 55.0,
            "v_usd": 1.5, "v_gbp": -0.8
        }
        self.monitor._handle_ticks(data, "12:00:00")
        captured = capsys.readouterr()
        assert "TICKS  M1" in captured.out

    def test_handle_ticks_nested_dict(self, capsys):
        """Test _handle_ticks handles nested dict in f_ccy."""
        data = {
            "f_usd": {"value": 70.0}, "f_eur": {"value": 50.0},
            "f_gbp": {"value": 65.0}, "f_jpy": {"value": 35.0},
            "f_cad": {"value": 55.0}, "f_chf": {"value": 50.0},
            "f_aud": {"value": 60.0}, "f_nzd": {"value": 55.0},
            "v_usd": 1.5, "v_gbp": -0.8
        }
        self.monitor._handle_ticks(data, "12:00:00")
        captured = capsys.readouterr()
        assert "TICKS  M1" in captured.out


class TestRecvMultipartNoNoblock:
    """Test that recv_multipart is not called with zmq.NOBLOCK."""

    def test_recv_multipart_not_called_with_noblock(self):
        """Verify source code doesn't contain NOBLOCK flag in recv_multipart call."""
        # Read the source file and check
        source_path = Path(__file__).parent.parent / "scripts" / "v10_monitor.py"
        source = source_path.read_text()

        # The run() method should call recv_multipart() without flags=zmq.NOBLOCK
        assert 'recv_multipart()' in source or 'recv_multipart (' in source
        # Should NOT contain NOBLOCK as an argument to recv_multipart (comment "no NOBLOCK" is OK)
        for line in source.split('\n'):
            if 'recv_multipart' in line and 'NOBLOCK' in line:
                # Allow comments saying "no NOBLOCK"
                if 'no NOBLOCK' in line.lower() or '#' in line.split('NOBLOCK')[0]:
                    continue
                pytest.fail(f"Found NOBLOCK in recv_multipart call: {line.strip()}")


class TestFormatFunctions:
    """Test format helper functions."""

    def test_format_force_colors(self):
        """Test format_force returns colored strings."""
        assert "\033[92m" in format_force(75.0)  # Green for >=70
        assert "\033[93m" in format_force(55.0)  # Yellow for >=50
        assert "\033[91m" in format_force(35.0)  # Red for >=30
        assert "\033[90m" in format_force(20.0)  # Gray for <30

    def test_format_regime_colors(self):
        """Test format_regime returns colored strings."""
        assert "\033[92m" in format_regime("TREND_UP")
        assert "\033[91m" in format_regime("TREND_DOWN")
        assert "\033[93m" in format_regime("RANGE")
        assert "\033[95m" in format_regime("CHOP")
        assert "\033[90m" in format_regime("UNKNOWN")


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
