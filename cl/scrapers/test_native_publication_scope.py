from types import SimpleNamespace
from unittest.mock import patch

from django.test import SimpleTestCase

from cl.scrapers.management.commands import cl_scrape_opinions as scraper


class NativePublicationScopeTests(SimpleTestCase):
    def test_inventory_reports_an_explicit_scope_without_changing_legacy_sources(self):
        court = SimpleNamespace(
            id="pactcompllehigh", has_opinion_scraper=True, in_use=True,
            jurisdiction="ST", short_name="Lehigh", full_name="Lehigh County Court",
            url=None, start_date=None, end_date=None,
        )
        discovered = [
            ("lehigh-postings", court, True, SimpleNamespace(publication_scope="keyword_filtered")),
            ("legacy-source", court, True, SimpleNamespace()),
        ]
        with (
            patch.object(scraper.Command, "inventory_sources", return_value=iter(discovered)),
            patch.object(scraper, "find_court_by_id", return_value=[{"id": court.id}]),
        ):
            inventory = scraper.Command.build_source_inventory([])
        sources = {entry["source_id"]: entry for entry in inventory["sources"]}
        limited = sources["lehigh-postings"]
        legacy = sources["legacy-source"]
        self.assertTrue(limited["enabled"])
        self.assertEqual(limited["scraper"]["publication_scope"], "keyword_filtered")
        self.assertNotIn("publication_scope", legacy["scraper"])
