"""The native command preserves verified writes while reporting source holds."""

from types import SimpleNamespace
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from django.core.management.base import CommandError

from cl.scrapers.management.commands.cl_scrape_opinions import Command


class PublisherQualificationTest(IsolatedAsyncioTestCase):
    async def test_unqualified_originals_fail_the_source_after_verified_writes(self):
        for holds in (0, 9):
            with self.subTest(holds=holds):
                site = SimpleNamespace(
                    court_id="test-court", publisher_original_hold_count=holds
                )
                module = SimpleNamespace(Site=lambda **_: SimpleNamespace(
                    parse=AsyncMock(return_value=site)
                ))
                command = Command()
                with patch.object(command, "scrape_court", new_callable=AsyncMock) as scrape:
                    if holds:
                        with self.assertRaisesRegex(CommandError, "9 publisher row"):
                            await command.parse_and_scrape_site(module, {"full_crawl": False})
                    else:
                        await command.parse_and_scrape_site(module, {"full_crawl": False})
                    scrape.assert_awaited_once_with(site, False)
