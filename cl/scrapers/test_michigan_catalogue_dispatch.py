from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from django.core.management.base import CommandError
from django.db.models import Q
from django.test import SimpleTestCase
from juriscraper.lib.exceptions import InvalidDocumentError
from juriscraper.opinions.united_states.state import michigan_business_catalogue as michigan

from cl.scrapers.management.commands import cl_scrape_opinions as scraper
from cl.search.cluster_sources import ClusterSources


def listing(circuit, serial, **overrides):
    return michigan.catalogue_row({
        "url": f"/4aabbc/siteassets/business-court-opinions/c{circuit:02d}-2026-{serial:06d}-cb.pdf",
        "caseName": "Example v Sample",
        "caseNumber": f"26-{serial:06d}-CB",
        "pleadingOrderDate": "2026-12-02T05:00:00+00:00",
        **overrides,
    })


async def enabled_courts(*circuits):
    for circuit in circuits:
        yield f"micirct{circuit}"


class MichiganCatalogueDispatchTests(SimpleTestCase):
    def test_inventory_keeps_the_aggregate_and_numbered_courts_distinct(self):
        def court(pk):
            return SimpleNamespace(
                id=pk, has_opinion_scraper=pk in {"micirct", "micirct3"},
                full_name=pk, short_name=pk, jurisdiction="ST", in_use=True,
                url=None, start_date=None, end_date=None,
            )

        with (
            patch.object(scraper, "Court", objects=Mock(get=Mock(side_effect=lambda id: court(id)))),
            patch.object(scraper, "find_court_by_id", return_value=[{"id":"matched"}]),
        ):
            inventory = scraper.Command.build_source_inventory([michigan.__name__])
        entries = {entry["source_id"]: entry for entry in inventory["sources"]}
        self.assertEqual(inventory["source_count"], 1 + len(michigan.Site.catalogue_circuits))
        self.assertEqual(inventory["enabled_source_count"], 2)
        self.assertEqual(entries[michigan.__name__]["court_id"], "micirct")
        self.assertTrue(entries[michigan.Site.circuit_source_id(3)]["enabled"])
        self.assertFalse(entries[michigan.Site.circuit_source_id(6)]["enabled"])

    async def run_catalogue(self, rows, *enabled, writer_error=None):
        source = michigan.Site()
        source.collect = AsyncMock(return_value=rows)
        command = scraper.Command()
        seen = []

        async def write(site, full_crawl):
            seen.append([site.court_id, [row["download_urls"] for row in site], full_crawl])
            if writer_error and site.court_id == site.circuit_source_id(3):
                raise writer_error

        command.scrape_court = AsyncMock(side_effect=write)
        queryset = Mock()
        queryset.values_list.return_value = enabled_courts(*enabled)
        with (
            patch.object(michigan, "Site", return_value=source),
            patch.object(scraper, "Court", objects=Mock(filter=Mock(return_value=queryset))),
            self.assertLogs(scraper.logger.name, "INFO") as logs,
        ):
            try:
                await command.parse_and_scrape_site(michigan, {"full_crawl": False})
            except CommandError as exc:
                error = str(exc)
            else:
                error = None
        source.collect.assert_awaited_once_with()
        return seen, logs.output, error

    async def test_one_snapshot_routes_unrelated_circuits_and_records_a_real_empty(self):
        first = listing(3, 1)
        second = listing(6, 2)
        seen, logs, error = await self.run_catalogue([second, first], 3, 6, 9)
        self.assertIsNone(error)
        self.assertEqual(seen, [
            [michigan.Site.circuit_source_id(3), [first["url"]], False],
            [michigan.Site.circuit_source_id(6), [second["url"]], False],
        ])
        self.assertTrue(any(f"{michigan.__name__}: Successfully found 2 items." in line for line in logs))
        self.assertTrue(any(f"{michigan.Site.circuit_source_id(9)}: Successfully found 0 items." in line for line in logs))

    async def test_unassigned_disabled_and_document_holds_fail_without_dropping_other_circuits(self):
        rows = [listing(3, 1), listing(6, 2), listing(9, 3)]
        rows.append(dict(listing(6, 4), circuit=None))
        rows.append(dict(listing(6, 5), catalogue_date=None))
        seen, logs, error = await self.run_catalogue(rows, 3, 6, 14, writer_error=CommandError("Native hold"))
        self.assertEqual([call[0] for call in seen], [
            michigan.Site.circuit_source_id(3), michigan.Site.circuit_source_id(6),
        ])
        self.assertIn("'unresolved_circuit': 1", error)
        self.assertIn("'missing_listing_date': 1", error)
        self.assertIn("{9: 1}", error)
        for circuit in (3, 6, 14):
            source_id = michigan.Site.circuit_source_id(circuit)
            self.assertTrue(any(f"Starting enabled scraper module: {source_id}" in line for line in logs))
            self.assertTrue(any(f"Enabled scraper module failed: {source_id}" in line for line in logs))
        self.assertFalse(any("Successfully found 0 items." in line for line in logs))

    async def test_publisher_denial_stops_remaining_requests_and_fails_the_started_circuit(self):
        seen, logs, error = await self.run_catalogue(
            [listing(3, 1), listing(6, 2)], 3, 6,
            writer_error=ValueError("publisher declined the request"),
        )
        self.assertEqual(len(seen), 1)
        self.assertIn("publisher declined the request", error)
        self.assertTrue(any(f"Enabled scraper module failed: {michigan.Site.circuit_source_id(3)}" in line for line in logs))
        self.assertFalse(any(michigan.Site.circuit_source_id(6) in line for line in logs))

    async def test_native_checkpoint_holds_a_wrong_docket_or_unsupported_day(self):
        row = listing(3, 1)
        url, day = row["url"], row["catalogue_date"]
        court = SimpleNamespace(pk="micirct3")
        digest = "a" * 40
        cases = (
            ("2026-000001-CB", day, True),
            ("2026-000011-CB", day, False),
            ("2026-000001-CB", day - timedelta(days=5), True),
            ("2026-000001-CB", day - timedelta(days=7), True),
            ("2026-000001-CB", day - timedelta(days=8), False),
            ("2026-000001-CB", day + timedelta(days=1), False),
        )
        async with michigan.Site() as site:
            await site.bind_circuit(3, [row])
            for docket, filed, accepted in cases:
                query = Mock()
                query.annotate.return_value = query
                query.values_list.return_value = query
                query.iterator.return_value = iter([
                    (url, court.pk, docket, filed, 10, digest, "original.pdf", 85,
                     False, None, False, None, None, "Unpublished", ClusterSources.COURT_WEBSITE),
                ])
                holds = set()
                with (
                    self.subTest(docket=docket, filed=filed),
                    patch.object(scraper, "Opinion", objects=Mock(filter=Mock(return_value=query))),
                    patch.object(scraper.Command, "stored_archive_digest_matches", return_value=True),
                ):
                    results = scraper.Command.published_original_checkpoint(
                        site, court, linked_archive=True, held_urls=holds,
                    )
                self.assertEqual(results, {url: (10, digest, 85)} if accepted else {})
                self.assertEqual(holds, set() if accepted else {url})

    async def test_checkpoint_rechecks_extra_dockets_against_the_verified_original(self):
        row = listing(3, 1)
        url, day = row["url"], row["catalogue_date"]
        court = SimpleNamespace(pk="micirct3")
        digest = "a" * 40
        docket = "2026-000001-CB, 2026-000002-CB"
        caption = (
            "STATE OF MICHIGAN\nIN THE CIRCUIT COURT FOR THE COUNTY OF WAYNE\n"
            "Example v Example\nCase No. 2026-000001-CB\nConsolidated with:\n"
            "Case No. 2026-000002-CB\nOPINION AND ORDER\n"
            f"At a session of said Court on {day:%B} {day.day}, {day.year}.\n"
        )
        async with michigan.Site() as site:
            await site.bind_circuit(3, [row])
            for actual, expected in (
                (caption, True),
                (caption.replace("Consolidated with:", "Related proceedings:"), False),
                (caption.replace("000002-CB", "000009-CB"), False),
                (caption.replace("OPINION AND ORDER", "PROPOSED ORDER"), False),
            ):
                with self.subTest(caption=actual):
                    rows = Mock()
                    rows.annotate.return_value = rows
                    rows.values_list.return_value = rows
                    rows.iterator.return_value = iter([
                        (url, court.pk, docket, day, 10, digest, "original.pdf", 85,
                         False, None, False, None, None, "Unpublished", ClusterSources.COURT_WEBSITE),
                    ])
                    text = Mock()
                    text.values_list.return_value.first.return_value = actual
                    query = Mock(side_effect=[rows, text])
                    holds = set()
                    with (
                        patch.object(scraper, "Opinion", objects=Mock(filter=query)),
                        patch.object(scraper.Command, "stored_archive_digest_matches", return_value=True),
                    ):
                        result = scraper.Command.published_original_checkpoint(
                            site, court, linked_archive=True, held_urls=holds,
                        )
                    self.assertEqual(result, {url: (10, digest, 85)} if expected else {})
                    self.assertEqual(holds, set() if expected else {url})
                    query.assert_called_with(pk=10)

    def test_raw_number_is_a_conflict_candidate_without_binding_an_alias(self):
        source = michigan.Site()
        docket = "26-001477-CB"
        stored = SimpleNamespace(docket_number="2026-1477-CB", blocked=False, date_blocked=None)
        query = Mock(only=Mock(return_value=[stored]))
        court = SimpleNamespace(pk="micirct3")
        pattern = source.publisher_docket_family(docket)
        with patch.object(scraper, "Docket", objects=Mock(filter=Mock(return_value=query))) as model:
            with self.assertRaisesRegex(InvalidDocumentError, "family needs identity review"):
                scraper.Command.check_archive_docket_edition(
                    source, {"docket_numbers": docket, "case_dates": date(2026, 12, 2)},
                    court, {"official.pdf"}, linked_archive=True,
                )
        model.objects.filter.assert_called_once_with(
            Q(docket_number__iregex=pattern) | Q(docket_number_raw__iregex=pattern),
            court=court,
        )
