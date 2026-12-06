"""Publisher originals whose docket and decision date are in the document."""
from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import httpx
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


class LinkedPublisherOriginalsTests(SimpleTestCase):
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

    async def test_stamp_retry_rasterizes_only_page_one_and_keeps_original_bytes(self):
        hold = InvalidDocumentError("date hold")
        site = SimpleNamespace(
            download_content=AsyncMock(return_value=ORIGINAL),
            identify_publisher_document=Mock(side_effect=[hold, (DOCKET, LISTED)]),
            needs_publisher_clerk_stamp_ocr=Mock(return_value=True),
        )
        raster = b"%PDF-1.7\nimage-only page"
        responses = {
            "document-extract": Mock(json=Mock(return_value={"content": "original text"})),
            "document-bitonal-first-page": Mock(content=raster),
            "document-extract-ocr": Mock(json=Mock(return_value={
                "content": "first page stamp", "page_count": 1, "extracted_by_ocr": True,
            })),
        }
        uploads = []

        async def doctor(service, **kwargs):
            uploads.append((service, kwargs.pop("file").read(), kwargs))
            return responses[service]

        command = scraper.Command()
        submitted = listed()
        docket = SimpleNamespace(pk=30)
        with (
            patch.object(scraper, "microservice", doctor),
            patch.object(scraper, "Opinion", objects=Mock(filter=Mock(return_value=SimpleNamespace(aexists=AsyncMock(return_value=False))))),
            patch.object(command, "check_archive_docket_edition", return_value=docket),
        ):
            result, resolved = await command.link_publisher_document(site, submitted, COURT, True)
        self.assertEqual(result["content"], ORIGINAL)
        self.assertIs(resolved, docket)
        site.needs_publisher_clerk_stamp_ocr.assert_called_once_with(hold)
        site.identify_publisher_document.assert_called_with(submitted, "original text", first_page_ocr="first page stamp")
        self.assertEqual(uploads, [
            ("document-extract", ORIGINAL, {"file_type": "pdf"}),
            ("document-bitonal-first-page", ORIGINAL, {
                "file_type": "pdf",
                "data": {"first_page": 1, "last_page": 1, "dpi": 300, "total_timeout": 12},
            }),
            ("document-extract-ocr", raster, {"file_type": "pdf", "params": {"ocr_available": True}}),
        ])

    async def test_clerk_stamp_retry_requires_source_opt_in_and_verified_ocr(self):
        response = Mock(json=Mock(return_value={"content": "original text"}))
        site = SimpleNamespace(
            download_content=AsyncMock(return_value=ORIGINAL),
            identify_publisher_document=Mock(side_effect=InvalidDocumentError("wrong docket")),
            needs_publisher_clerk_stamp_ocr=Mock(return_value=False),
        )
        with patch.object(scraper, "microservice", AsyncMock(return_value=response)) as doctor:
            with self.assertRaisesRegex(InvalidDocumentError, "wrong docket"):
                await scraper.Command().link_publisher_document(site, listed(), COURT, True)
        self.assertEqual(doctor.await_count, 1)
        page = Mock(content=ORIGINAL)
        for result in (
            {"content": "not native OCR", "page_count": 1, "extracted_by_ocr": False},
            {"content": "multiple pages", "page_count": 2, "extracted_by_ocr": True},
        ):
            ocr = Mock(json=Mock(return_value=result))
            with self.subTest(result=result), patch.object(scraper, "microservice", AsyncMock(side_effect=[page, ocr])):
                with self.assertRaisesRegex(InvalidDocumentError, "verified OCR"):
                    await scraper.Command.publisher_first_page_ocr(ORIGINAL)

    async def test_document_render_failure_holds_one_original_but_service_failure_surfaces(self):
        request = httpx.Request("POST", "http://doctor.invalid/convert/pdf/bitonal/")
        for status, code, expected in (
            (400, "INVALID_PDF", InvalidDocumentError),
            (500, "CONVERSION_TIMEOUT", InvalidDocumentError),
            (500, "INTERNAL_ERROR", httpx.HTTPStatusError),
        ):
            response = httpx.Response(status, json={"error_code": code}, request=request)
            with self.subTest(code=code), patch.object(scraper, "microservice", AsyncMock(return_value=response)) as doctor:
                with self.assertRaises(expected):
                    await scraper.Command.publisher_first_page_ocr(ORIGINAL)
            self.assertEqual(doctor.await_count, 1)
