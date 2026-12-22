"""Regression coverage for exact provider originals belonging to public versions."""

from datetime import date
from hashlib import sha1
from io import BytesIO
from tempfile import TemporaryDirectory
from types import SimpleNamespace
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
                  digest=None, pk=21, source="CS"):
        return (
            pk, digest or self.digest, blocked, blocked_at, docket_blocked,
            docket_date, parent, cluster, parent_cluster, parent_version,
            self.parent_path if parent_path is None else parent_path, source,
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

    def stored_cross_cluster_pair(self, *, is_html=False):
        from django.core.files.base import ContentFile

        if is_html:
            self.path = "html/2026/12/14/provider.html"
            self.parent_path = "html/2026/12/14/canonical.html"
            self.content = b"<html><body>Provider edition</body></html>"
            parent_content = b"<html><body>Canonical edition</body></html>"
        else:
            parent_content = b"%PDF-1.4\ncanonical edition\n%%EOF\n"
        self.digest = sha1(self.content).hexdigest()
        parent_digest = sha1(parent_content).hexdigest()
        def cluster():
            return SimpleNamespace(
                case_name="Public v. Example", date_filed=date(2026, 12, 14),
                source="C", blocked=True, date_blocked=date(2026, 12, 14),
                docket=SimpleNamespace(court_id="colo", docket_number="26SA100",
                                       blocked=False, date_blocked=None),
            )
        parent = SimpleNamespace(
            pk=22, sha1=parent_digest, cluster_id=11, cluster=cluster(),
            main_version_id=None, main_version=None, type="010combined",
            local_path=SimpleNamespace(name=self.parent_path),
        )
        target = SimpleNamespace(
            pk=21, sha1=self.digest, cluster_id=10, cluster=cluster(),
            main_version_id=22, main_version=parent, type="010combined",
            local_path=SimpleNamespace(name=self.path),
        )
        alias_rows, parent_rows = mock.Mock(), mock.Mock()
        alias_rows.values_list.return_value = [self.reference(
            parent_cluster=11, blocked=True, blocked_at=date(2026, 12, 14), source="C",
        )]
        alias_rows.select_related.return_value = [target]
        parent_rows.values_list.return_value = [self.reference(
            pk=22, parent=None, cluster=11, digest=parent_digest,
            blocked=True, blocked_at=date(2026, 12, 14), source="C",
        )]
        self.filter.side_effect = lambda **kwargs: (
            alias_rows if kwargs["local_path"] == self.path else parent_rows
        )
        self.storage.save(self.path, ContentFile(self.content))
        self.storage.save(self.parent_path, ContentFile(parent_content))
        return target, parent, alias_rows, parent_content

    def test_existing_cross_cluster_public_original_is_verified_without_writing(self):
        target, parent, _, parent_content = self.stored_cross_cluster_pair()
        def matches(path, digest, **kwargs):
            with self.storage.open(path, "rb") as original:
                return sha1(original.read()).hexdigest() == digest
        with (mock.patch.object(recovery.OpinionScraper, "stored_archive_digest_matches",
                               side_effect=matches),
              mock.patch.object(recovery.RECAPDocument.objects, "filter") as recap,
              mock.patch.object(self.storage, "save", wraps=self.storage.save) as write):
            recap.return_value.exists.return_value = False
            self.assertEqual(self.restore(verify_only=True), "already_present")
            self.assertEqual(self.restore(), "already_present")
            write.assert_not_called()
        self.s3.get_object.assert_not_called()
        self.assertEqual(target.main_version_id, parent.pk)
        with self.storage.open(self.path, "rb") as stored:
            self.assertEqual(stored.read(), self.content)
        with self.storage.open(self.parent_path, "rb") as stored:
            self.assertEqual(stored.read(), parent_content)

    def test_existing_html_alias_requires_matching_identity_and_exact_both_originals(self):
        target, parent, rows, parent_content = self.stored_cross_cluster_pair(is_html=True)
        def matches(path, digest, **kwargs):
            with self.storage.open(path, "rb") as original:
                return sha1(original.read()).hexdigest() == digest
        with (mock.patch.object(recovery, "get_extension", return_value=".html"),
              mock.patch.object(recovery.OpinionScraper, "stored_archive_digest_matches",
                               side_effect=matches),
              mock.patch.object(recovery.RECAPDocument.objects, "filter") as recap):
            recap.return_value.exists.return_value = False
            self.assertEqual(self.restore(verify_only=True), "already_present")
            for obj, attr, bad in (
                (parent.cluster.docket, "court_id", "ohio"),
                (parent.cluster.docket, "docket_number", "26SA999"),
                (parent.cluster, "case_name", "Different v. Example"),
                (parent.cluster, "date_filed", date(2026, 12, 15)),
                (parent, "main_version_id", 23),
                (target.cluster, "date_blocked", None),
                (target, "type", "020lead"),
                (parent.local_path, "name", self.path),
            ):
                with self.subTest(attribute=attr), mock.patch.object(obj, attr, bad):
                    self.assertEqual(self.restore(), "held")
            rows.select_related.return_value = [target, parent]
            self.assertEqual(self.restore(), "held")
            rows.select_related.return_value = [target]
            recap.return_value.exists.return_value = True
            self.assertEqual(self.restore(), "held")
            recap.return_value.exists.return_value = False
            from django.core.files.base import ContentFile
            self.storage.delete(self.parent_path)
            self.storage.save(self.parent_path, ContentFile(b"<html>Wrong parent</html>"))
            self.assertEqual(self.restore(), "held")
            self.storage.delete(self.parent_path)
            self.storage.save(self.parent_path, ContentFile(parent_content))
            self.storage.delete(self.path)
            self.assertEqual(self.restore(), "held")
            self.storage.save(self.path, ContentFile(b"<html>Wrong alias</html>"))
            self.assertEqual(self.restore(), "held")
        self.s3.get_object.assert_not_called()

    def test_ambiguous_lineage_or_restricted_docket_is_held(self):
        cases = [
            self.reference(parent_cluster=11),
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

    def test_shared_path_with_stored_bytes_uses_native_distinct_edition_guard(self):
        self.filter.return_value.values_list.return_value = [
            self.reference(), self.reference(pk=22, digest="a" * 40),
        ]
        from django.core.files.base import ContentFile
        self.storage.save(self.path, ContentFile(self.content))
        with mock.patch.object(recovery, "restore_distinct_original", return_value="restored") as split:
            self.assertEqual(self.restore(), "restored")
            split.assert_called_once_with(self.s3, "fixture", 21, self.path, self.digest, is_html=False)
            self.assertEqual(self.restore(verify_only=True), "identity_unverified")

    def test_lineage_change_during_download_is_not_restored(self):
        self.filter.return_value.values_list.side_effect = [
            [self.reference()], [self.reference(parent=23)],
        ]
        self.assertEqual(self.restore(), "identity_unverified")
        self.assertFalse(self.storage.exists(self.path))

    def test_distinct_original_in_verified_version_chain(self):
        self.filter.return_value.values_list.return_value = [
            self.reference(parent_version=23),
        ]
        with mock.patch.object(recovery.Opinion.objects, "filter") as rows:
            rows.return_value.values_list.side_effect = lambda *fields: (
                [self.reference(parent_version=23)] if len(fields) == 12
                else mock.Mock(first=mock.Mock(return_value=(10, None, "terminal.pdf")))
            )
            with mock.patch.object(recovery.OpinionScraper, "stored_archive_digest_matches", return_value=True):
                self.assertEqual(self.restore(), "restored")
        with self.storage.open(self.path) as original:
            self.assertEqual(original.read(), self.content)

    def test_version_lineage_rejects_cycles_missing_terminal_and_shared_target(self):
        for record in (None, (11, None, "terminal.pdf"),
                       (10, 21, "terminal.pdf"), (10, None, self.path)):
            with self.subTest(record=record), mock.patch.object(recovery.Opinion.objects, "filter") as rows:
                rows.return_value.values_list.return_value.first.return_value = record
                self.assertFalse(recovery.verified_version_lineage(
                    21, 10, self.path, 22, 10, 23, self.parent_path,
                ))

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

    def test_merged_federal_source_preserves_versioned_original(self):
        docket = SimpleNamespace(court_id="nysd", pacer_case_id="12345",
                                 court=SimpleNamespace(jurisdiction=recovery.Court.FEDERAL_DISTRICT))
        cluster = SimpleNamespace(source="GS", docket=docket)
        opinion = SimpleNamespace(main_version_id=22, cluster=cluster)
        path = "recap/gov.uscourts.nysd.12345/gov.uscourts.nysd.12345.17.0_2.pdf"
        originals = [SimpleNamespace(pk=21)]
        with (mock.patch.object(recovery.OpinionScraper, "is_federal_archive_original", return_value=False),
              mock.patch.object(recovery.Opinion.objects, "select_related") as select,
              mock.patch.object(recovery.Docket.objects, "filter") as aliases,
              mock.patch.object(recovery.RECAPDocument.objects, "filter") as documents):
            select.return_value.filter.return_value.first.return_value = opinion
            aliases.return_value.filter.return_value.exists.return_value = False
            documents.return_value.exists.return_value = False
            self.assertTrue(recovery.verified_federal_source_original(path, originals))
            self.assertFalse(recovery.verified_federal_source_original(path.replace("12345", "12346"), originals))
            self.assertFalse(recovery.verified_federal_source_original(path, originals * 2))
            opinion.main_version_id = None
            self.assertTrue(recovery.verified_federal_source_original(path, originals))
            aliases.return_value.filter.return_value.exists.return_value = True
            self.assertFalse(recovery.verified_federal_source_original(path, originals))
            aliases.return_value.filter.return_value.exists.return_value = False
            opinion.main_version_id = 22
            cluster.source = "S"
            self.assertFalse(recovery.verified_federal_source_original(path, originals))
            cluster.source = "GS"
            aliases.return_value.filter.return_value.exists.return_value = True
            self.assertFalse(recovery.verified_federal_source_original(path, originals))
            aliases.return_value.filter.return_value.exists.return_value = False
            documents.return_value.exists.return_value = True
            self.assertFalse(recovery.verified_federal_source_original(path, originals))

    def test_current_merged_federal_original_uses_exact_source_identity(self):
        path = "recap/gov.uscourts.nhd.12345/gov.uscourts.nhd.12345.17.0.pdf"
        self.filter.return_value.values_list.return_value = [
            self.reference(parent=None, source="GS"),
        ]
        self.filter.return_value.exists.return_value = False
        with (mock.patch.object(recovery, "verified_federal_source_original",
                                return_value=True) as guard,
              mock.patch.object(recovery.OpinionScraper, "stored_archive_digest_matches",
                                return_value=True)):
            self.assertEqual(self.restore(path=path), "restored")
            self.assertEqual(guard.call_count, 2)
        with self.storage.open(path) as original:
            self.assertEqual(original.read(), self.content)

    def test_current_prefixed_public_original_uses_native_pdf_validation(self):
        self.content = b"\r\n" + self.content
        self.digest = sha1(self.content).hexdigest()
        self.filter.return_value.values_list.return_value = [self.reference(parent=None)]
        response = mock.Mock(status_code=200)
        response.json.return_value = 3
        with (mock.patch.object(recovery.OpinionScraper, "check_archive_original_paths"),
              mock.patch.object(recovery.OpinionScraper, "archive_pdf_header_matches", return_value=False),
              mock.patch.object(recovery, "get_extension", return_value=".pdf"),
              mock.patch.object(recovery, "microservice", new=mock.AsyncMock(return_value=response)),
              mock.patch.object(recovery.OpinionScraper, "stored_archive_digest_matches", return_value=True)):
            self.assertEqual(self.restore(), "restored")
            self.assertEqual(self.restore(verify_only=True), "already_present")
        with self.storage.open(self.path) as original:
            self.assertEqual(original.read(), self.content)

    def test_current_prefixed_original_refuses_invalid_native_pdf(self):
        self.content = b"\r\n" + self.content
        self.digest = sha1(self.content).hexdigest()
        self.filter.return_value.values_list.return_value = [self.reference(parent=None)]
        response = mock.Mock(status_code=200)
        response.json.return_value = 0
        with (mock.patch.object(recovery.OpinionScraper, "check_archive_original_paths"),
              mock.patch.object(recovery.OpinionScraper, "archive_pdf_header_matches", return_value=False),
              mock.patch.object(recovery, "get_extension", return_value=".pdf"),
              mock.patch.object(recovery, "microservice", new=mock.AsyncMock(return_value=response))):
            self.assertEqual(self.restore(), "native_guard_refused")
        self.assertFalse(self.storage.exists(self.path))

    def test_verified_prefixed_version_preserves_all_source_bytes(self):
        self.content = b"\r\n" + self.content
        self.digest = sha1(self.content).hexdigest()
        self.filter.return_value.values_list.return_value = [self.reference()]
        response = mock.Mock(status_code=200)
        response.json.return_value = 3
        with (mock.patch.object(recovery.OpinionScraper, "archive_pdf_header_matches", return_value=False),
              mock.patch.object(recovery, "get_extension", return_value=".pdf"),
              mock.patch.object(recovery, "microservice", new=mock.AsyncMock(return_value=response)) as page_count,
              mock.patch.object(recovery.OpinionScraper, "stored_archive_digest_matches", return_value=True)):
            self.assertEqual(self.restore(), "restored")
            self.assertEqual(self.restore(verify_only=True), "already_present")
            self.assertEqual(page_count.call_count, 2)
        with self.storage.open(self.path) as original:
            self.assertEqual(original.read(), self.content)

    def test_prefixed_version_requires_native_pdf_validation(self):
        self.content = b"preamble\n" + self.content
        self.digest = sha1(self.content).hexdigest()
        self.filter.return_value.values_list.return_value = [self.reference()]
        response = mock.Mock(status_code=200)
        response.json.return_value = 0
        with (mock.patch.object(recovery.OpinionScraper, "archive_pdf_header_matches", return_value=False),
              mock.patch.object(recovery, "get_extension", return_value=".pdf"),
              mock.patch.object(recovery, "microservice", new=mock.AsyncMock(return_value=response))):
            self.assertEqual(self.restore(), "native_guard_refused")
        self.assertFalse(self.storage.exists(self.path))

    def test_historical_pdf_reuses_native_large_archive_bound(self):
        self.filter.return_value.values_list.return_value = [self.reference()]
        with (mock.patch.object(recovery.OpinionScraper, "archive_original_byte_limit", return_value=8),
              mock.patch.object(recovery.OpinionScraper, "stored_archive_digest_matches", return_value=True)):
            self.assertEqual(self.restore(), "restored")
            self.filter.return_value.values_list.return_value = [self.reference(parent=None)]
            self.storage.delete(self.path)
            self.assertEqual(self.restore(), "object_too_large")

    def test_consistent_docket_crawler_flag_preserves_public_original(self):
        self.filter.return_value.values_list.return_value = [self.reference(
            parent=None, docket_blocked=True, docket_date=date(2020, 1, 1))]
        with mock.patch.object(recovery.OpinionScraper, "stored_archive_digest_matches", return_value=True):
            self.assertEqual(self.restore(), "restored")
            self.assertEqual(self.restore(verify_only=True), "already_present")
        with self.storage.open(self.path) as original:
            self.assertEqual(original.read(), self.content)

    def test_docket_crawler_flag_without_public_source_provenance_is_held(self):
        self.filter.return_value.values_list.return_value = [self.reference(
            docket_blocked=True, docket_date=date(2020, 1, 1), source="M")]
        self.assertEqual(self.restore(), "held")
        self.s3.get_object.assert_not_called()

    def test_current_federal_docket_crawler_flag_retains_canonical_path_guards(self):
        docket = SimpleNamespace(court_id="nysd", pacer_case_id="12345",
                                 blocked=True, date_blocked=date(2020, 1, 1),
                                 court=SimpleNamespace(jurisdiction=recovery.Court.FEDERAL_DISTRICT))
        opinion = SimpleNamespace(main_version_id=None, cluster=SimpleNamespace(source="G", docket=docket))
        path = "recap/gov.uscourts.nysd.12345/gov.uscourts.nysd.12345.17.0.pdf"
        originals = [SimpleNamespace(pk=21)]
        with (mock.patch.object(recovery.OpinionScraper, "is_federal_archive_original", return_value=False),
              mock.patch.object(recovery.Opinion.objects, "select_related") as select,
              mock.patch.object(recovery.Docket.objects, "filter") as aliases,
              mock.patch.object(recovery.RECAPDocument.objects, "filter") as documents):
            select.return_value.filter.return_value.first.return_value = opinion
            aliases.return_value.filter.return_value.exists.return_value = False
            documents.return_value.exists.return_value = False
            self.assertTrue(recovery.verified_federal_source_original(path, originals, docket_index_flagged=True))
            self.assertFalse(recovery.verified_federal_source_original(path, originals))
            self.assertFalse(recovery.verified_federal_source_original(path.replace("12345", "12346"), originals, docket_index_flagged=True))
            aliases.return_value.filter.return_value.exists.return_value = True
            self.assertFalse(recovery.verified_federal_source_original(path, originals, docket_index_flagged=True))
            aliases.return_value.filter.return_value.exists.return_value = False
            documents.return_value.exists.return_value = True
            self.assertFalse(recovery.verified_federal_source_original(path, originals, docket_index_flagged=True))

    def test_bankruptcy_original_requires_exact_canonical_public_archive(self):
        docket = SimpleNamespace(court_id="nysb", pacer_case_id="12345", blocked=False, date_blocked=None,
                                 court=SimpleNamespace(jurisdiction=recovery.Court.FEDERAL_BANKRUPTCY))
        opinion = SimpleNamespace(main_version_id=None, cluster=SimpleNamespace(source="G", docket=docket))
        path = "recap/gov.uscourts.nysb.12345/gov.uscourts.nysb.12345.17.0.pdf"
        originals = [SimpleNamespace(pk=21)]
        with (mock.patch.object(recovery.OpinionScraper, "is_federal_archive_original", return_value=False),
              mock.patch.object(recovery.Opinion.objects, "select_related") as select,
              mock.patch.object(recovery.Docket.objects, "filter") as aliases,
              mock.patch.object(recovery.RECAPDocument.objects, "filter") as docs):
            select.return_value.filter.return_value.first.return_value = opinion
            aliases.return_value.filter.return_value.exists.return_value = False
            docs.return_value.exists.return_value = False
            self.assertTrue(recovery.verified_federal_source_original(path, originals))
            self.assertFalse(recovery.verified_federal_source_original(path.replace("12345", "12346"), originals))
            docket.court.jurisdiction = recovery.Court.FEDERAL_DISTRICT
            self.assertFalse(recovery.verified_federal_source_original(path, originals))
            docket.court.jurisdiction = recovery.Court.FEDERAL_BANKRUPTCY
            docs.return_value.exists.return_value = True
            self.assertFalse(recovery.verified_federal_source_original(path, originals))
