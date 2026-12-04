from contextlib import nullcontext
from datetime import date
from hashlib import sha1, sha256
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import MagicMock, patch

from cl.scrapers.management.commands import cl_import_verified_govinfo as intake
from cl.scrapers.management.commands import cl_prepare_govinfo_filings as prepare


class ReadOnlyReceiptTest(TestCase):
    def test_nebraska_bankruptcy_short_docket_is_scoped_to_the_native_court(self):
        for court, docket, short in (
            ("nebraskab", "8:25-bk-81134", "25-81134"),
            ("nebraskab", "4:25-ap-04006", "25-04006"),
            ("ned", "8:25-bk-81134", None),
        ):
            with self.subTest(court=court, docket=docket), patch.object(prepare.Docket.objects, "filter") as query:
                prepare.matching_dockets(court, docket)
                [conditions] = query.call_args.args
                self.assertIn(("docket_number", docket), conditions.children)
                self.assertEqual(query.call_args.kwargs, {"court_id": court})
                if short:
                    self.assertIn(("docket_number", short), conditions.children)
                else:
                    self.assertEqual(
                        [child for child in conditions.children if isinstance(child, tuple) and child[0] == "docket_number"],
                        [("docket_number", docket)],
                    )

    def test_nebraska_publisher_pdf_cannot_bind_to_the_state_court(self):
        pdf = b"%PDF-synthetic"
        receipt = {
            "docket_id": 99, "court_id": "neb", "pacer_case_id": "100",
            "date_filed": "2026-12-02", "document_number": 282,
            "published_pdf_url": (
                "https://www.govinfo.gov/content/pkg/USCOURTS-neb-8_25-bk-81134/"
                "pdf/USCOURTS-neb-8_25-bk-81134-2.pdf"
            ),
            "sha1": sha1(pdf).hexdigest(),
        }
        with TemporaryDirectory() as directory:
            batch = Path(directory) / "batch.json"
            row = {"receipt": receipt, "sha256": sha256(pdf).hexdigest()}
            (batch.parent / "govinfo-99-282.pdf").write_bytes(pdf)
            batch.write_text(json.dumps([row]))
            with self.assertRaisesRegex(ValueError, "inconsistent public court identity"):
                intake.load_batch(batch)
            receipt["court_id"] = "nebraskab"
            batch.write_text(json.dumps([row]))
            ((filing, _),) = intake.load_batch(batch)
            self.assertEqual(filing.court_id, "nebraskab")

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
