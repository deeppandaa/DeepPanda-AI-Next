"""Tests for enterprise port-conflict environment overrides in desktop.config.Settings."""

from __future__ import annotations

import os
from unittest import TestCase
from unittest.mock import patch

from desktop.config import Settings


class TestPortConflictOverride(TestCase):
    def test_env_overrides_api_and_web_urls(self) -> None:
        with patch.dict(
            os.environ,
            {
                "DEEPPANDA_API_URL": "http://127.0.0.1:8793/",
                "DEEPPANDA_WEB_URL": "http://127.0.0.1:8794/",
            },
            clear=False,
        ):
            loaded = Settings.load()
        self.assertEqual(loaded.api_url, "http://127.0.0.1:8793")
        self.assertEqual(loaded.web_url, "http://127.0.0.1:8794")
