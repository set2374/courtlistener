from contextlib import nullcontext
from datetime import date
from io import StringIO
import json
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch

from cl.scrapers.management.commands import cl_import_verified_govinfo as intake


class ReadOnlyReceiptTest(TestCase):
    def filing(self, document, existing=None):
        return intake.Filing(
            docket_id=99,
            court_id="paed",
            pacer_case_id="100",
            date_filed=date(2026, 11, 30),
            document_number=document,
            published_pdf_url=f"https://www.govinfo.gov/dummy-{document}.pdf",
            sha1="a" * 40,
            existing_opinion_id=existing,
        )

    def run_case(self, witness):
        target = SimpleNamespace(pk=1_600_000_002, cluster_id=30, plain_text="indexed")
        docket = SimpleNamespace(pk=99)
        output = StringIO()
        connection = MagicMock()
        existing = self.filing(5, existing=1_600_000_001)
        new = self.filing(6)
        with (
            patch.object(intake, "connection", connection),
            patch.object(intake.transaction, "atomic", side_effect=nullcontext),
            patch.object(intake, "disposition", side_effect=[witness, (docket, None, "ready")]),
            patch.object(intake, "save_filing", return_value=target) as save,
        ):
            intake.Command(stdout=output).apply_batch([(existing, b"old"), (new, b"new")])
        return [json.loads(line) for line in output.getvalue().splitlines()], save

    def test_missing_or_mismatched_witness_cannot_be_created(self):
        docket = SimpleNamespace(pk=99)
        for witness in [
            (docket, None, "ready"),
            (docket, SimpleNamespace(pk=1_600_000_003), "official_existing"),
            (None, None, "docket_policy_hold"),
        ]:
            with self.subTest(witness=witness):
                rows, save = self.run_case(witness)
                self.assertEqual([row["status"] for row in rows], ["existing_source_conflict"] * 2)
                save.assert_not_called()

    def test_exact_witness_allows_only_the_new_filing_to_be_created(self):
        docket = SimpleNamespace(pk=99)
        original = SimpleNamespace(pk=1_600_000_001, cluster_id=29, plain_text="original")
        rows, save = self.run_case((docket, original, "official_existing"))
        self.assertEqual([row["status"] for row in rows], ["official_existing", "created"])
        self.assertEqual(rows[0]["opinion_id"], original.pk)
        save.assert_called_once_with(self.filing(6), docket, b"new")
