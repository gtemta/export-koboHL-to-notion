import os
import unittest
from unittest import mock

from src.config.settings import Settings


class TestResyncSettings(unittest.TestCase):
    def _settings(self, raw):
        return Settings(
            notion_token="t", notion_database_id="d",
            resync_highlights=Settings._parse_resync(raw))

    def test_empty_means_disabled(self):
        s = self._settings(None)
        self.assertFalse(s.resync_matches("任何書"))
        s = self._settings("  ")
        self.assertFalse(s.resync_matches("任何書"))

    def test_all_matches_everything(self):
        s = self._settings("all")
        self.assertTrue(s.resync_matches("物哀"))
        self.assertTrue(s.resync_matches("anything"))

    def test_substring_match(self):
        s = self._settings("物哀, 主控力")
        self.assertTrue(s.resync_matches("日本美學1：物哀：櫻花落下後"))
        self.assertTrue(s.resync_matches("主控力：全球領導力大師"))
        self.assertFalse(s.resync_matches("迷因"))

    def test_from_env_plumbing(self):
        env = {
            "NOTION_TOKEN": "t", "NOTION_DATABASE_ID": "d",
            "RESYNC_HIGHLIGHTS": "物哀",
        }
        with mock.patch.dict(os.environ, env):
            s = Settings.from_env()
        self.assertEqual(s.resync_highlights, ["物哀"])


if __name__ == "__main__":
    unittest.main()
