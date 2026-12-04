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
    def test_tenth_circuit_candidates_preserve_exact_forms_and_reject_collision(self):
        for court, docket, short in (
            ("ca10", "26-03222", "26-3222"),
            ("ca10", "26-3222", None),
            ("ca10", "26-00000", None),
            ("ca10", "26-03222-A", None),
            ("ca4", "26-03222", None),
        ):
            with self.subTest(court=court, docket=docket), patch.object(prepare.Docket.objects, "filter") as query:
                candidates = query.return_value.only.return_value.order_by.return_value
                candidates.__getitem__.return_value = [object(), object()]
                self.assertEqual(
                    prepare.resolve_filing({"docket_number": docket}, court, repeated=False),
                    {"status": "docket_identity_unresolved"},
                )
                [conditions] = query.call_args.args
                self.assertEqual(query.call_args.kwargs, {"court_id": court})
                expected = [("docket_number", docket)]
                if short:
                    expected.append(("docket_number", short))
                self.assertEqual(conditions.children, expected)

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

    def test_exact_index_private_match_requires_current_public_original(self):
        stamp = {
            "docket_number": "1:26-cv-00999",
            "filed_date": "2026-12-02",
            "pdf": "https://www.govinfo.gov/synthetic.pdf",
            "sha1": "a" * 40,
        }
        docket = SimpleNamespace(blocked=False, pacer_case_id="100", docket_number_raw="1:26-cv-00999",
                                 case_name="Synthetic case")
        exact_cluster = dict(blocked=True, date_blocked=date(2026, 12, 3), docket_id=99,
                             date_filed=date(2026, 12, 2))
        exact_opinion = dict(pk=101, main_version_id=None, plain_text="Verified",
                             download_url=stamp["pdf"], sha1=stamp["sha1"])
        cases = (
            ({}, {}, False, False, "already_held_index_private"),
            ({"blocked": False}, {}, False, False, "already_held_by_source_or_bytes"),
            ({"date_blocked": None}, {}, False, False, "source_or_digest_identity_conflict"),
            ({"date_filed": date(2026, 12, 1)}, {}, False, False, "source_or_digest_identity_conflict"),
            ({"docket_id": 98}, {}, False, False, "source_or_digest_identity_conflict"),
            ({}, {"main_version_id": 100}, False, False, "source_or_digest_identity_conflict"),
            ({}, {"sha1": "b" * 40}, False, False, "source_or_digest_identity_conflict"),
            ({}, {"download_url": "different.pdf"}, False, False, "source_or_digest_identity_conflict"),
            ({}, {"plain_text": "   "}, False, False, "source_or_digest_identity_conflict"),
            ({}, {}, True, False, "source_or_digest_identity_conflict"),
            ({}, {}, False, True, "docket_restricted_or_incomplete"),
        )
        for cluster, opinion, duplicate, blocked_family, expected in cases:
            with self.subTest(cluster=cluster, opinion=opinion, duplicate=duplicate, blocked_family=blocked_family):
                row = SimpleNamespace(**{**exact_opinion, **opinion},
                                      cluster=SimpleNamespace(**{**exact_cluster, **cluster}))
                with (
                    patch.object(prepare, "matching_dockets", return_value=[docket]),
                    patch.object(prepare.Docket.objects, "filter") as family,
                    patch.object(prepare.Opinion.objects, "filter") as candidates,
                ):
                    family.return_value.filter.return_value.exists.return_value = blocked_family
                    family.return_value.values_list.return_value = [99]
                    candidates.return_value.select_related.return_value.only.return_value = [row] * (1 + duplicate)
                    receipt = prepare.resolve_filing(stamp, "caed", repeated=False)
                    self.assertEqual(receipt["status"], expected)
                    self.assertNotIn("receipt", receipt)

    def test_index_private_match_cannot_witness_same_day_import(self):
        court, docket_number, filed = "caed", "1:26-cv-00999", date(2026, 12, 2)
        candidate = {"status": "same_day_opinion_identity_unresolved"}
        groups = {(court, docket_number, filed): [
            ({}, {"status": "already_held_index_private", "opinion_ids": [101]}),
            ({}, candidate),
        ]}
        with patch.object(prepare, "matching_dockets") as match:
            prepare.qualify_same_day_filings(groups)
        match.assert_not_called()
        self.assertEqual(candidate["status"], "same_day_opinion_identity_unresolved")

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
