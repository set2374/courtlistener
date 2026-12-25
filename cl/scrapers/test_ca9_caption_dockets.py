"""Ninth Circuit appellate docket columns in native PDF text."""

from datetime import date
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import patch

from juriscraper.lib.exceptions import InvalidDocumentError

from cl.scrapers.management.commands import cl_scrape_opinions as scraper


class AlignedCaptionDocketTest(TestCase):
    filed = date(2026, 12, 18)
    prefix = "https://cdn.ca9.uscourts.gov/datastore/memoranda/2026/12/18/"
    main = "NOT FOR PUBLICATION\nUNITED STATES COURT OF APPEALS\nFOR THE NINTH CIRCUIT\nFILED DEC 18 2026\n"
    title = "PETITIONER,                                     Nos. 20-73816"
    continuation = "COUNTERPART,                                         22-1613"

    def urls(self, *caption, docket="22-1613"):
        source = scraper.CA9_DECISION_URL.fullmatch(f"{self.prefix}{docket}.pdf")
        text = "\n".join((self.main, *caption, "Before: JUDGES", "No. 99-9999"))
        return scraper.ca9_companion_urls(text, source, self.filed)

    def test_aligned_plural_continuation_qualifies_both_dockets(self):
        self.assertEqual(self.title.index("20-73816"), self.continuation.index("22-1613"))
        self.assertEqual(
            self.urls(self.title, self.continuation, "    Agency No. A209-138-858"),
            {f"{self.prefix}20-73816.pdf", f"{self.prefix}22-1613.pdf"},
        )

    def test_same_line_plural_list_still_qualifies(self):
        self.assertEqual(
            self.urls(self.title + " and 22-1613"),
            {f"{self.prefix}20-73816.pdf", f"{self.prefix}22-1613.pdf"},
        )

    def test_nonappellate_or_unaligned_continuations_are_rejected(self):
        for lines in (
            (self.title, " " + self.continuation),
            (self.title, "", self.continuation),
            (self.title, self.continuation.replace("22-1613", "22-1613 Agency")),
            (self.title.replace("Nos.", "No. "), self.continuation),
            (self.title, "    Agency No. 22-1613"),
        ):
            with self.subTest(lines=lines), self.assertRaises(InvalidDocumentError):
                self.urls(*lines)

    def test_body_docket_is_not_a_companion(self):
        with self.assertRaises(InvalidDocumentError):
            self.urls(self.title, docket="99-9999")


class CatalogueWorkerDispatchTest(IsolatedAsyncioTestCase):
    async def test_catalogue_variants_use_the_inherited_worker_extractor(self):
        prefix = "juriscraper.opinions.united_states.federal_appellate."
        for listing, extraction in (
            ("ca9_catalogue_p", "ca9_p"),
            ("ca9_catalogue_u", "ca9_u"),
            ("ca9_p", "ca9_p"),
            ("ca10", "ca10"),
        ):
            with (
                self.subTest(listing=listing),
                patch.object(scraper.extract_opinion_content, "delay") as queued,
            ):
                site = SimpleNamespace(court_id=prefix + listing)
                await scraper.Command.queue_opinion_extraction(123, site, True)
                queued.assert_called_once_with(
                    123,
                    ocr_available=True,
                    juriscraper_module=prefix + extraction,
                    percolate_opinion=True,
                )


class DecisionTextComparisonTest(TestCase):
    # 24-1011 (filed Dec 18, 2026): the court re-posted the same decision; extraction split six words.
    stored = "MEMORANDUM The district court did not abuse its discretion. AFFIRMED."
    rerendered = "MEMORANDUM The dis trict court did not ab use its discre tion. AFFIRMED."

    def test_rerendered_word_splits_compare_equal(self):
        self.assertEqual(
            scraper.ca9_decision_text(self.stored),
            scraper.ca9_decision_text(self.rerendered),
        )

    def test_changed_words_still_require_edition_verification(self):
        # 26-8113 (Dec 2026): a corrected order adds a word; that is a different edition.
        self.assertNotEqual(
            scraper.ca9_decision_text("The motion granted."),
            scraper.ca9_decision_text("The motion is granted."),
        )
