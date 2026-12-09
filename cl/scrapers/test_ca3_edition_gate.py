from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from django.test import SimpleTestCase
from juriscraper.lib.exceptions import InvalidDocumentError

from cl.scrapers.management.commands import cl_scrape_opinions as scraper


class ThirdCircuitEditionGateTests(SimpleTestCase):
    url = "https://www2.ca3.uscourts.gov/opinarch/261486np.pdf"
    data = b"%PDF-1.7 verified court original"
    filed = date(2026, 11, 20)

    async def check_original(self, module):
        site = SimpleNamespace(court_id=module, checkpoint_published_originals=False)
        court = SimpleNamespace(pk="ca3")
        item = {"download_urls": self.url, "case_dates": self.filed, "content": self.data}
        await scraper.Command().get_opinions_content(
            item, site, court, self.duplicates, None
        )

    async def test_changed_current_original_stops_before_duplicate_check(self):
        self.duplicates = Mock()
        module = "juriscraper.opinions.united_states.federal_appellate.ca3_u"
        with patch.object(scraper.Opinion.objects, "filter") as matching:
            matching.return_value.exclude.return_value.aexists = AsyncMock(return_value=True)
            with self.assertRaisesRegex(InvalidDocumentError, "current opinion URL"):
                await self.check_original(module)
            matching.assert_called_once_with(
                download_url=self.url,
                cluster__docket__court_id="ca3",
                main_version__isnull=True,
            )
            matching.return_value.exclude.assert_called_once_with(sha1=scraper.sha1(self.data))
        self.duplicates.press_on.assert_not_called()

    async def test_unconflicted_original_reaches_native_duplicate_check(self):
        self.duplicates = Mock()
        module = "juriscraper.opinions.united_states.federal_appellate.ca3_p"
        with patch.object(scraper.Opinion.objects, "filter") as matching:
            matching.return_value.exclude.return_value.aexists = AsyncMock(return_value=False)
            await self.check_original(module)
        self.duplicates.press_on.assert_called_once()

    async def test_other_source_keeps_its_existing_duplicate_path(self):
        self.duplicates = Mock()
        module = "juriscraper.opinions.united_states.federal_appellate.ca2_u"
        with patch.object(scraper.Opinion.objects, "filter") as matching:
            await self.check_original(module)
        matching.assert_not_called()
        self.duplicates.press_on.assert_called_once()
