"""Regression coverage for exact provider originals belonging to public versions."""

from datetime import date
from hashlib import sha1
from io import BytesIO
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from django.core.files.storage import FileSystemStorage

from cl.scrapers.management.commands import cl_restore_provider_originals as recovery


class ProviderVersionOriginalTest(TestCase):
    path = "pdf/2020/01/01/old-version.pdf"
    parent_path = "pdf/2020/01/01/current-version.pdf"
    content = b"%PDF-1.4\nexact historical edition\n%%EOF\n"
    digest = sha1(content).hexdigest()

    def reference(self, *, parent=22, cluster=10, parent_cluster=10,
                  parent_version=None, parent_path=None, blocked=False,
                  blocked_at=None, docket_blocked=False, docket_date=None,
                  digest=None, pk=21):
        return (
            pk, digest or self.digest, blocked, blocked_at, docket_blocked,
            docket_date, parent, cluster, parent_cluster, parent_version,
            self.parent_path if parent_path is None else parent_path,
        )

    def setUp(self):
        self.directory = TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.storage = FileSystemStorage(location=self.directory.name)
        self.storage_patch = mock.patch.object(recovery, "default_storage", self.storage)
        self.storage_patch.start()
        self.addCleanup(self.storage_patch.stop)
        filter_patch = mock.patch.object(recovery.Opinion.objects, "filter")
        self.filter = filter_patch.start()
        self.addCleanup(filter_patch.stop)
        self.s3 = mock.Mock()
        self.s3.get_object.side_effect = lambda **kwargs: {
            "ContentLength": len(self.content), "Body": BytesIO(self.content),
        }
        self.filter.return_value.values_list.return_value = [self.reference()]

    def restore(self, *, verify_only=False, path=None):
        return recovery.restore_candidate(
            self.s3, "fixture", 21, path or self.path, self.digest,
            verify_only=verify_only,
        )

    def test_distinct_version_original_restores_without_modifying_parent(self):
        from django.core.files.base import ContentFile

        self.storage.save(self.parent_path, ContentFile(b"%PDF-current"))
        # A crawler flag does not make the already published original restricted.
        self.filter.return_value.values_list.return_value = [
            self.reference(blocked=True, blocked_at=date(2020, 1, 1)),
        ]
        def matches(path, digest, **kwargs):
            with self.storage.open(path) as original:
                return sha1(original.read()).hexdigest() == digest

        with mock.patch.object(recovery.OpinionScraper, "stored_archive_digest_matches",
                               side_effect=matches):
            self.assertEqual(self.restore(verify_only=True), "awaiting_verified_original")
            self.s3.get_object.assert_not_called()
            self.assertEqual(self.restore(), "restored")
            self.assertEqual(self.restore(verify_only=True), "already_present")
        with self.storage.open(self.path) as original:
            self.assertEqual(original.read(), self.content)
        with self.storage.open(self.parent_path) as parent:
            self.assertEqual(parent.read(), b"%PDF-current")
        self.s3.get_object.assert_called_once_with(Bucket="fixture", Key=self.path)

    def test_ambiguous_lineage_or_restricted_docket_is_held(self):
        cases = [
            self.reference(parent_cluster=11),
            self.reference(parent_version=23),
            self.reference(parent_path=self.path),
            self.reference(docket_blocked=True),
            self.reference(docket_date=date(2020, 1, 1)),
            self.reference(blocked=True),
        ]
        for row in cases:
            with self.subTest(row=row):
                self.filter.return_value.values_list.return_value = [row]
                self.assertEqual(self.restore(), "held")
        self.s3.get_object.assert_not_called()
        self.assertFalse(self.storage.exists(self.path))

    def test_text_only_current_root_can_preserve_historical_original(self):
        self.filter.return_value.values_list.return_value = [self.reference(parent_path="")]
        with mock.patch.object(recovery.OpinionScraper, "stored_archive_digest_matches", return_value=True):
            self.assertEqual(self.restore(), "restored")
        with self.storage.open(self.path) as original:
            self.assertEqual(original.read(), self.content)

    def test_shared_path_digest_conflict_is_not_restored(self):
        self.filter.return_value.values_list.return_value = [
            self.reference(), self.reference(pk=22, digest="a" * 40),
        ]
        self.assertEqual(self.restore(), "identity_unverified")
        self.s3.get_object.assert_not_called()

    def test_lineage_change_during_download_is_not_restored(self):
        self.filter.return_value.values_list.side_effect = [
            [self.reference()], [self.reference(parent=23)],
        ]
        self.assertEqual(self.restore(), "identity_unverified")
        self.assertFalse(self.storage.exists(self.path))

    def test_wrong_publisher_digest_is_not_restored(self):
        self.s3.get_object.side_effect = lambda **kwargs: {
            "ContentLength": 8, "Body": BytesIO(b"%PDF-bad"),
        }
        self.assertEqual(self.restore(), "native_guard_refused")
        self.assertFalse(self.storage.exists(self.path))

    def test_versioned_federal_path_keeps_native_guard(self):
        with mock.patch.object(recovery.OpinionScraper, "is_federal_archive_original",
                               return_value=False) as guard:
            self.assertEqual(self.restore(path="recap/invalid/file.pdf"), "native_guard_refused")
        guard.assert_called_once()
        self.s3.get_object.assert_not_called()
