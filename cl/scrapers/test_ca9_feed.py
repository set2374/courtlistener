from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from django.test import SimpleTestCase
from juriscraper.lib.exceptions import InvalidDocumentError

from cl.scrapers.management.commands import cl_scrape_opinions as scraper

FILED = date(2026, 12, 3)
ORIGINAL = (
    "https://cdn.ca9.uscourts.gov/datastore/opinions/2026/12/03/25-1111.pdf"
)
COMPANION = ORIGINAL.replace("25-1111", "25-2222")
PUBLISHED = scraper.CA9_DECISION_URL.fullmatch(ORIGINAL)
ITEM = {
    "download_urls": ORIGINAL,
    "docket_numbers": "25-1111",
    "case_dates": FILED,
    "precedential_statuses": "Published",
}
PDF_TEXT = """                     FOR PUBLICATION
            UNITED STATES COURT OF APPEALS
                  FOR THE NINTH CIRCUIT

PARTY V. PARTY,              Nos. 25-1111 & 25-2222
                         D.C. No. 22-7777

                 Filed December 3, 2026
Before: Three Circuit Judges.

                        COUNSEL
A lawyer appeared in the appeals.

                        OPINION
The judgment is affirmed. Compare No. 25-3333.
"""


class NinthCircuitFeedTests(SimpleTestCase):
    def test_reads_companions_from_cover_only(self):
        self.assertEqual(
            scraper.ca9_companion_urls(PDF_TEXT, PUBLISHED, FILED),
            {ORIGINAL, COMPANION},
        )

    def test_accepts_panel_at_start_of_next_page(self):
        text = PDF_TEXT.replace("\nBefore:", "\n\fBefore:")
        self.assertEqual(
            scraper.ca9_companion_urls(text, PUBLISHED, FILED),
            {ORIGINAL, COMPANION},
        )

    def test_rejects_panel_outside_the_caption_page_window(self):
        text = PDF_TEXT.replace("\nBefore:", "\n" + "\f" * 4 + "Before:")
        with self.assertRaisesRegex(InvalidDocumentError, "cover panel line"):
            scraper.ca9_companion_urls(text, PUBLISHED, FILED)

    def test_suffixed_order_does_not_infer_an_unsuffixed_companion(self):
        suffixed = ORIGINAL.replace(".pdf", "_02_Order.pdf")
        published = scraper.CA9_DECISION_URL.fullmatch(suffixed)
        self.assertEqual(
            scraper.ca9_companion_urls(PDF_TEXT, published, FILED), {suffixed}
        )

    def test_checks_date_publication_and_court(self):
        for invalid in (
            PDF_TEXT.replace("December 3", "December 4"),
            PDF_TEXT.replace("FOR PUBLICATION", "NOT FOR PUBLICATION"),
            PDF_TEXT.replace("NINTH CIRCUIT", "TENTH CIRCUIT"),
            PDF_TEXT.replace("25-1111", "25-5555"),
        ):
            with self.subTest(invalid=invalid), self.assertRaises(
                InvalidDocumentError
            ):
                scraper.ca9_companion_urls(invalid, PUBLISHED, FILED)

    def test_metadata_only_changes_preserve_full_decision(self):
        changed_appearance = PDF_TEXT.replace("A lawyer", "Another lawyer")
        self.assertEqual(
            scraper.ca9_decision_text(PDF_TEXT),
            scraper.ca9_decision_text(changed_appearance),
        )
        self.assertNotEqual(
            scraper.ca9_decision_text(PDF_TEXT),
            scraper.ca9_decision_text(PDF_TEXT.replace("affirmed", "reversed")),
        )

    async def test_native_digest_is_reused_without_extracting(self):
        with (
            patch.object(scraper.Opinion.objects, "filter") as query,
            patch.object(scraper, "microservice", new_callable=AsyncMock) as extract,
        ):
            query.return_value.aexists = AsyncMock(return_value=True)
            self.assertFalse(await scraper.ca9_covered_by_companion(ITEM, b"", "hash"))
            extract.assert_not_awaited()

    async def test_conserves_verified_alias_without_suppressing_a_new_decision(self):
        changed_appearance = PDF_TEXT.replace("A lawyer", "Another lawyer")
        already_represented = (COMPANION, "25-2222", changed_appearance, False, None, False, None)
        conflicting = (COMPANION, "25-2222", PDF_TEXT.replace("affirmed", "reversed"), False, None, False, None)
        hidden = (COMPANION, "25-2222", PDF_TEXT, True, None, False, None)

        async def persisted(rows):
            for row in rows:
                yield row

        async def reconcile(rows):
            with (
                patch.object(scraper.Opinion.objects, "filter") as query,
                patch.object(scraper, "microservice", new_callable=AsyncMock) as extract,
            ):
                query.side_effect = [
                    SimpleNamespace(aexists=AsyncMock(return_value=False)),
                    SimpleNamespace(values_list=lambda *fields: persisted(rows)),
                ]
                extract.return_value = Mock(json=Mock(return_value={"content": PDF_TEXT}))
                return await scraper.ca9_covered_by_companion(ITEM, b"%PDF-", "new-hash")

        self.assertTrue(await reconcile([already_represented]))
        self.assertFalse(await reconcile([]))
        for row in (conflicting, hidden):
            with self.assertRaises(InvalidDocumentError):
                await reconcile([row])

    async def test_known_duplicates_cannot_stop_the_bounded_feed(self):
        class Feed(list):
            court_id = "juriscraper.opinions.united_states.federal_appellate.ca9_u"
            url = "https://www.ca9.uscourts.gov/decisions/memoranda/index.xml"
            hash = "unchanged-feed"
            cookies = {}

        feed = Feed({"download_urls": f"row-{i}", "case_dates": FILED} for i in range(7))
        seen = []

        async def ingest(item, next_date, ocr, site, duplicates, court, **kwargs):
            from asgiref.sync import sync_to_async

            seen.append(item["download_urls"])
            await sync_to_async(duplicates.press_on)(
                scraper.Opinion, item["case_dates"], next_date, item["download_urls"]
            )

        def known_row(*args, **kwargs):
            return SimpleNamespace(exists=lambda: kwargs["sha1"] != "row-6")

        def unchanged(duplicates, url, digest):
            return not duplicates.full_crawl

        command = scraper.Command()
        with (
            patch.object(
                scraper.Court.objects, "aget", new_callable=AsyncMock,
                return_value=SimpleNamespace(pk="ca9"),
            ),
            patch.object(scraper.Opinion.objects, "filter", side_effect=known_row),
            patch.object(scraper.DupChecker, "abort_by_url_hash", new=unchanged),
            patch.object(scraper.DupChecker, "update_site_hash") as promote,
            patch.object(command, "ingest_a_case", new=ingest),
        ):
            await command.scrape_court(feed)
        self.assertEqual(seen, [item["download_urls"] for item in feed])
        promote.assert_not_called()

    async def test_verified_edition_requires_both_exact_matches(self):
        complete = b"%PDF-edition"
        witness = "The court's exact stored text."
        receipt = {
            "publisher_sha256": scraper.sha256(complete),
            "witness_id": 314,
            "witness_sha1": "1" * 40,
            "witness_text_sha256": scraper.sha256(witness),
            "comparison_sha256": "2" * 64,
        }
        with (
            patch.object(scraper, "ca9_edition_receipts", return_value={ORIGINAL: receipt}),
            patch.object(scraper.Opinion.objects, "filter") as query,
        ):
            retrieved = query.return_value.values_list.return_value
            retrieved.afirst = AsyncMock(return_value=witness)
            self.assertFalse(
                await scraper.ca9_matches_edition_receipt(
                    ITEM, b"%PDF-later-changed-edition", {ORIGINAL, COMPANION}
                )
            )
            query.assert_not_called()
            self.assertTrue(
                await scraper.ca9_matches_edition_receipt(
                    ITEM, complete, {ORIGINAL, COMPANION}
                )
            )
            self.assertEqual(query.call_args.kwargs["pk"], 314)
            self.assertEqual(query.call_args.kwargs["download_url__in"], {ORIGINAL, COMPANION})
            self.assertEqual(query.call_args.kwargs["cluster__date_filed"], FILED)
            self.assertFalse(query.call_args.kwargs["cluster__blocked"])
            self.assertFalse(query.call_args.kwargs["cluster__docket__blocked"])
            self.assertTrue(query.call_args.kwargs["main_version__isnull"])
            retrieved.afirst.return_value = "Changed witness text."
            self.assertFalse(
                await scraper.ca9_matches_edition_receipt(ITEM, complete, {ORIGINAL})
            )
            retrieved.afirst.return_value = None
            self.assertFalse(
                await scraper.ca9_matches_edition_receipt(ITEM, complete, {ORIGINAL})
            )

    def test_edition_receipt_format_rejects_untrusted_or_malformed_files(self):
        from io import StringIO
        from types import SimpleNamespace

        valid = SimpleNamespace(st_mode=0o100444, st_uid=0, st_size=30)
        body = '{"schema_version":1,"editions":{}}'
        class Source(StringIO):
            def fileno(self):
                return 50

        for text, metadata, expected in (
            (body, valid, {}),
            (body, SimpleNamespace(st_mode=0o100664, st_uid=0, st_size=30), None),
            (body, SimpleNamespace(st_mode=0o100444, st_uid=1000, st_size=30), None),
            ("{}", valid, None),
            ('{"schema_version":1,"editions":{"https://example.com":{}}}', valid, None),
        ):
            scraper.ca9_edition_receipts.cache_clear()
            self.addCleanup(scraper.ca9_edition_receipts.cache_clear)
            with (
                patch.dict(scraper.os.environ, {"LITIGUS_NATIVE_CA9_EDITION_RECEIPTS": "/verified.json"}),
                patch("builtins.open", return_value=Source(text)),
                patch.object(scraper.os, "fstat", return_value=metadata),
            ):
                if expected is None:
                    with self.assertRaises(InvalidDocumentError):
                        scraper.ca9_edition_receipts()
                else:
                    self.assertEqual(scraper.ca9_edition_receipts(), expected)
