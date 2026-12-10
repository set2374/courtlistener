"""Regression controls for checkpoints in verified publisher archives."""

from datetime import date
from hashlib import sha1
from io import BytesIO
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import AsyncMock, Mock, patch

from django.core.files.base import ContentFile
from django.core.management.base import CommandError
from juriscraper.lib.exceptions import InvalidDocumentError

from cl.scrapers.management.commands import cl_scrape_opinions as scraper


COURT = SimpleNamespace(pk="delsuperct")
FILED = date(2026, 12, 4)
DOCKET = "N25C-12-316 MAA CCLD"
URL = "https://courts.delaware.gov/opinions/download.aspx?id=404420"
ALIAS = "http://courts.delaware.gov/Opinions/Download.aspx?id=404420"
NEXT = URL.replace("404420", "404421")
PDF = b"%PDF-1.7\nverified archive bytes\n"
DIGEST = sha1(PDF).hexdigest()
PUBLIC = (False, None, False, None, None)


class Roster(list):
    def publisher_original_aliases(self, url):
        return (ALIAS,) if url == URL else (url,)


def item(url=URL, docket=DOCKET):
    return {"download_urls": url, "docket_numbers": docket, "case_dates": FILED}


def queryset(rows):
    query = Mock()
    query.annotate.return_value = query
    query.values_list.return_value = query
    query.iterator.return_value = iter(rows)
    return query


def stored(url=URL, docket=DOCKET, pk=60, path="true.pdf", digest=DIGEST, flags=PUBLIC, chars=100):
    return (url, COURT.pk, docket, FILED, pk, digest, path, chars, *flags)


def native_docket(pk, number=DOCKET, caption="Tilton v. Stila Styles, LLC", *, blocked=False):
    return SimpleNamespace(pk=pk, docket_number=number, docket_number_raw=number,
                           case_name=caption, blocked=blocked, date_blocked=None)


class QualifiedArchiveTest(TestCase):
    def archive_checkpoint(self, rows, *, originals=None, verified_links=None):
        query = queryset(rows)
        held = set()
        storage = Mock(
            exists=Mock(return_value=True),
            open=Mock(side_effect=lambda path, mode: BytesIO((originals or {}).get(path, PDF))),
        )
        lookup = Mock(return_value=query)
        if verified_links is not None:
            edges = Mock()
            edges.values_list.return_value = verified_links
            lookup.side_effect = (query, edges)
        with (
            patch.object(scraper, "Opinion", objects=Mock(filter=lookup)),
            patch.object(scraper, "default_storage", storage),
        ):
            actual = scraper.Command.published_original_checkpoint(
                Roster((item(), item(NEXT))), COURT, held_urls=held
            )
            self.assertIn(ALIAS, lookup.call_args_list[0].kwargs["download_url__in"])
            if verified_links is not None and len(lookup.call_args_list) > 1:
                criteria = lookup.call_args.kwargs
                self.assertEqual(criteria["cluster_id"].name, "main_version__cluster_id")
                self.assertIs(criteria["main_version__main_version_id__isnull"], True)
        return actual, held

    def test_same_publisher_locator_accepts_a_verified_current_edition(self):
        older = stored(pk=59, path="historical.pdf", digest="a" * 40, flags=(*PUBLIC[:4], 60))
        result, holds = self.archive_checkpoint(
            [older, stored(ALIAS), stored(NEXT, pk=61)],
            verified_links=[(59, 60)],
        )
        self.assertEqual(result, {URL: (60, DIGEST, 100), NEXT: (61, DIGEST, 100)})
        self.assertEqual(holds, set())

    def test_same_publisher_locator_keeps_unverified_version_families_on_hold(self):
        older = stored(pk=59, path="historical.pdf", digest="a" * 40, flags=(*PUBLIC[:4], 60))
        for current, verified_links, originals in (
            (stored(ALIAS), [], {}),
            (stored(NEXT), [(59, 60)], {}),
            (stored(ALIAS, pk=62), [(59, 60)], {}),
            (stored(ALIAS, chars=0), [(59, 60)], {}),
            (stored(ALIAS, flags=(False, None, True, FILED, None)), [(59, 60)], {}),
            (stored(ALIAS), [(59, 60)], {"true.pdf": b"wrong bytes"}),
        ):
            with self.subTest(current=current, verified_links=verified_links, originals=originals):
                result, holds = self.archive_checkpoint(
                    [older, current], verified_links=verified_links, originals=originals,
                )
                self.assertNotIn(URL, result)
                self.assertEqual(holds, {URL})

    def test_exact_public_aliases_count_once_after_actual_bytes_match(self):
        result, holds = self.archive_checkpoint([
            stored(), stored(ALIAS, pk=59, path="same.pdf"),
        ])
        self.assertEqual(result, {URL: (59, DIGEST, 100)})
        self.assertEqual(holds, set())

    def test_conflicting_or_private_original_blocks_only_its_publisher_row(self):
        for conflict in (
            stored(ALIAS, docket="another docket"),
            stored(ALIAS, flags=(True, FILED, False, None, None)),
            stored(ALIAS, path="mismatched.pdf"),
        ):
            with self.subTest(conflict=conflict):
                result, holds = self.archive_checkpoint(
                    [stored(), conflict, stored(NEXT, pk=61)],
                    originals={"mismatched.pdf": b"different contents"},
                )
                self.assertEqual(result, {NEXT: (61, DIGEST, 100)})
                self.assertEqual(holds, {URL})

    def test_single_reference_with_different_physical_bytes_is_held(self):
        result, holds = self.archive_checkpoint(
            [stored(), stored(NEXT, pk=61, path="right.pdf")],
            originals={"true.pdf": b"a different public original"},
        )
        self.assertEqual(result, {NEXT: (61, DIGEST, 100)})
        self.assertEqual(holds, {URL})

    def test_delaware_checkpoint_requires_same_ccld_identity_and_literal_native_fields(self):
        source = Roster([dict(item(docket="N25C-12-316-MAA CCLD"), case_names="First v. Second")])
        for raw_docket, title, flags, passed in (
            (DOCKET, "First v. Second", PUBLIC, True),
            (DOCKET.replace("MAA", "SKR"), "First v. Second", PUBLIC, False),
            (DOCKET, "Second v. First", PUBLIC, False),
            (DOCKET, "First v. Second", (True, FILED, False, None, None), False),
        ):
            with self.subTest(raw_docket=raw_docket, title=title, flags=flags):
                held = set()
                lookup = queryset([stored(flags=flags)])
                details = Mock()
                details.values_list.return_value.first.return_value = (raw_docket, title)
                storage = Mock(exists=Mock(return_value=True), open=Mock(return_value=BytesIO(PDF)))
                with (
                    patch.object(scraper, "Opinion", objects=Mock(filter=Mock(side_effect=[lookup, details]))),
                    patch.object(scraper, "default_storage", storage),
                ):
                    result = scraper.Command.published_original_checkpoint(source, COURT, held_urls=held)
                self.assertEqual(result, {URL: (60, DIGEST, 100)} if passed else {})
                self.assertEqual(held, set() if passed else {URL})

    def test_legacy_checkpoint_still_raises_on_conflict(self):
        query = queryset([stored(docket="wrong docket")])
        with patch.object(scraper, "Opinion", objects=Mock(filter=Mock(return_value=query))):
            with self.assertRaises(CommandError):
                scraper.Command.published_original_checkpoint([item()], COURT)

    def test_digest_witness_must_be_current_public_and_share_exact_identity(self):
        native = (COURT.pk, DOCKET, FILED, "true.pdf", 100, *PUBLIC)
        storage = Mock(exists=Mock(return_value=True), open=Mock(side_effect=lambda *args: BytesIO(PDF)))
        with patch.object(scraper, "default_storage", storage):
            with patch.object(scraper, "Opinion", objects=Mock(filter=Mock(return_value=queryset([native])))):
                self.assertTrue(scraper.Command.archive_digest_already_held(item(), COURT, DIGEST))
            wrong = ("wrong court", *native[1:])
            with patch.object(scraper, "Opinion", objects=Mock(filter=Mock(return_value=queryset([wrong])))):
                with self.assertRaises(InvalidDocumentError):
                    scraper.Command.archive_digest_already_held(item(), COURT, DIGEST)

    def test_same_day_distinct_publisher_editions_coexist_without_releasing_holds(self):
        site = SimpleNamespace(publisher_docket_family=lambda docket: docket.split()[0])
        families = Mock(only=Mock(return_value=[native_docket(19)]))
        for siblings, inline_hold in (([(ALIAS, False, None, 19)], False),
                                      ([("provider-only", False, None, 19)], True),
                                      ([(ALIAS, True, FILED, 19)], True)):
            with (
                self.subTest(siblings=siblings),
                patch.object(scraper, "Docket", objects=Mock(filter=Mock(return_value=families))),
                patch.object(scraper, "Opinion", objects=Mock(filter=Mock(return_value=queryset(siblings)))),
            ):
                if inline_hold:
                    with self.assertRaises(InvalidDocumentError):
                        scraper.Command.check_archive_docket_edition(site, item(NEXT), COURT, {URL, ALIAS, NEXT})
                else:
                    scraper.Command.check_archive_docket_edition(site, item(NEXT), COURT, {URL, ALIAS, NEXT})

    def test_docket_family_can_bind_the_only_exact_docket_with_matching_caption(self):
        site = SimpleNamespace(publisher_docket_family=lambda docket: docket.split()[0])
        selected = native_docket(19)
        alias = native_docket(20, DOCKET.rsplit(" ", 1)[0])
        document = dict(item(), case_names="Tilton et al. v. Stila Styles, LLC")
        families = Mock(only=Mock(return_value=[selected, alias]))
        with (
            patch.object(scraper, "Docket", objects=Mock(filter=Mock(return_value=families))),
            patch.object(scraper, "Opinion", objects=Mock(filter=Mock(return_value=queryset([])))) as opinion,
        ):
            self.assertIs(scraper.Command.check_archive_docket_edition(site, document, COURT, {URL}), selected)
            self.assertEqual(opinion.objects.filter.call_args.kwargs["cluster__docket_id__in"], [19,20])

    def test_single_delaware_alias_resolves_one_existing_docket_and_preserves_holds(self):
        official = dict(item(docket="N25C-12-316-MAA CCLD"), case_names="First v. Second")
        site = SimpleNamespace(publisher_docket_family=lambda docket: docket[:12])
        native = native_docket(19, caption="First v. Second")
        for caption, siblings, allowed in (
            ("First v. Second", [(ALIAS, False, None, 19)], True),
            ("Second v. First", [(ALIAS, False, None, 19)], False),
            ("First v. Second", [(ALIAS, True, FILED, 19)], False),
            ("First v. Second", [("outside-archive", False, None, 19)], False),
        ):
            with self.subTest(caption=caption, siblings=siblings):
                native.case_name = caption
                families = Mock(only=Mock(return_value=[native]))
                with (
                    patch.object(scraper, "Docket", objects=Mock(filter=Mock(return_value=families))),
                    patch.object(scraper, "Opinion", objects=Mock(filter=Mock(return_value=queryset(siblings)))),
                ):
                    if allowed:
                        result = scraper.Command.check_archive_docket_edition(site, official, COURT, {URL, ALIAS})
                        self.assertIs(result, native)
                    else:
                        with self.assertRaises(InvalidDocumentError):
                            scraper.Command.check_archive_docket_edition(site, official, COURT, {URL, ALIAS})

    def test_docket_family_requires_unique_number_and_complete_caption(self):
        site = SimpleNamespace(publisher_docket_family=lambda docket: docket.split()[0])
        selected = native_docket(19)
        alias = native_docket(20, DOCKET.rsplit(" ", 1)[0])
        document = dict(item(), case_names="Tilton v. Stila Styles, LLC")
        controls = (
            ([selected, native_docket(20)], document, COURT, []),
            ([selected, alias], dict(document, case_names="Other Party v. Stila Styles, LLC"), COURT, []),
            ([selected, alias], dict(document, case_names="Stila Styles, LLC v. Tilton"), COURT, []),
            ([selected, native_docket(20, alias.docket_number, blocked=True)], document, COURT, []),
            ([selected, alias], document, COURT, [(URL, False, None, 20)]),
            ([selected, alias], document, SimpleNamespace(pk="othercourt"), []),
        )
        for family, source, court, editions in controls:
            family_query = Mock(only=Mock(return_value=family))
            with (
                self.subTest(family=family, source=source, court=court, editions=editions),
                patch.object(scraper, "Docket", objects=Mock(filter=Mock(return_value=family_query))),
                patch.object(scraper, "Opinion", objects=Mock(filter=Mock(return_value=queryset(editions)))),
            ):
                with self.assertRaises(InvalidDocumentError):
                    scraper.Command.check_archive_docket_edition(site, source, court, {URL})


class QualifiedArchiveSweepTest(IsolatedAsyncioTestCase):
    async def test_conflict_holds_do_not_stop_verified_new_rows(self):
        known = item()
        conflicting = item(NEXT)
        new = item(URL.replace("404420", "404422"))
        site = Roster((known, conflicting, new))
        site.court_id = "juriscraper.opinions.united_states.state.delsuperct"
        site.url = "https://courts.delaware.gov/publisher-example"
        site.hash = "archive"
        site.cookies = None
        site.recheck_all_published_documents = True
        site.checkpoint_published_originals = True
        site.download_content = AsyncMock(return_value=PDF)
        site.qualify_publisher_original = AsyncMock()
        command = scraper.Command()
        verified_docket = native_docket(19)

        def checkpoint(_site, _court, *, puerto_rico_ledger, held_urls, missing_originals):
            self.assertEqual(missing_originals, {})
            self.assertFalse(puerto_rico_ledger)
            held_urls.add(NEXT)
            return {URL: (61, DIGEST, 30)}

        with (
            patch.object(scraper, "Court", objects=SimpleNamespace(aget=AsyncMock(return_value=COURT))),
            patch.object(command, "published_original_checkpoint", side_effect=checkpoint),
            patch.object(command, "archive_digest_already_held", return_value=False),
            patch.object(command, "check_archive_docket_edition", return_value=verified_docket) as editions,
            patch.object(command, "ingest_a_case", new_callable=AsyncMock) as ingest,
            patch.object(scraper.DupChecker, "abort_by_url_hash", return_value=False),
        ):
            with self.assertRaisesRegex(CommandError, "1 opinion"):
                await command.scrape_court(site)
        self.assertEqual([call.args[0] for call in site.download_content.await_args_list], [new["download_urls"]])
        site.qualify_publisher_original.assert_awaited_once_with(new, PDF)
        self.assertEqual(editions.call_args.args[3], {URL, ALIAS, NEXT, new["download_urls"]})
        ingest.assert_awaited_once()
        self.assertEqual(ingest.await_args.args[0]["content"], PDF)
        self.assertIs(ingest.await_args.kwargs["resolved_docket"], verified_docket)


    async def test_separators_share_editions_only_for_the_same_ordered_caption(self):
        first = dict(item(), case_names="First v. Second")
        agreed = dict(item(NEXT), case_names="First v. Second")
        changed = dict(item(URL.replace("404420", "404423")), case_names="Second v. First")
        added = dict(item(URL.replace("404420", "404422"), docket="N25C-12-316-MAA CCLD"),
                     case_names="First v. Second")
        site = Roster((first, agreed, changed, added))
        site.court_id = "juriscraper.opinions.united_states.state.delsuperct"
        site.url = URL
        site.hash = "archive"
        site.cookies = None
        site.recheck_all_published_documents = True
        site.checkpoint_published_originals = True
        site.download_content = AsyncMock(return_value=PDF)
        site.qualify_publisher_original = AsyncMock()
        command = scraper.Command()
        prior = {row["download_urls"]: (61, DIGEST, 30) for row in (first, agreed, changed)}
        with (
            patch.object(scraper, "Court", objects=SimpleNamespace(aget=AsyncMock(return_value=COURT))),
            patch.object(command, "published_original_checkpoint", return_value=prior),
            patch.object(command, "archive_digest_already_held", return_value=False),
            patch.object(command, "check_archive_docket_edition", return_value=native_docket(19)) as editions,
            patch.object(command, "ingest_a_case", new_callable=AsyncMock),
            patch.object(scraper.DupChecker, "abort_by_url_hash", return_value=False),
        ):
            await command.scrape_court(site, full_crawl=True)
        self.assertEqual(editions.call_args.args[3], {URL, ALIAS, NEXT, added["download_urls"]})

    async def test_missing_file_restores_without_creating_a_duplicate_opinion(self):
        site = Roster([item()])
        site.court_id = "juriscraper.opinions.united_states.state.delsuperct"
        site.url = URL
        site.hash = "archive"
        site.cookies = None
        site.recheck_all_published_documents = True
        site.checkpoint_published_originals = True
        site.download_content = AsyncMock(return_value=PDF)
        site.qualify_publisher_original = AsyncMock()
        original = scraper.ArchiveOriginal(60, DIGEST, "pdf/2026/12/04/stored.pdf", 100)
        command = scraper.Command()

        def checkpoint(_site, _court, *, puerto_rico_ledger, held_urls, missing_originals):
            self.assertFalse(puerto_rico_ledger)
            self.assertEqual(held_urls, set())
            missing_originals[URL] = [original]
            return {}

        with (
            patch.object(scraper, "Court", objects=SimpleNamespace(aget=AsyncMock(return_value=COURT))),
            patch.object(command, "published_original_checkpoint", side_effect=checkpoint),
            patch.object(command, "restore_archive_original", return_value=original) as restore,
            patch.object(command, "ingest_a_case", new_callable=AsyncMock) as ingest,
            patch.object(scraper.DupChecker, "abort_by_url_hash", return_value=False),
        ):
            await command.scrape_court(site)
        restore.assert_called_once_with([original], PDF)
        ingest.assert_not_awaited()
        site.qualify_publisher_original.assert_not_awaited()


class OriginalRestorationTest(TestCase):
    path = "pdf/2026/12/04/stored.pdf"

    def test_missing_public_original_is_separate_from_privacy_hold(self):
        copies = [
            stored(path=self.path),
            stored(NEXT, pk=61, path=self.path, flags=(True, None, False, None, None)),
        ]
        held = set()
        missing = {}
        with (
            patch.object(scraper, "Opinion", objects=Mock(filter=Mock(return_value=queryset(copies)))),
            patch.object(scraper, "default_storage", exists=Mock(return_value=False)),
        ):
            ready = scraper.Command.published_original_checkpoint(
                Roster((item(), item(NEXT))), COURT,
                held_urls=held, missing_originals=missing,
            )
        self.assertEqual(ready, {})
        self.assertEqual(held, {NEXT})
        self.assertEqual(missing, {URL: [scraper.ArchiveOriginal(60, DIGEST, self.path, 100)]})

    def test_exact_delaware_index_private_originals_keep_their_policy(self):
        flags = (True, FILED, False, None, None)
        copies = [stored(path=self.path, flags=flags), stored(NEXT, pk=61, path="held.pdf",
                  flags=(True, FILED, True, None, None))]
        original = scraper.ArchiveOriginal(60, DIGEST, self.path, 100, FILED)
        for exists in (False, True):
            held = set()
            missing = {}
            storage = Mock(exists=Mock(return_value=exists), open=Mock(return_value=BytesIO(PDF)))
            with (
                patch.object(scraper, "Opinion", objects=Mock(filter=Mock(return_value=queryset(copies)))),
                patch.object(scraper, "default_storage", storage),
            ):
                ready = scraper.Command.published_original_checkpoint(
                    Roster((item(), item(NEXT))), COURT, held_urls=held, missing_originals=missing,
                )
            self.assertEqual(held, {NEXT})
            self.assertEqual(missing, {} if exists else {URL: [original]})
            self.assertEqual(ready, {URL: (60, DIGEST, 100)} if exists else {})

    def test_restore_keeps_the_exact_path_when_bytes_and_all_references_match(self):
        original = scraper.ArchiveOriginal(60, DIGEST, self.path, 100)
        row = (original.pk, DIGEST, *PUBLIC)
        metadata = Mock()
        metadata.values_list.return_value = [row]
        storage = Mock(
            exists=Mock(return_value=False), save=Mock(return_value=self.path),
            open=Mock(side_effect=lambda *_: BytesIO(PDF)),
        )
        with (
            patch.object(scraper, "default_storage", storage),
            patch.object(scraper, "Opinion", objects=Mock(filter=Mock(return_value=metadata))),
        ):
            actual = scraper.Command.restore_archive_original([original], PDF)
        self.assertEqual(actual, original)
        path, content = storage.save.call_args.args
        self.assertEqual(path, self.path)
        self.assertEqual(content.read(), PDF)

    def test_restore_refuses_changed_bytes_or_a_private_reference(self):
        original = scraper.ArchiveOriginal(60, DIGEST, self.path, 100)
        metadata = Mock()
        metadata.values_list.return_value = [(original.pk, DIGEST, True, FILED, False, None, None)]
        with (
            patch.object(scraper, "default_storage") as storage,
            patch.object(scraper, "Opinion", objects=Mock(filter=Mock(return_value=metadata))),
        ):
            with self.assertRaisesRegex(InvalidDocumentError, "differ from"):
                scraper.Command.restore_archive_original([original], b"%PDF-1.7 changed")
            with self.assertRaisesRegex(InvalidDocumentError, "identity review"):
                scraper.Command.restore_archive_original([original], PDF)
            storage.save.assert_not_called()

    def test_restore_requires_unchanged_index_privacy_and_single_file_binding(self):
        original = scraper.ArchiveOriginal(60, DIGEST, self.path, 100, FILED)
        reference = (60, DIGEST, True, FILED, False, None, None)
        metadata = Mock()
        storage = Mock(exists=Mock(return_value=False), save=Mock(return_value=self.path),
                       open=Mock(return_value=BytesIO(PDF)))
        with (
            patch.object(scraper, "default_storage", storage),
            patch.object(scraper, "Opinion", objects=Mock(filter=Mock(return_value=metadata))),
        ):
            for references in (
                [(60, DIGEST, False, None, False, None, None)],
                [(60, DIGEST, True, None, False, None, None)],
                [reference, (61, DIGEST, True, FILED, False, None, None)],
            ):
                metadata.values_list.return_value = references
                with self.assertRaisesRegex(InvalidDocumentError, "identity review"):
                    scraper.Command.restore_archive_original([original], PDF)
            storage.save.assert_not_called()
            metadata.values_list.return_value = [reference]
            self.assertEqual(scraper.Command.restore_archive_original([original], PDF), original)
            storage.save.assert_called_once()


class QualifiedArchiveFileTest(TestCase):
    def allocate(self, url, *, reserved=False, present=False, body=PDF,
                 content=PDF, max_bytes=scraper.QUALIFIED_ARCHIVE_PDF_MAX_BYTES,
                 extension=".pdf"):
        storage = Mock(
            exists=Mock(return_value=present),
            save=Mock(side_effect=lambda path, *args, **kwargs: path),
            open=Mock(side_effect=lambda *_: BytesIO(body)),
        )
        field = Mock(storage=storage, max_length=100)
        field.generate_filename.side_effect = lambda _, name: f"{extension[1:]}/2026/12/04/{name}"
        opinion = SimpleNamespace(download_url=url, sha1=sha1(content).hexdigest(), local_path=SimpleNamespace(field=field))
        query = Mock(exists=Mock(return_value=reserved))
        with (
            patch.object(scraper, "Opinion", objects=Mock(filter=Mock(return_value=query))),
            patch.object(scraper, "default_storage", storage),
        ):
            scraper.save_qualified_archive_file(
                opinion, ContentFile(content), max_bytes=max_bytes, extension=extension,
            )
        return opinion.local_path, storage

    def test_distinct_publisher_originals_get_distinct_native_paths(self):
        first, storage = self.allocate(URL)
        second, _ = self.allocate(NEXT)
        self.assertNotEqual(first, second)
        self.assertTrue(first.startswith("pdf/2026/12/04/archive-"))
        self.assertEqual(storage.save.call_args.args[0], first)

    def test_missing_but_referenced_path_cannot_be_reused(self):
        with self.assertRaisesRegex(InvalidDocumentError, "native reference"):
            self.allocate(URL, reserved=True)

    def test_verified_text_uses_its_own_namespace_and_checksum(self):
        first = b"Supreme Court of Georgia - original text"
        second = b"Supreme Court of Georgia - another source edition"
        first_path, storage = self.allocate(
            URL, body=first, content=first, extension=".txt",
        )
        second_path, _ = self.allocate(
            URL, body=second, content=second, extension=".txt",
        )
        self.assertRegex(first_path, r"^txt/2026/12/04/archive-[a-f0-9]{40}\.txt$")
        self.assertNotEqual(first_path, second_path)
        storage.save.assert_called_once()
        with self.assertRaisesRegex(InvalidDocumentError, "native reference"):
            self.allocate(URL, reserved=True, body=first, content=first, extension=".txt")

    def test_revised_bytes_at_same_publisher_get_a_separate_path(self):
        first, _ = self.allocate(URL)
        revised = PDF + b"corrected publication"
        second, _ = self.allocate(URL, content=revised, body=revised)
        self.assertNotEqual(first, second)

    def test_archive_caller_can_preserve_a_larger_verified_pdf_limit(self):
        size = scraper.QUALIFIED_ARCHIVE_PDF_MAX_BYTES + 1
        large = PDF.ljust(size, b"x")
        with self.assertRaisesRegex(InvalidDocumentError, "archive size bound"):
            self.allocate(URL, content=large, body=large)
        path, storage = self.allocate(URL, content=large, body=large, max_bytes=size)
        storage.save.assert_called_once()
        self.assertEqual(storage.save.call_args.args[0], path)

    def test_interrupted_write_is_reused_only_when_the_exact_bytes_match(self):
        _, storage = self.allocate(URL, present=True)
        storage.save.assert_not_called()
        with self.assertRaisesRegex(InvalidDocumentError, "bytes do not match"):
            self.allocate(URL, present=True, body=b"the wrong original")
