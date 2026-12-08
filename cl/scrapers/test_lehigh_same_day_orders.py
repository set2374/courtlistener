from datetime import date
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.test import SimpleTestCase
from juriscraper.lib.exceptions import InvalidDocumentError
from juriscraper.opinions.united_states.state import pactcompllehigh

from cl.scrapers.management.commands import cl_scrape_opinions as scraper
from cl.search.cluster_sources import ClusterSources

DAY = date(2026, 9, 17)
DOCKET = "2024-C-1512"
COURT = SimpleNamespace(pk="pactcompllehigh")
PREFIX = "https://www.lccpa.org/opinions/PDFs/OPS11/LCCPA_OP_"
FIRST, SECOND = PREFIX + "123456.pdf", PREFIX + "123457.pdf"
FIRST_BODY = b"%PDF-1.7\nsynthetic amended verdict"
SECOND_BODY = b"%PDF-1.7\nsynthetic ruling denying post-trial motion"
ENV = {"LITIGUS_NATIVE_LEHIGH_EDITION_RECEIPTS": "/operator/lehigh-editions.json"}


def packet():
    originals = [
        dict(url=url, sha1=scraper.sha1(body), sha256=scraper.sha256(body), subject=subject)
        for url, body, subject in (
            (FIRST, FIRST_BODY, "Amended verdict"),
            (SECOND, SECOND_BODY, "Post-trial motion"),
        )
    ]
    return {"schema_version": 1, "groups": [{
        "court_id": COURT.pk, "docket": DOCKET, "date_filed": DAY.isoformat(), "originals": originals
    }]}


class LehighSameDayOrdersTests(SimpleTestCase):
    def setUp(self):
        super().setUp()
        scraper.lehigh_edition_receipts.cache_clear()
        self.addCleanup(scraper.lehigh_edition_receipts.cache_clear)

    async def test_admission_reuses_the_reviewed_sibling_and_rejects_changed_evidence(self):
        row = (100, True, DAY, ClusterSources.COURT_WEBSITE, "Unpublished",
               FIRST, scraper.sha1(FIRST_BODY), "pdf/first.pdf", None)
        siblings = Mock()
        siblings.order_by.return_value.values_list.return_value = [row]
        item = dict(download_urls=SECOND, content=SECOND_BODY, docket_numbers=DOCKET, case_dates=DAY)
        async with pactcompllehigh.Site() as site:
            site.listed = {url: {"docket": DOCKET, "date": DAY} for url in (FIRST, SECOND)}
            with (
                patch.dict("os.environ", ENV),
                patch.object(scraper, "read_edition_receipt", return_value=packet()),
                patch.object(scraper, "default_storage", open=Mock(return_value=BytesIO(FIRST_BODY))),
            ):
                self.assertTrue(scraper.Command.match_reviewed_same_day(site, item, COURT, siblings))
                for change in (dict(content=SECOND_BODY+b" changed"), dict(case_dates=date(2026,9,18)),
                               dict(docket_numbers="2024-C-1513")):
                    self.assertFalse(scraper.Command.match_reviewed_same_day(site, dict(item, **change), COURT, siblings))
                wrong_court = SimpleNamespace(pk="another_court")
                self.assertFalse(scraper.Command.match_reviewed_same_day(site, item, wrong_court, siblings))
                site.listed.pop(FIRST)
                self.assertFalse(scraper.Command.match_reviewed_same_day(site, item, COURT, siblings))

    def test_packet_rejects_duplicate_bytes_equivalent_subject_and_untrusted_links(self):
        for field in ("sha1", "sha256", "subject", "url"):
            bad = packet()
            first, second = bad["groups"][0]["originals"]
            second[field] = "https://example.org/original.pdf" if field == "url" else first[field]
            scraper.lehigh_edition_receipts.cache_clear()
            with self.subTest(field=field), patch.dict("os.environ", ENV), patch.object(
                scraper, "read_edition_receipt", return_value=bad
            ), self.assertRaisesRegex(InvalidDocumentError, "Could not verify Lehigh edition"):
                scraper.lehigh_edition_receipts()
