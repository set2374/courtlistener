from datetime import date
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, Mock, patch

from juriscraper.lib.exceptions import InvalidDocumentError

from cl.scrapers import ca5_editions as editions

FILED = date(2026, 2, 3)
DOCKET = "26-12345"
STAMP = "Case: 26-12345    Document: 52-1   Page: 1   Date Filed: 02/03/2026\n"
CAPTION = (
    "United States Court of Appeals\n   for the Fifth Circuit\n"
    "No. 26-12345\nSummary Calendar\nA v. B\nBefore Judges A, B and C.\n"
)


class FifthCircuitCoverTests(IsolatedAsyncioTestCase):
    def test_stamp_without_repeated_clerk_date(self):
        for prefix in (STAMP, "  " + STAMP.replace("52-1", "102").replace("\n", "\r\n")):
            with self.subTest(prefix=prefix):
                self.assertTrue(editions.matches_case_cover(prefix + CAPTION, DOCKET, FILED))

    def test_insufficient_or_conflicting_stamp_evidence(self):
        for text in (
            CAPTION,
            "02/03/2026\n" + CAPTION,
            STAMP.replace(DOCKET, "26-54321") + CAPTION,
            STAMP.replace("02/03", "03/02") + CAPTION,
            STAMP.replace("Page: 1", "Page: 11") + CAPTION,
            STAMP.replace("52-1", "") + CAPTION,
            STAMP.replace("2026", "20260") + CAPTION,
            STAMP + CAPTION.replace("Fifth", "Sixth"),
            STAMP + CAPTION.replace(DOCKET, "26-54321"),
            STAMP + CAPTION.replace("No.", "\fNo."),
            STAMP + "REVISED 02/03/2026\n" + CAPTION,
            STAMP + "FILED\nJanuary 20, 2026\n" + CAPTION,
            STAMP + STAMP.replace("02/03", "03/02") + CAPTION,
            "Earlier document\f" + STAMP + CAPTION,
            STAMP + "January\n20, 2026\n" + CAPTION,
            STAMP.replace("02/03", "01/02") + "February 3, 2026\n" + CAPTION,
            CAPTION + STAMP,
        ):
            with self.subTest(text=text):
                self.assertFalse(editions.matches_case_cover(text, DOCKET, FILED))

    def test_written_date_and_consolidated_caption(self):
        cover = "February 3, 2026\n" + CAPTION.replace("No. 26-12345", "Nos. 26-12345, 26-12346")
        self.assertTrue(editions.matches_case_cover(cover, DOCKET, FILED))
        self.assertTrue(editions.matches_case_cover(STAMP + cover, "26-12346", FILED))
        self.assertFalse(editions.matches_case_cover(cover, "26-12347", FILED))

    async def test_stored_and_extracted_stamps_keep_edition_guards(self):
        item = {
            "download_urls": "https://www.ca5.uscourts.gov/opinions/unpub/26/26-12345.0.pdf",
            "docket_numbers": DOCKET,
            "case_dates": FILED,
            "precedential_statuses": "Unpublished",
        }
        original = b"%PDF-test"
        cover = STAMP + CAPTION
        with (
            patch.object(editions, "Opinion") as opinion,
            patch.object(editions, "microservice", new_callable=AsyncMock) as extract,
        ):
            extract.return_value = Mock()
            extract.return_value.json.return_value = {"content": cover}
            current = opinion.objects.filter.return_value
            lookup = current.filter.return_value.order_by.return_value.values_list.return_value
            lookup.afirst = AsyncMock(return_value=(cover,))
            await editions.verify_original(item, original, "a" * 40)
            extract.assert_not_awaited()
            lookup.afirst.return_value = None
            current.aexists = AsyncMock(return_value=True)
            with self.assertRaises(InvalidDocumentError):
                await editions.verify_original(item, original, "b" * 40)
            extract.assert_not_awaited()
            current.aexists.return_value = False
            await editions.verify_original(item, original, "a" * 40)
            extract.assert_awaited_once()
            with self.assertRaises(InvalidDocumentError):
                await editions.verify_original(
                    dict(item, download_urls="https://example.org/a.pdf"),
                    original,
                    "a" * 40,
                )
