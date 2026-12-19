from datetime import date
from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, Mock, patch

from django.core.management.base import CommandError
from juriscraper.lib.exceptions import InvalidDocumentError

from cl.scrapers import ca4_editions
from cl.scrapers.exceptions import SingleDuplicateError
from cl.scrapers.management.commands import cl_scrape_opinions as scraper

FILED = date(2026, 12, 1)
OFFICIAL = "https://www.ca4.uscourts.gov/opinions/255.P.pdf"
GOVINFO = (
    "https://www.govinfo.gov/content/pkg/USCOURTS-ca4-25-00006/"
    "pdf/USCOURTS-ca4-25-00006-0.pdf"
)
ITEM = {
    "download_urls": OFFICIAL,
    "docket_numbers": "25-5",
    "case_dates": FILED,
    "precedential_statuses": "Published",
}
COURT_TEXT = (
    "PUBLISHED\n UNITED STATES COURT OF APPEALS\n FOR THE FOURTH CIRCUIT\n"
    "No. 25-5\nFirst v. Second\nNo. 25-6\nThird v. Fourth\n"
    "Appeal from the district court\nArgued: October 10, 2026 Decided: December 1, 2026\n"
    "The judgment is affirmed.\f"
)
GOV_TEXT = "USCA4 Appeal: 25-6 Doc: 19 Filed: 12/01/2026 Pg: 1 of 1\n" + COURT_TEXT


class FourthCircuitEditionTests(IsolatedAsyncioTestCase):
    def test_inventory_identifies_primary_court_source_and_govinfo(self):
        with patch.object(scraper.Court.objects, "get", return_value=SimpleNamespace(id="ca4")):
            ((source_id, _, enabled, adapter),) = scraper.Command.inventory_sources([scraper.CA4_SOURCE])
        self.assertEqual(source_id, scraper.CA4_SOURCE)
        self.assertTrue(enabled)
        self.assertEqual(adapter.url, "https://www.ca4.uscourts.gov/opinions/recent-opinions")
        self.assertEqual(adapter.distributor_url, "https://www.govinfo.gov/wssearch/search")

    async def decide(self, item, incoming, rows, *, native_digest=None):
        async def candidates():
            for row in rows:
                yield row

        with (
            patch.object(ca4_editions.Opinion.objects, "filter") as query,
            patch.object(ca4_editions, "microservice", new_callable=AsyncMock) as extract,
        ):
            existing = query.return_value
            exact_query = Mock()
            exact_query.values_list.return_value.afirst = AsyncMock(return_value=native_digest)
            edition_query = Mock()
            edition_query.values_list.return_value = candidates()
            existing.filter.side_effect = [exact_query, edition_query]
            extract.return_value = Mock(json=Mock(return_value={"content": incoming}))
            result = await ca4_editions.already_indexed(item, b"%PDF-input", "digest")
            if native_digest:
                extract.assert_not_awaited()
            else:
                metadata = existing.filter.call_args.kwargs
                self.assertIn("25-0*5|25-0*6", metadata["cluster__docket__docket_number__regex"])
            return result

    async def test_matches_consolidated_mirrors_in_both_directions(self):
        existing_gov = (GOVINFO, GOV_TEXT, "Published", False, None, False, None)
        existing_court = (OFFICIAL, COURT_TEXT, "Published", False, None, False, None)
        incoming_gov = dict(ITEM, download_urls=GOVINFO, docket_numbers="25-006")
        self.assertTrue(await self.decide(ITEM, COURT_TEXT, [existing_gov]))
        self.assertTrue(await self.decide(incoming_gov, GOV_TEXT, [existing_court]))

    async def test_matches_sibling_govinfo_only_with_a_caption_bound_searchable_witness(self):
        sibling_url = GOVINFO.replace("25-00006", "25-00005")
        sibling_text = GOV_TEXT.replace("25-6 Doc: 19", "25-5 Doc: 51")
        incoming_gov = dict(ITEM, download_urls=sibling_url)
        visible = (GOVINFO, GOV_TEXT, "Published", False, None, False, None)
        self.assertTrue(await self.decide(incoming_gov, sibling_text, [visible]))

        for witness in (
            (GOVINFO, GOV_TEXT.replace("affirmed", "vacated"), "Published", False, None, False, None),
            (GOVINFO, GOV_TEXT, "Published", False, None, True, FILED),
            (GOVINFO.replace("25-00006", "25-00007"), GOV_TEXT, "Published", False, None, False, None),
        ):
            with self.subTest(witness=witness), self.assertRaisesRegex(InvalidDocumentError, "same-day edition"):
                await self.decide(incoming_gov, sibling_text, [witness])

    async def test_amended_release_requires_one_exact_current_public_digest(self):
        release = date(2026, 12, 9)
        amended = dict(
            ITEM, download_urls=OFFICIAL.replace(".P.pdf", ".p.pdf"),
            case_dates=release, other_dates="Amended release 2026-12-09",
        )
        visible = (amended["download_urls"], COURT_TEXT, "Published", False, None, False, None)
        private = (*visible[:5], True, FILED)
        empty_text = (visible[0], "", *visible[2:])

        async def rows(witnesses):
            for witness in witnesses:
                yield witness

        for witnesses in ([visible], [], [visible, visible], [private], [empty_text]):
            with (
                self.subTest(witnesses=witnesses),
                patch.object(ca4_editions.Opinion.objects, "filter") as query,
                patch.object(ca4_editions, "microservice", new_callable=AsyncMock) as extract,
            ):
                query.return_value.values_list.return_value.__getitem__.return_value = rows(witnesses)
                if not witnesses:
                    self.assertFalse(await ca4_editions.verify_current_amendment(amended, "digest"))
                elif witnesses == [visible]:
                    self.assertTrue(await ca4_editions.already_indexed(amended, b"%PDF-amended", "digest"))
                else:
                    with self.assertRaisesRegex(InvalidDocumentError, "amended edition requires verification"):
                        await ca4_editions.already_indexed(amended, b"%PDF-amended", "digest")
                query.assert_called_once_with(
                    cluster__docket__court_id="ca4",
                    cluster__docket__docket_number__regex=r"^25-0*5$",
                    cluster__date_filed__lte=release,
                    main_version__isnull=True,
                    download_url=amended["download_urls"],
                    sha1="digest",
                )
                extract.assert_not_awaited()

    async def test_amendment_witness_is_unique_with_distributor_copies(self):
        amended = date(2026, 12, 9)
        text = COURT_TEXT.replace(
            "The judgment is affirmed.",
            "Amended: December 9, 2026\nThe judgment is affirmed.",
        )
        original = (OFFICIAL, COURT_TEXT, "Published", False, None, False, None)
        direct = (
            OFFICIAL.replace(".P.pdf", ".p.pdf"), text,
            "Published", False, None, False, None, "digest", "pdf/amended.pdf",
        )
        distributor = (
            GOVINFO, text, "Unpublished", True, amended, False, None,
            "distributor-digest", "pdf/distributor.pdf",
        )
        sibling = (
            GOVINFO.replace("25-00006", "25-00005"), *distributor[1:],
        )

        async def rows(witnesses):
            for witness in witnesses:
                yield witness

        for candidates, accepted in (
            ([distributor, sibling, direct], True),
            ([distributor, sibling], False),
            ([distributor, direct, direct], False),
            ([distributor, (*direct[:-2], "different-digest", direct[-1])], False),
            ([distributor, direct, ("https://example.org/other.pdf", *direct[1:])], False),
        ):
            with (
                self.subTest(candidates=candidates),
                patch.object(ca4_editions.Opinion.objects, "filter") as query,
            ):
                prior_query = MagicMock()
                prior_query.filter.return_value = prior_query
                prior_query.exclude.return_value = prior_query
                prior_query.values_list.return_value.__getitem__.return_value = rows([original])
                successor_query = Mock()
                successor_query.values_list.return_value = rows(candidates)
                query.side_effect = [prior_query, successor_query]
                if accepted:
                    self.assertTrue(await ca4_editions.review_published_amendment(
                        ITEM, text, "digest", announced=False, editions=(FILED, amended)
                    ))
                else:
                    with self.assertRaisesRegex(InvalidDocumentError, "stored successor"):
                        await ca4_editions.review_published_amendment(
                            ITEM, text, "digest", announced=False, editions=(FILED, amended)
                        )

        with patch.object(ca4_editions.Opinion.objects, "filter") as query:
            prior_query = MagicMock()
            prior_query.filter.return_value = prior_query
            prior_query.exclude.return_value = prior_query
            prior_query.values_list.return_value.__getitem__.return_value = rows([original])
            successor_query = Mock()
            successor_query.values_list.return_value = rows([distributor, sibling])
            query.side_effect = [prior_query, successor_query]
            notice = dict(ITEM, case_dates=amended)
            with self.assertRaisesRegex(InvalidDocumentError, "stored successor"):
                await ca4_editions.review_published_amendment(
                    notice, text, "digest", announced=True, editions=(FILED, amended)
                )

    async def test_admits_fresh_document_and_keeps_native_digest_check(self):
        self.assertFalse(await self.decide(ITEM, COURT_TEXT, []))
        visible = (OFFICIAL, COURT_TEXT, "Published", False, None, False, None)
        self.assertFalse(await self.decide(ITEM, "", [], native_digest=visible))
        restricted = (OFFICIAL, COURT_TEXT, "Published", False, None, True, FILED)
        with self.assertRaisesRegex(InvalidDocumentError, "access or status review"):
            await self.decide(ITEM, "", [], native_digest=restricted)

    async def test_holds_different_editions_or_restricted_witnesses(self):
        for row in (
            (GOVINFO, GOV_TEXT.replace("affirmed", "vacated"), "Published", False, None, False, None),
            (GOVINFO, GOV_TEXT, "Published", False, None, True, FILED),
            (GOVINFO, GOV_TEXT, "Unpublished", True, FILED, False, None),
            (GOVINFO, "", "Published", False, None, False, None),
        ):
            with self.subTest(row=row), self.assertRaisesRegex(InvalidDocumentError, "same-day edition"):
                await self.decide(ITEM, COURT_TEXT, [row])

    def test_rejects_court_docket_status_and_date_conflicts(self):
        for before, after in (
            ("FOURTH CIRCUIT", "FIFTH CIRCUIT"),
            ("No. 25-5", "No. 25-7"),
            ("PUBLISHED", "UNPUBLISHED"),
            ("December 1", "December 2"),
        ):
            with self.subTest(after=after), self.assertRaises(InvalidDocumentError):
                ca4_editions.caption_dockets(COURT_TEXT.replace(before, after), ITEM, direct=True)

    def test_recognizes_a_lead_docket_and_repeated_number_label(self):
        caption = COURT_TEXT.replace("No. 25-5", "No. 25-5(L), No. 25-6")
        self.assertEqual(
            ca4_editions.caption_dockets(caption, ITEM, direct=True),
            {("25", 5), ("25", 6)},
        )

    async def test_native_duplicate_hook_stops_before_pressure_and_admits_new(self):
        command = scraper.Command()
        site = SimpleNamespace(
            court_id=scraper.CA4_SOURCE, verify_ca4_editions=True,
            download_content=AsyncMock(return_value=b"%PDF-input"),
        )
        duplicates = Mock()
        court = SimpleNamespace(pk="ca4")
        with patch.object(ca4_editions, "already_indexed", new=AsyncMock(return_value=True)):
            with self.assertRaises(SingleDuplicateError):
                await command.get_opinions_content(ITEM, site, court, duplicates, None)
        duplicates.press_on.assert_not_called()
        with patch.object(ca4_editions, "already_indexed", new=AsyncMock(return_value=False)):
            rows = await command.get_opinions_content(ITEM, site, court, duplicates, None)
        self.assertEqual(len(rows), 1)
        duplicates.press_on.assert_called_once()

    async def test_reuses_a_public_docket_and_rejects_private_or_ambiguous_dockets(self):
        public = SimpleNamespace(blocked=False, date_blocked=None)
        private = SimpleNamespace(blocked=True, date_blocked=FILED)

        async def candidates(rows):
            for row in rows:
                yield row

        with patch.object(ca4_editions.Docket.objects, "filter") as query:
            query.return_value.__getitem__.return_value = candidates([public])
            self.assertIs(await ca4_editions.resolve_public_docket(ITEM), public)
            for rows in ([private], [public, public]):
                query.return_value.__getitem__.return_value = candidates(rows)
                with self.assertRaises(InvalidDocumentError):
                    await ca4_editions.resolve_public_docket(ITEM)

    async def test_native_lookup_without_candidate_keeps_creation_path(self):
        async def empty():
            for row in ():
                yield row

        with (
            patch.object(ca4_editions.Docket.objects, "filter") as query,
            patch.object(ca4_editions, "find_docket_object", new=AsyncMock(return_value=None)) as lookup,
        ):
            query.return_value.__getitem__.return_value = empty()
            self.assertIsNone(await ca4_editions.resolve_public_docket(ITEM))
            self.assertFalse(lookup.await_args.kwargs["allow_create"])

    async def test_dispatch_scans_court_first_and_reports_unresolved_editions(self):
        court_source = AsyncMock(url=OFFICIAL)
        gov_source = AsyncMock(url=GOVINFO)
        court_source.__aenter__.return_value = court_source
        gov_source.__aenter__.return_value = gov_source
        module = SimpleNamespace(__name__=scraper.CA4_SOURCE, OfficialRecentSite=Mock(return_value=court_source), Site=Mock(return_value=gov_source))
        command = scraper.Command()
        with patch.object(command, "scrape_court", new=AsyncMock(side_effect=[CommandError("edition hold"), None])) as run:
            with self.assertRaisesRegex(CommandError, "review incomplete"):
                await command.parse_and_scrape_site(module, {"full_crawl": False})
        self.assertEqual([call.args[0] for call in run.await_args_list], [court_source, gov_source])
        self.assertTrue(all(call.kwargs["full_crawl"] for call in run.await_args_list))
        self.assertIs(court_source.verify_ca4_editions, True)
        self.assertIs(gov_source.verify_ca4_editions, True)
