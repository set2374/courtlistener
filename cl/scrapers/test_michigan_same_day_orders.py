from datetime import date
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock, patch

from django.test import SimpleTestCase
from juriscraper.lib.exceptions import InvalidDocumentError
from juriscraper.opinions.united_states.state import michigan_business_catalogue as michigan

from cl.scrapers.management.commands import cl_scrape_opinions as scraper
from cl.search.cluster_sources import ClusterSources


DAY = date(2026, 11, 6)
DOCKET = "24-014379-CB"
COURT = SimpleNamespace(pk="micirct3")
PREFIX = "https://www.courts.michigan.gov/siteassets/business-court-opinions/"
FIRST = PREFIX + "c03-2024-014379-cb-order-a.pdf"
SECOND = PREFIX + "c03-2024-014379-cb-order-b.pdf"
FIRST_BYTES = b"%PDF-1.7\nfirst synthetic motion for conversion"
SECOND_BYTES = b"%PDF-1.7\nsecond synthetic motion for discovery"


def proof_item(url, body, subject):
    return {"url":url, "sha1":scraper.sha1(body), "sha256":scraper.sha256(body), "subject":subject}


def receipts():
    return {"schema_version": 1, "groups": [{
        "court_id": COURT.pk, "date_filed": DAY.isoformat(), "docket": DOCKET,
        "originals": [
            proof_item(FIRST, FIRST_BYTES, "Conversion"),
            proof_item(SECOND, SECOND_BYTES, "Discovery"),
        ],
    }]}


class MichiganSameDayOrdersTests(SimpleTestCase):
    def setUp(self):
        super().setUp()
        scraper.michigan_edition_receipts.cache_clear()
        self.addCleanup(scraper.michigan_edition_receipts.cache_clear)

    def test_packet_rejects_shared_digest_or_equivalent_description(self):
        for field in ("sha1", "sha256", "url", "subject"):
            with self.subTest(field=field):
                packet = receipts()
                first, second = packet["groups"][0]["originals"]
                second[field] = first[field]
                scraper.michigan_edition_receipts.cache_clear()
                with (
                    patch.dict("os.environ", {"LITIGUS_NATIVE_MICHIGAN_EDITION_RECEIPTS": "/operator/review.json"}),
                    patch.object(scraper, "read_edition_receipt", return_value=packet),
                    self.assertRaisesRegex(InvalidDocumentError, "Could not verify Michigan edition"),
                ):
                    scraper.michigan_edition_receipts()

    def witness(self, **changed):
        values = {
            "pk": 100, "blocked": True, "blocked_day": DAY,
            "source": ClusterSources.COURT_WEBSITE, "status": "Unpublished",
            "locator": FIRST, "digest": scraper.sha1(FIRST_BYTES),
            "path": "pdf/first.pdf", "main_version": None,
        }
        values.update(changed)
        return tuple(values.values())

    async def bind(self, site):
        rows = [{
            "url":url, "publisher_path":url, "circuit":3, "catalogue_date":DAY,
            "docket":DOCKET, "name":"Example v Sample",
        } for url in (FIRST, SECOND)]
        await site.bind_circuit(3, rows)
        return site

    def check(self, site, witness_rows, *, content=SECOND_BYTES, stored_bytes=FIRST_BYTES,
              with_receipt=True):
        docket = SimpleNamespace(docket_number=DOCKET, blocked=False, date_blocked=None)
        item = {"download_urls": SECOND, "content": content, "docket_numbers": DOCKET, "case_dates": DAY}
        families = Mock(only=Mock(return_value=[docket]))
        same_day = Mock(exists=Mock(return_value=True))
        same_day.order_by.return_value.values_list.return_value = witness_rows
        scraper.michigan_edition_receipts.cache_clear()
        env = {"LITIGUS_NATIVE_MICHIGAN_EDITION_RECEIPTS": "/operator/review.json"} if with_receipt else {}
        with (
            patch.dict("os.environ", env, clear=True),
            patch.object(scraper, "read_edition_receipt", return_value=receipts()),
            patch.object(scraper, "Docket", objects=Mock(filter=Mock(return_value=families))),
            patch.object(scraper, "OpinionCluster", objects=Mock(filter=Mock(return_value=same_day))),
            patch.object(scraper, "default_storage", open=Mock(side_effect=lambda *_: BytesIO(stored_bytes))),
        ):
            return scraper.Command.check_archive_docket_edition(site, item, COURT, {SECOND}, linked_archive=True)

    async def test_verified_same_day_original_preserves_the_existing_docket(self):
        async with michigan.Site() as site:
            await self.bind(site)
            self.assertEqual(self.check(site, [self.witness()]).docket_number, DOCKET)

    async def test_same_day_admission_remains_closed_on_negative_controls(self):
        cases = [
            ([self.witness()], {"with_receipt": False}),
            ([self.witness()], {"content": SECOND_BYTES + b"new version"}),
            ([self.witness()], {"stored_bytes": FIRST_BYTES + b"new version"}),
            ([self.witness(main_version=12)], {}),
            ([self.witness(blocked_day=None)], {}),
            ([self.witness(locator=FIRST + "?changed")], {}),
            ([self.witness(), self.witness(pk=201)], {}),
            ([], {}),
        ]
        async with michigan.Site() as site:
            await self.bind(site)
            for witnesses, options in cases:
                with self.subTest(witnesses=witnesses, options=options), self.assertRaisesRegex(
                    InvalidDocumentError, "unverified same-day edition"
                ):
                    self.check(site, witnesses, **options)
