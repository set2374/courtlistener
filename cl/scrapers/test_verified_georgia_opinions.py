"""Contract and replay tests for verified Georgia text."""

import json
from hashlib import sha256
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from urllib.parse import quote

from cl.scrapers.management.commands import (
    cl_import_verified_georgia_opinions as intake,
)


class Records(list):
    def filter(self, **kwargs):
        return self

    def exists(self):
        return bool(self)


def release(*dockets):
    if not dockets:
        dockets = ("S27A0001",)
    text = (
        "In the Supreme Court of Georgia\n"
        + "\n".join(dockets)
        + "\nArgued: November 8, 2026 — Decided: December 1, 2026\n"
        "Example v. Library\nSynthetic disposition.\n"
    )
    identity = f"opinion:{dockets[0]}"
    version = f"{identity}@2026-12-01"
    return {
        "dockets": list(dockets),
        "source_id": identity,
        "version_id": version,
        "caption": "Example v. Library",
        "caption_requires_review": len(dockets) > 1,
        "filed": "2026-12-01",
        "publisher_url": "https://www.gasupreme.gov/wp-content/uploads/2026/12/test.pdf",
        "text_url": f"https://api.georgiacommons.org/api/documents/{identity}/text?version="
        + quote(version, safe=""),
        "text_sha256": sha256(text.encode()).hexdigest(),
        "text": text,
    }


class GeorgiaTextPacketTest(TestCase):
    def test_binds_text_date_and_docket_set(self):
        row = release("S27A0001", "S27A0002")
        self.assertEqual(
            intake.prepare(json.dumps([row]).encode())[0]["dockets"],
            row["dockets"],
        )
        for key, changed in {
            "caption_requires_review": False,
            "dockets": ["S27A0001", "S27A9999"],
            "filed": "2026-12-02",
            "text": row["text"] + "modified",
            "text_url": row["text_url"] + "changed",
            "publisher_url": "https://example.invalid/test.pdf",
        }.items():
            with self.subTest(key=key), self.assertRaises(ValueError):
                intake.checked_row({**row, key: changed})

    def test_overlapping_dockets_cannot_appear_as_two_filings(self):
        first = release("S27A0001")
        second = release("S27A0002", "S27A0001")
        with self.assertRaisesRegex(ValueError, "identity repeats"):
            intake.prepare(json.dumps([first, second]).encode())

    def test_preview_holds_an_unreviewed_new_consolidated_caption(self):
        row = intake.checked_row(release("S27A0001", "S27A0002"))
        with patch.object(intake.Docket, "objects") as objects:
            objects.filter.return_value.filter.return_value.order_by.return_value = []
            self.assertEqual(
                intake.resolve(row, writer=False),
                ("caption_review", None, None),
            )

    def test_exact_existing_consolidated_opinion_and_conflicting_edition(self):
        row = intake.checked_row(release("S27A0001", "S27A0002"))
        docket = SimpleNamespace(
            docket_number="S27A0001, S27A0002",
            docket_number_raw="",
            blocked=False,
            date_blocked=None,
        )
        cluster = SimpleNamespace(blocked=False, date_blocked=None)
        opinion = SimpleNamespace(plain_text=row["text"])
        with (
            patch.object(intake.Docket, "objects") as dockets,
            patch.object(intake.OpinionCluster, "objects", Records([cluster])),
            patch.object(intake.Opinion, "objects", Records([opinion])),
        ):
            dockets.filter.return_value.filter.return_value.order_by.return_value = [
                docket
            ]
            self.assertEqual(
                intake.resolve(row, writer=False),
                ("exact_existing", docket, opinion),
            )
            opinion.plain_text = "Different exact body"
            self.assertEqual(
                intake.resolve(row, writer=False),
                ("same_day_hold", None, None),
            )
            cluster.blocked = True
            self.assertEqual(
                intake.resolve(row, writer=False), ("policy_hold", None, None)
            )

    def test_writer_conserves_source_and_native_identity(self):
        row = intake.checked_row(release())
        docket = SimpleNamespace(
            pk=None,
            docket_number="S27A0001",
            blocked=False,
            date_blocked=None,
        )
        cluster = SimpleNamespace(blocked=False, date_blocked=None)
        opinion = SimpleNamespace(local_path="text/synthetic.txt")
        metadata = object()
        start = intake.NATIVE_ID_FLOOR

        def save(items):
            self.assertIs(items["originating_court_information"], metadata)
            docket.pk = start
            cluster.pk = start + 1
            cluster.docket_id = docket.pk
            opinion.pk = start + 2
            opinion.cluster_id = cluster.pk

        with (
            patch.object(
                intake,
                "make_objects",
                return_value=(docket, [opinion], cluster, [], metadata),
            ) as build,
            patch.object(intake, "save_everything", side_effect=save),
        ):
            self.assertEqual(
                intake.create_opinion(row, "ga", None), (docket, opinion)
            )
            item, court, originals = build.call_args.args
            self.assertEqual(court, "ga")
            self.assertEqual(item["download_urls"], row["text_url"])
            self.assertEqual(item["docket_numbers"], "S27A0001")
            self.assertEqual(
                originals, [(item, row["text"].encode(), row["sha1"])]
            )
            self.assertEqual(build.call_args.kwargs, {
                "resolved_docket": None,
                "qualified_archive_storage": True,
                "qualified_archive_max_bytes": intake.MAX_TEXT,
                "qualified_archive_extension": ".txt",
            })
            self.assertEqual(opinion.plain_text, row["text"])
