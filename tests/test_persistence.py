"""Tests de sauvegarde / restauration (fournisseur fichier)."""

import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import database as db
import persistence


class PersistenceFileTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.base = Path(self._tmp.name)
        self.db_path = self.base / "editos.db"
        self.backup_path = self.base / "backup.tar.gz"
        self.db_patcher = mock.patch.object(db, "DB_PATH", self.db_path)
        self.db_patcher.start()
        os.environ["EDITOS_PERSIST_PROVIDER"] = "file"
        os.environ["EDITOS_PERSIST_BACKUP_PATH"] = str(self.backup_path)
        persistence._restored = False  # noqa: SLF001
        persistence._dirty = False  # noqa: SLF001

    def tearDown(self) -> None:
        self.db_patcher.stop()
        self._tmp.cleanup()
        for name in ("EDITOS_PERSIST_PROVIDER", "EDITOS_PERSIST_BACKUP_PATH"):
            os.environ.pop(name, None)

    def test_manual_export_import_roundtrip(self) -> None:
        db.init_db()
        db.add_show("https://example.com/only-manual.xml", title="Manuel")
        bundle = persistence.export_bundle_bytes()
        self.db_path.unlink(missing_ok=True)
        persistence.import_bundle_bytes(bundle)
        self.assertTrue(self.db_path.exists())
        urls = [row["rss_url"] for row in db.list_shows()]
        self.assertIn("https://example.com/only-manual.xml", urls)

    def test_ensure_backup_creates_archive(self) -> None:
        db.init_db()
        self.assertFalse(self.backup_path.exists())
        persistence.ensure_backup()
        self.assertTrue(self.backup_path.exists())

    def test_should_defer_sync_on_empty_cloud_without_persistence(self) -> None:
        db.init_db()
        with mock.patch.object(persistence, "running_on_streamlit_cloud", return_value=True):
            with mock.patch.object(persistence, "persistence_enabled", return_value=False):
                self.assertTrue(persistence.should_defer_automatic_sync())

    def test_should_not_defer_when_episodes_exist(self) -> None:
        db.init_db()
        db.add_show("https://example.com/feed.xml", title="Test")
        with db.connect() as conn:
            show_id = conn.execute("SELECT id FROM shows WHERE rss_url LIKE ?", ("%feed.xml",)).fetchone()[0]
            conn.execute(
                """
                INSERT INTO episodes (show_id, guid, title, published_at, pub_date, priority)
                VALUES (?, 'g1', 'Épisode', '2026-11-01T08:00:00', '2026-11-01', 1)
                """,
                (show_id,),
            )
        with mock.patch.object(persistence, "running_on_streamlit_cloud", return_value=True):
            with mock.patch.object(persistence, "persistence_enabled", return_value=False):
                self.assertFalse(persistence.should_defer_automatic_sync())

    def test_roundtrip_restores_shows(self) -> None:
        db.init_db()
        rss = "https://example.com/podcast/feed.xml"
        with mock.patch("rss_fetcher.fetch_feed") as fetch:
            fetch.return_value = mock.Mock(title="Test show")
            db.add_show(rss, title="Test show", category="eco")
        self.assertTrue(self.db_path.exists())
        self.assertTrue(persistence.sync_if_dirty(force=True))
        self.assertTrue(self.backup_path.exists())

        self.db_path.unlink(missing_ok=True)
        persistence._restored = False  # noqa: SLF001
        self.assertTrue(persistence.restore_if_configured())
        db.init_db()
        urls = [row["rss_url"] for row in db.list_shows()]
        self.assertIn(rss, urls)


if __name__ == "__main__":
    unittest.main()