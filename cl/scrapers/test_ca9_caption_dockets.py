"""Ninth Circuit appellate docket columns in native PDF text."""

from datetime import date
from unittest import TestCase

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
