"""Publisher originals whose docket and decision date are in the document."""
from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from django.test import SimpleTestCase
from juriscraper.lib.exceptions import InvalidDocumentError

from cl.scrapers.management.commands import cl_scrape_opinions as scraper
from cl.search.cluster_sources import ClusterSources

COURT = SimpleNamespace(pk="pactcomplcarbon")
ORIGINAL = b"%PDF-1.7\noriginal witness"
DIGEST = scraper.sha1(ORIGINAL)
LISTED = date(2026, 12, 4)
DOCKET = "25-CV-0102"
URL = "https://www.carboncourts.com/Opinions/jnanovic/example.pdf"


def listed(url=URL, when=LISTED):
    return {"download_urls": url, "docket_numbers": "", "case_dates": when,
            "judges": "Roger N. Nanovic"}


def stored(*, url=URL, filed=LISTED, blocked=True, blocked_day=LISTED, status="Unpublished"):
    return (url, COURT.pk, DOCKET, filed, 1, DIGEST, "original.pdf", 100,
            blocked, blocked_day, False, None, None, status, ClusterSources.COURT_WEBSITE)


class ReviewedRegister(list):
    def publisher_checkpoint_sha256(self, url):
        return scraper.sha256(ORIGINAL) if url == URL else None


class CommissionRegister(ReviewedRegister):
    def publisher_checkpoint_matches(self, url, docket, filed):
        return (url, docket, filed) == (URL, DOCKET, LISTED)


class LinkedPublisherOriginalsTests(SimpleTestCase):
    def test_reviewed_checkpoint_uses_the_reviewed_sha256(self):
        query = Mock()
        query.annotate.return_value = query
        query.values_list.return_value = query
        for digest_matches in (True, False):
            with self.subTest(digest_matches=digest_matches):
                query.iterator.return_value = iter([stored()])
                holds = set()
                with (
                    patch.object(scraper, "Opinion", objects=Mock(filter=Mock(return_value=query))),
                    patch.object(
                        scraper.Command, "stored_archive_digest_matches", return_value=digest_matches,
                    ) as digest_check,
                ):
                    result = scraper.Command.published_original_checkpoint(
                        ReviewedRegister([listed()]), COURT, linked_archive=True, held_urls=holds,
                    )
                digest_check.assert_called_once_with(
                    "original.pdf", DIGEST, limit=25_000_000, sha256_digest=scraper.sha256(ORIGINAL),
                )
                self.assertEqual(set(result), {URL} if digest_matches else set())
                self.assertEqual(holds, set() if digest_matches else {URL})

    def test_commission_checkpoint_requires_official_status_and_manual_digest(self):
        for court_id, status, source, witness, matching_bytes, accepted in (
            ("arkworkcompcom", "Unknown", ClusterSources.COURT_WEBSITE, None, True, True),
            ("arkworkcompcom", "Unpublished", ClusterSources.COURT_WEBSITE, None, True, True),
            ("arkworkcompcom", "Unknown", ClusterSources.MANUAL_INPUT, scraper.sha256(ORIGINAL), True, True),
            ("arkworkcompcom", "Unknown", ClusterSources.MANUAL_INPUT, None, True, False),
            ("arkworkcompcom", "Unpublished", ClusterSources.MANUAL_INPUT, "invalid", True, False),
            ("arkworkcompcom", "Unpublished", ClusterSources.MANUAL_INPUT, scraper.sha256(ORIGINAL), False, False),
            ("arkworkcompcom", "Published", ClusterSources.COURT_WEBSITE, None, True, False),
            (COURT.pk, "Unknown", ClusterSources.COURT_WEBSITE, None, True, False),
            (COURT.pk, "Unpublished", ClusterSources.MANUAL_INPUT, scraper.sha256(ORIGINAL), True, False),
        ):
            with self.subTest(court_id=court_id, status=status, source=source, witness=witness, matching_bytes=matching_bytes):
                query = Mock()
                query.annotate.return_value = query
                query.values_list.return_value = query
                url, _, *payload, _, _ = stored()
                query.iterator.return_value = iter([(url, court_id, *payload, status, source)])
                site = CommissionRegister([listed()])
                holds = set()
                with (
                    patch.object(site, "publisher_checkpoint_sha256", return_value=witness),
                    patch.object(scraper, "Opinion", objects=Mock(filter=Mock(return_value=query))),
                    patch.object(scraper.Command, "stored_archive_digest_matches", return_value=matching_bytes) as digest_check,
                ):
                    result = scraper.Command.published_original_checkpoint(
                        site, SimpleNamespace(pk=court_id), linked_archive=True, held_urls=holds,
                    )
                if accepted:
                    self.assertEqual(result, {URL: (1, DIGEST, 100)})
                    digest_check.assert_called_once_with("original.pdf", DIGEST, limit=25_000_000, sha256_digest=witness)
                else:
                    self.assertFalse(result)
                self.assertEqual(holds, set() if accepted else {URL})

    def checkpoint(self, rows):
        query = Mock()
        query.annotate.return_value = query
        query.values_list.return_value = query
        query.iterator.return_value = iter(rows)
        holds = set()
        with (
            patch.object(scraper, "Opinion", objects=Mock(filter=Mock(return_value=query))),
            patch.object(scraper.Command, "stored_archive_digest_matches", return_value=True) as digest_check,
        ):
            results = scraper.Command.published_original_checkpoint(
                [listed()], COURT, linked_archive=True, held_urls=holds,
            )
        return results, holds, digest_check.call_count

    def test_reuses_signed_date_and_preserves_index_privacy(self):
        results, holds, digest_calls = self.checkpoint([stored(filed=LISTED - timedelta(days=2))])
        self.assertEqual(results, {URL: (1, DIGEST, 100)})
        self.assertFalse(holds)
        self.assertEqual(digest_calls, 1)

    def test_stale_dates_duplicate_bindings_and_wrong_privacy_are_held(self):
        for rows in ([stored(), stored()], [stored(filed=LISTED+timedelta(days=1))],
                     [stored(blocked_day=None)], [stored(status="Published")]):
            with self.subTest(rows=rows):
                results, holds, _ = self.checkpoint(rows)
                self.assertEqual(results, {})
                self.assertEqual(holds, {URL})

    def test_historical_backlog_retains_a_rotating_share(self):
        today = date.today()
        recent = [listed(f"r{i}", today) for i in range(2)]
        old = [listed(f"h{i}", today - timedelta(days=90)) for i in range(35)]
        work = scraper.Command.linked_archive_work(recent + old, {"r0": ()}, set())
        self.assertIn("r1", work)
        self.assertNotIn("r0", work)
        self.assertEqual(len(work), 16)

    def test_current_releases_take_priority_over_recent_backlog(self):
        today = date(2026, 12, 10)
        arrivals = [
            listed("current", today - timedelta(days=6)),
            listed("current-boundary", today - timedelta(days=14)),
            listed("checkpoint", today),
            listed("held", today),
        ]
        recent = [listed(f"r{i}", today - timedelta(days=30)) for i in range(40)]
        old = [listed(f"h{i}", today - timedelta(days=90)) for i in range(20)]
        with patch.object(scraper, "date", Mock(today=Mock(return_value=today))):
            work = scraper.Command.linked_archive_work(
                arrivals + recent + old, {"checkpoint": ()}, {"held"},
            )
        self.assertTrue({"current", "current-boundary"} <= work)
        self.assertFalse({"checkpoint", "held"} & work)
        self.assertEqual(len(work & {f"r{i}" for i in range(40)}), 10)
        self.assertEqual(len(work & {f"h{i}" for i in range(20)}), 4)

    def test_oversubscribed_current_window_rotates_and_retains_historical_share(self):
        today = date(2026, 12, 10)
        current = [listed(f"current{i}", today) for i in range(20)]
        old = [listed(f"history{i}", today - timedelta(days=90)) for i in range(20)]
        with patch.object(scraper, "date", Mock(today=Mock(return_value=today))):
            first = scraper.Command.linked_archive_work(current + old, {}, set())
        with patch.object(
            scraper, "date", Mock(today=Mock(return_value=today + timedelta(days=1))),
        ):
            second = scraper.Command.linked_archive_work(current + old, {}, set())
        current_urls = {item["download_urls"] for item in current}
        self.assertEqual(len(first & current_urls), 12)
        self.assertEqual(len(second & current_urls), 12)
        self.assertEqual((first | second) & current_urls, current_urls)
        self.assertEqual(len(first - current_urls), 4)
        self.assertEqual(len(second - current_urls), 4)

    async def test_new_link_enters_existing_checkpoints_after_native_ocr(self):
        site = SimpleNamespace(
            download_content=AsyncMock(return_value=ORIGINAL),
            identify_publisher_document=Mock(return_value=(DOCKET, LISTED)),
        )
        empty = Mock()
        empty.json.return_value = {"content": "\f"}
        scan = Mock()
        scan.json.return_value = {"content": "signed docket", "extracted_by_ocr": True}
        command = scraper.Command()
        docket = SimpleNamespace(pk=30)
        with (
            patch.object(scraper, "microservice", AsyncMock(side_effect=[empty, scan])) as doctor,
            patch.object(scraper, "Opinion", objects=Mock(filter=Mock(return_value=SimpleNamespace(aexists=AsyncMock(return_value=False))))),
            patch.object(command, "check_archive_docket_edition", return_value=docket) as resolve,
        ):
            result, resolved = await command.link_publisher_document(site, listed(), COURT, True)
        self.assertEqual(result["docket_numbers"], DOCKET)
        self.assertEqual(result["content"], ORIGINAL)
        self.assertIs(resolved, docket)
        self.assertEqual(doctor.await_args.args[0], "document-extract-ocr")
        self.assertEqual(resolve.call_args.kwargs, {"linked_archive": True})

    async def test_no_content_after_native_ocr_is_not_ingested(self):
        site = SimpleNamespace(
            download_content=AsyncMock(return_value=ORIGINAL),
            identify_publisher_document=Mock(),
        )
        response = Mock()
        response.json.return_value = {"content": "", "extracted_by_ocr": False}
        with patch.object(scraper, "microservice", AsyncMock(return_value=response)):
            with self.assertRaises(InvalidDocumentError):
                await scraper.Command().link_publisher_document(site, listed(), COURT, True)
        site.identify_publisher_document.assert_not_called()

    async def test_connecticut_publisher_text_keeps_verified_bytes_without_pdf_extraction(self):
        text = "Connecticut opinion text.\n" * 50
        site = SimpleNamespace(
            court_id=scraper.CONNECTICUT_BOARD_SOURCE,
            publisher_original_is_text=True,
            download_content=AsyncMock(return_value=text.encode()),
            identify_publisher_document=Mock(return_value=(DOCKET, LISTED)),
        )
        court = SimpleNamespace(pk="connworkcompcom")
        query = Mock(return_value=SimpleNamespace(aexists=AsyncMock(return_value=False)))
        docket = SimpleNamespace(pk=30)
        with (
            patch.object(scraper, "microservice", AsyncMock()) as doctor,
            patch.object(scraper, "Opinion", objects=Mock(filter=query)),
            patch.object(scraper.Command, "check_archive_docket_edition", return_value=docket),
        ):
            command = scraper.Command()
            result, resolved = await command.link_publisher_document(site, listed(), court, True)
            with self.assertRaises(InvalidDocumentError):
                await command.link_publisher_document(site, listed(), COURT, True)
            site.download_content.return_value = (text + "Private identifier 123-45-6789").encode()
            with self.assertRaises(InvalidDocumentError):
                await command.link_publisher_document(site, listed(), court, True)
        self.assertEqual(result["verified_publisher_text"], text)
        self.assertEqual(result["content"], text.encode())
        self.assertIs(resolved, docket)
        site.identify_publisher_document.assert_called_once()
        doctor.assert_not_awaited()

    async def test_connecticut_publisher_text_is_stored_and_privacy_checked_before_save(self):
        court = SimpleNamespace(pk="connworkcompcom", id="connworkcompcom")
        site = SimpleNamespace(court_id=scraper.CONNECTICUT_BOARD_SOURCE)
        opinion = SimpleNamespace(pk=500)
        docket, cluster = SimpleNamespace(), SimpleNamespace()
        item = dict(listed(), case_names="Alpha v. Example Company",
                    verified_publisher_text="Verified official text")
        with (
            patch.object(scraper.Command, "get_opinions_content", AsyncMock(return_value=[])),
            patch.object(scraper.Command, "queue_opinion_extraction", AsyncMock()) as extract,
            patch.object(scraper, "get_child_court", return_value=None),
            patch.object(scraper, "make_objects", return_value=(docket, [opinion], cluster, [], None)) as make,
            patch.object(scraper, "set_blocked_status") as privacy,
            patch.object(scraper, "save_everything") as save,
            patch.object(scraper.find_citations_and_parentheticals_for_opinion_by_pks, "apply_async") as cite,
        ):
            save.side_effect = lambda **kwargs: privacy.assert_called_once()
            await scraper.Command().ingest_a_case(item, None, True, site, Mock(), court)
        self.assertTrue(make.call_args.kwargs["qualified_archive_storage"])
        self.assertEqual(make.call_args.kwargs["qualified_archive_extension"], ".txt")
        self.assertIs(opinion.cluster, cluster)
        self.assertIs(cluster.docket, docket)
        privacy.assert_called_once_with(opinion, "Verified official text", "txt")
        save.assert_called_once()
        cite.assert_called_once_with(([opinion.pk], False, False, True))
        extract.assert_not_awaited()
