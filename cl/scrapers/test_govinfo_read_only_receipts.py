from contextlib import nullcontext
from dataclasses import replace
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


class FloridaDocketChronologyTest(TestCase):
    source = intake.FLMD_PDF_URL.fullmatch(
        "https://ecf.flmd.uscourts.gov/cgi-bin/show_public_doc?2026-00037-16-3-cv"
    )

    def test_reassigned_docket_retains_original_filing_date(self):
        filed = date(2026, 11, 20)
        for opening in (None, date(2025, 12, 22), date(2026, 1, 7)):
            with self.subTest(opening=opening):
                docket = SimpleNamespace(
                    docket_number="3:26-cv-00037", docket_number_raw="3:26-cv-37",
                    date_filed=opening,
                )
                self.assertTrue(intake.matches_flmd_docket(docket, self.source, filed))

    def test_rejects_inconsistent_dates_and_conflicting_native_number(self):
        cases = (
            ("3:26-cv-37", None, date(2025, 12, 31)),
            ("3:26-cv-37", date(2027, 1, 1), date(2027, 2, 1)),
            ("3:26-cv-37", date(2026, 11, 21), date(2026, 11, 20)),
            ("3:25-cv-37", date(2025, 12, 22), date(2026, 11, 20)),
        )
        for raw, opening, filed in cases:
            with self.subTest(raw=raw, opening=opening, filed=filed):
                docket = SimpleNamespace(
                    docket_number="3:26-cv-00037", docket_number_raw=raw, date_filed=opening,
                )
                self.assertFalse(intake.matches_flmd_docket(docket, self.source, filed))


class FloridaCompanionFilingTest(TestCase):
    def setUp(self):
        self.target = self.docket(22, "2022", "3:26-cv-00222")
        self.lead = self.docket(11, "1011", "3:26-cv-00111")
        self.base_url = "https://ecf.flmd.uscourts.gov/cgi-bin/show_public_doc?"
        self.filing = intake.Filing(
            docket_id=self.target.pk, court_id="flmd", pacer_case_id="2022",
            date_filed=date(2026, 11, 10), document_number=8,
            published_pdf_url=self.base_url + "2026-00222-8-3-cv",
            sha1="a" * 40, original_sha256="b" * 64,
        )
        self.caption = (
            "UNITED STATES DISTRICT COURT\nMIDDLE DISTRICT OF FLORIDA\n"
            "Public caption one,     Case No. 3:26-cv-111-JUDGE\n"
            "Case No.: 3:26-cv-222-JUDGE\nORDER\n"
        )
        self.witness = self.opinion(self.lead, self.base_url + "2026-00111-6-3-cv")

    def docket(self, pk, pacer, number):
        return SimpleNamespace(
            pk=pk, court_id="flmd", pacer_case_id=pacer,
            docket_number=number, docket_number_raw=number,
            date_filed=date(2026, 10, 1), case_name="Public district court case",
            blocked=False, date_blocked=None,
        )

    def opinion(self, docket, url):
        return SimpleNamespace(
            pk=intake.NATIVE_ID_FLOOR + docket.pk, main_version_id=None,
            download_url=url, sha1=self.filing.sha1, local_path=Path("exact-original.pdf"),
            plain_text=self.caption,
            cluster=SimpleNamespace(
                docket=docket, docket_id=docket.pk, source=intake.ClusterSources.DIRECT_COURT_INPUT,
                date_filed=self.filing.date_filed, blocked=False, date_blocked=None,
            ),
        )

    def classify(self, holdings, *, valid_archive=True):
        with (
            patch.object(intake.Docket.objects, "filter") as dockets,
            patch.object(intake.Opinion.objects, "select_related") as opinions,
            patch.object(intake.ScrapeOpinionCommand, "stored_archive_digest_matches", return_value=valid_archive),
        ):
            dockets.return_value.select_related.return_value.order_by.return_value = [self.target]
            opinions.return_value.filter.side_effect = [holdings, []]
            return intake.disposition(self.filing)

    def test_shared_public_original_is_ready_on_its_independently_identified_docket(self):
        self.assertEqual(self.classify([self.witness]), (self.target, None, "ready"))

    def test_retry_returns_only_the_exact_requested_filing(self):
        requested = self.opinion(self.target, self.filing.published_pdf_url)
        for rows in ([requested, self.witness], [self.witness, requested]):
            with self.subTest(rows=rows):
                self.assertEqual(self.classify(rows), (self.target, requested, "official_existing"))

    def test_reference_after_order_heading_cannot_bind_the_companion(self):
        self.witness.plain_text = self.caption.replace("Case No.: 3:26-cv-222-JUDGE\n", "")
        self.witness.plain_text += "Case No.: 3:26-cv-222-JUDGE\n"
        self.assertEqual(self.classify([self.witness])[2], "existing_source_conflict")

    def test_equal_bytes_do_not_excuse_wrong_source_policy_or_archive(self):
        for target, attribute, value in (
            (self.witness, "download_url", self.filing.published_pdf_url),
            (self.witness, "download_url", self.base_url + "2026-00777-6-3-cv"),
            (self.witness, "main_version_id", 61),
            (self.witness.cluster, "blocked", True),
            (self.lead, "date_blocked", date(2026, 11, 10)),
            (self.lead, "pacer_case_id", self.target.pacer_case_id),
            (self.lead, "docket_number_raw", "3:26-cv-00777"),
        ):
            with self.subTest(attribute=attribute, value=value), patch.object(target, attribute, value):
                self.assertEqual(self.classify([self.witness])[2], "existing_source_conflict")
        self.assertEqual(self.classify([self.witness], valid_archive=False)[2], "existing_source_conflict")


class WestVirginiaReceiptTest(TestCase):
    url = "https://www.wvsd.uscourts.gov/sites/wvsd/files/opinions/order%20for%20publication.pdf"
    docket_number = "3:19-cv-00710"
    pdf = b"%PDF-synthetic public decision"

    def load(self, **updates):
        receipt = {
            "docket_id": 99,
            "court_id": "wvsd",
            "pacer_case_id": "1234",
            "published_docket_number": self.docket_number,
            "published_pdf_url": self.url,
            "date_filed": "2026-07-09",
            "document_number": 687,
            "sha1": sha1(self.pdf).hexdigest(),
            **updates,
        }
        with TemporaryDirectory() as directory:
            batch = Path(directory) / "batch.json"
            (batch.parent / "govinfo-99-687.pdf").write_bytes(self.pdf)
            batch.write_text(json.dumps([{"receipt": receipt, "sha256": sha256(self.pdf).hexdigest()}]))
            ((filing, _),) = intake.load_batch(batch)
        return filing

    def test_receipt_requires_exact_publisher_and_numbered_docket(self):
        self.assertEqual(self.load().published_docket_number, self.docket_number)
        for updates in (
            {"published_docket_number": None},
            {"published_docket_number": "3:19-00710"},
            {"published_docket_number": "3:19-cv-00710-1"},
            {"court_id": "wvnd"},
            {"pacer_case_id": None},
            {"attachment_number": 1},
            {"published_pdf_url": self.url + "?other=1"},
            {"published_pdf_url": self.url.replace("%20", "%2F")},
            {"published_pdf_url": self.url.replace("%20", "%5C")},
            {"published_pdf_url": self.url.replace("%20", "%252F")},
            {"published_pdf_url": self.url.replace("%20", "%00")},
            {"published_pdf_url": self.url.replace("%20", "%3F")},
            {"published_pdf_url": self.url.replace("%20", "%2G")},
            {"published_pdf_url": self.url.replace("%20", "%FF")},
            {"published_pdf_url": self.url.replace("/sites/wvsd/", "/sites/wvnd/")},
            {"published_pdf_url": self.url.replace("www.wvsd.", "www.wvsd.evil.")},
            {"court_id": "flmd", "published_pdf_url": "https://ecf.flmd.uscourts.gov/cgi-bin/show_public_doc?2019-00710-687-3-cv"},
        ):
            with self.subTest(updates=updates), self.assertRaisesRegex(ValueError, "public court identity"):
                self.load(**updates)

    def test_official_filenames_preserve_encoded_punctuation(self):
        url = self.url.replace("order%20for%20publication", "order%2C%20%28court%27s%20M%26O%29")
        self.assertEqual(self.load(published_pdf_url=url).published_pdf_url, url)

    def test_defendant_number_belongs_to_a_west_virginia_criminal_receipt(self):
        number = self.docket_number.replace("-cv-", "-cr-")
        filing = self.load(published_docket_number=number, published_defendant_number=2)
        self.assertEqual(filing.published_defendant_number, 2)
        for invalid in (None, "2", True, 0, -2, 32768):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "public court identity"):
                self.load(published_docket_number=number, published_defendant_number=invalid)
        with self.assertRaisesRegex(ValueError, "public court identity"):
            self.load(published_defendant_number=2)

    def test_numbered_docket_must_be_unique_and_uncontested(self):
        number = self.docket_number.replace("-cv-", "-cr-")
        filing = self.load(published_docket_number=number, published_defendant_number=2)
        chosen = SimpleNamespace(
            pk=filing.docket_id, case_name="Public case", docket_number=number,
            docket_number_raw=number, docket_number_core="1900710", federal_defendant_number=2,
            blocked=False, date_blocked=None, date_filed=date(2019, 1, 2),
        )
        competitor = SimpleNamespace(
            pk=100, docket_number=number, docket_number_raw=number, federal_defendant_number=2,
        )
        lead = SimpleNamespace(
            pk=101, docket_number=number, docket_number_raw=number, federal_defendant_number=None,
        )
        holding = SimpleNamespace(
            pk=812, cluster=SimpleNamespace(docket_id=lead.pk, date_filed=filing.date_filed),
            main_version_id=None, download_url="", sha1="", local_path=Path(),
        )
        for siblings, holdings, expected in (
            ([chosen, lead], [], "ready"),
            ([lead, competitor], [], "docket_identity_unavailable"),
            ([chosen, competitor], [], "docket_identity_unavailable"),
            ([chosen, lead], [holding], "unidentified_same_day_opinion"),
        ):
            with (
                self.subTest(siblings=siblings, holdings=holdings),
                patch.object(intake.Docket.objects, "filter") as lookup,
                patch.object(intake.Opinion.objects, "select_related") as opinions,
            ):
                family, group = MagicMock(), MagicMock()
                lookup.side_effect = [family, group]
                family.select_related.return_value.order_by.return_value = [chosen]
                group.order_by.return_value = siblings
                opinions.return_value.filter.side_effect = [[], holdings]
                self.assertEqual(intake.disposition(filing)[2], expected)

    def test_native_disposition_requires_one_public_matching_docket(self):
        filing = self.load()
        base = {
            "pk": filing.docket_id,
            "case_name": "Public court case",
            "docket_number": self.docket_number,
            "docket_number_raw": "3:19-cv-710-Judge",
            "date_filed": date(2019, 3, 15),
            "blocked": False,
            "date_blocked": None,
        }
        for updates, additional, expected in (
            ({}, [], "ready"),
            ({"docket_number": "5:19-cv-00710"}, [], "docket_identity_unavailable"),
            ({"docket_number_raw": "3:19-cr-00710"}, [], "docket_identity_unavailable"),
            ({"date_filed": date(2026, 7, 10)}, [], "docket_identity_unavailable"),
            ({"blocked": None}, [], "docket_policy_hold"),
            ({"date_blocked": date(2026, 7, 10)}, [], "docket_policy_hold"),
            ({}, [{"pk": 100}], "docket_identity_unavailable"),
            ({}, [{"pk": 100, "blocked": True}], "docket_policy_hold"),
        ):
            dockets = [SimpleNamespace(**{**base, **values}) for values in (updates, *additional)]
            with (
                self.subTest(updates=updates, additional=additional),
                patch.object(intake.Docket.objects, "filter") as family,
                patch.object(intake.Opinion.objects, "select_related") as opinions,
            ):
                family.return_value.select_related.return_value.order_by.return_value = dockets
                opinions.return_value.filter.return_value = []
                self.assertEqual(intake.disposition(filing)[2], expected)


class NevadaTransferReceiptTest(TestCase):
    pdf = b"%PDF-synthetic public decision"
    url = "https://storage.courtlistener.com/recap/gov.uscourts.nvd.1234/gov.uscourts.nvd.1234.11.0.pdf"
    source_url = "https://ecf.flmd.uscourts.gov/cgi-bin/show_public_doc?2026-00555-6-6-cv"
    caption = "Example Plaintiff v. Example Defendant"
    docket_number = "3:26-cv-00450"

    def load(self, **updates):
        receipt = {
            "docket_id": 99, "court_id": "nvd", "pacer_case_id": "1234", "document_number": 11,
            "date_filed": "2026-11-18", "published_pdf_url": self.url,
            "published_transfer_source_url": self.source_url, "published_transfer_pdf_sha256": "b" * 64,
            "published_case_name": self.caption, "published_docket_number": self.docket_number,
            "sha1": sha1(self.pdf).hexdigest(), **updates,
        }
        with TemporaryDirectory() as directory:
            batch = Path(directory) / "batch.json"
            (batch.parent / "govinfo-99-11.pdf").write_bytes(self.pdf)
            batch.write_text(json.dumps([{"receipt": receipt, "sha256": sha256(self.pdf).hexdigest()}]))
            ((filing, _),) = intake.load_batch(batch)
        return filing

    def test_binds_both_publications_and_keeps_the_issuer(self):
        filing = self.load()
        self.assertEqual((filing.court_id, filing.published_case_name), ("nvd", self.caption))
        self.assertEqual(filing.published_transfer_source_url, self.source_url)
        for invalid in (
            {"court_id": "flmd"}, {"pacer_case_id": "4321"}, {"document_number": 6},
            {"attachment_number": 1}, {"published_transfer_source_url": self.source_url.replace("-6-6-", "-6-1-6-")},
            {"published_transfer_source_url": self.source_url.replace("flmd", "nvd")},
            {"published_pdf_url": self.url.replace("/recap/", "/misc/")},
            {"published_docket_number": "3:26-cr-00450", "published_defendant_number": 1},
            {"published_transfer_pdf_sha256": "unconfirmed"}, {"published_case_name": ""},
            {"published_case_name": self.caption + "\nVerified caption"},
        ):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "public court identity"):
                self.load(**invalid)

    def test_requires_distinct_public_issuing_docket_and_detects_a_receiving_copy(self):
        filing = self.load()
        base = {
            "pk": filing.docket_id, "case_name": "", "docket_number": self.docket_number,
            "docket_number_raw": "3:26-cv-450-AB-CD", "date_filed": date(2026, 11, 13),
            "blocked": False, "date_blocked": None,
        }
        receiving = SimpleNamespace(
            pk=102, cluster=SimpleNamespace(docket_id=108, blocked=False, date_filed=filing.date_filed),
            main_version_id=None, download_url=self.source_url, sha1="c" * 40, local_path=Path(),
        )
        issued = SimpleNamespace(
            pk=intake.NATIVE_ID_FLOOR,
            cluster=SimpleNamespace(docket_id=filing.docket_id, blocked=False, date_blocked=None,
                                    date_filed=filing.date_filed, source=intake.ClusterSources.DIRECT_COURT_INPUT),
            main_version_id=None, download_url=self.source_url, sha1=filing.sha1, local_path=Path(),
        )
        for changes, holdings, expected in (
            ({}, [], "ready"),
            ({"blocked": None}, [], "docket_policy_hold"),
            ({"docket_number_raw": "3:26-cv-00451"}, [], "docket_identity_unavailable"),
            ({"date_filed": date(2026, 11, 19)}, [], "docket_identity_unavailable"),
            ({}, [receiving], "existing_source_conflict"),
            ({}, [issued], "official_existing"),
        ):
            with (
                self.subTest(changes=changes, expected=expected),
                patch.object(intake.Docket.objects, "filter") as lookup,
                patch.object(intake.Opinion.objects, "select_related") as opinions,
            ):
                lookup.return_value.select_related.return_value.order_by.return_value = [SimpleNamespace(**{**base, **changes})]
                opinions.return_value.filter.side_effect = [holdings, []]
                self.assertEqual(intake.disposition(filing)[2], expected)
                lookup.assert_called_once_with(court_id="nvd", pacer_case_id="1234")

    def test_case_caption_fallback_only_applies_to_the_new_cluster(self):
        filing = self.load()
        for native, expected in (("", self.caption), ("Existing Case v. Example Defendant", "Existing Case v. Example Defendant")):
            docket = SimpleNamespace(case_name=native, case_name_short="Existing", docket_number=self.docket_number,
                                     blocked=False, court=object())
            native_id = intake.NATIVE_ID_FLOOR
            opinion, cluster = SimpleNamespace(pk=native_id), SimpleNamespace(pk=native_id)
            with (
                self.subTest(native=native),
                patch.object(intake, "make_objects", return_value=(docket, [opinion], cluster, [], None)) as make,
                patch.object(intake, "save_everything"),
            ):
                self.assertEqual(intake.save_filing(filing, docket, self.pdf), opinion)
                self.assertEqual(make.call_args.args[0]["case_names"], expected)
                self.assertEqual(make.call_args.args[2][0][0]["download_urls"], self.source_url)
                self.assertIs(make.call_args.kwargs["resolved_docket"], docket)
                self.assertTrue(make.call_args.kwargs["qualified_archive_storage"])
                self.assertEqual(make.call_args.kwargs["qualified_archive_max_bytes"], intake.PDF_LIMIT)
                self.assertEqual(docket.case_name, native)


class ReadOnlyReceiptTest(TestCase):
    def test_main_and_attachment_have_distinct_native_paths(self):
        main_path, family = prepare.native_document_paths("ca10", "12345", 15)
        attachment_path, _ = prepare.native_document_paths("ca10", "12345", 15, 1)
        parent = "recap/gov.uscourts.ca10.12345.15.0.pdf"
        attachment = "recap/gov.uscourts.ca10.12345.15.1.pdf"
        self.assertTrue(main_path.fullmatch(parent))
        self.assertFalse(main_path.fullmatch(attachment))
        self.assertTrue(attachment_path.fullmatch(attachment))
        self.assertFalse(attachment_path.fullmatch(parent))
        self.assertTrue(family.fullmatch(parent) and family.fullmatch(attachment))

    def test_numbered_native_receipts_preserve_main_and_attachment_in_the_same_batch(self):
        pdf = b"%PDF-synthetic"
        receipt = {
            "docket_id": 99, "court_id": "ca10", "pacer_case_id": None,
            "date_filed": "2026-11-30", "document_number": 15,
            "published_pdf_url": self.docket_bound_filing().published_pdf_url,
            "sha1": sha1(pdf).hexdigest(),
        }
        attachment = b"%PDF-synthetic separate order"
        numbered = {
            **receipt, "attachment_number": 1, "sha1": sha1(attachment).hexdigest(),
            "published_pdf_url": receipt["published_pdf_url"].replace("-0.pdf", "-1.pdf"),
        }
        with TemporaryDirectory() as directory:
            batch = Path(directory) / "batch.json"
            (batch.parent / "govinfo-99-15.pdf").write_bytes(pdf)
            (batch.parent / "govinfo-99-15-1.pdf").write_bytes(attachment)
            rows = [{"receipt": receipt, "sha256": sha256(pdf).hexdigest()},
                    {"receipt": numbered, "sha256": sha256(attachment).hexdigest()}]
            batch.write_text(json.dumps(rows))
            filings = intake.load_batch(batch)
            self.assertEqual([filing.identity for filing, _ in filings], [
                ("ca10", 99, 15, 0), ("ca10", 99, 15, 1),
            ])
            for invalid in (0, True, -1):
                numbered["attachment_number"] = invalid
                batch.write_text(json.dumps(rows))
                with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "inconsistent public court identity"):
                    intake.load_batch(batch)
            numbered.update(
                attachment_number=1, court_id="ca4", pacer_case_id="101",
                published_pdf_url=numbered["published_pdf_url"].replace("USCOURTS-ca10", "USCOURTS-ca4"),
            )
            batch.write_text(json.dumps(rows))
            with self.assertRaisesRegex(ValueError, "inconsistent public court identity"):
                intake.load_batch(batch)

    def docket_bound_filing(self):
        return replace(
            self.filing(15), court_id="ca10", pacer_case_id=None,
            published_pdf_url=(
                "https://www.govinfo.gov/content/pkg/USCOURTS-ca10-26-09600/"
                "pdf/USCOURTS-ca10-26-09600-0.pdf"
            ),
        )

    def test_public_provider_docket_requires_unique_exact_number_and_provenance(self):
        native = dict(
            pk=99, docket_number="26-9600", docket_number_raw="26-9600",
            source=prepare.Docket.RECAP, blocked=False, date_blocked=None, case_name="Public case",
        )
        cases = (
            ([native], True),
            ([native, {**native, "pk": 100, "docket_number": "another", "blocked": True}], False),
            ([{**native, "source": prepare.Docket.SCRAPER}], False),
            ([{**native, "date_blocked": date(2026, 12, 1)}], False),
            ([{**native, "pk": prepare.NATIVE_ID_FLOOR}], False),
            ([{**native, "docket_number_raw": "other"}], False),
        )
        for rows, allowed in cases:
            with self.subTest(rows=rows), patch.object(prepare.Docket.objects, "filter") as query:
                lookup = query.return_value.select_related.return_value.order_by.return_value
                locked = lookup.select_for_update.return_value
                locked.__getitem__.return_value = [SimpleNamespace(**row) for row in rows]
                result = prepare.tenth_circuit_provider_docket("ca10", "26-09600", lock=True)
                self.assertEqual(result is not None, allowed)
                lookup.select_for_update.assert_called_once_with(of=("self",))
                [conditions] = query.call_args.args
                self.assertEqual(conditions.children, [
                    ("docket_number__in", ("26-9600", "26-09600")),
                    ("docket_number_raw__in", ("26-9600", "26-09600")),
                ])
                self.assertEqual(query.call_args.kwargs, {"court_id": "ca10"})

    def test_missing_pacer_receipt_refuses_a_different_docket_and_unproved_same_day_opinion(self):
        filing = self.docket_bound_filing()
        docket = SimpleNamespace(pk=99, pacer_case_id=None, blocked=False, docket_number_raw="26-9600", case_name="Case")
        row = SimpleNamespace(
            pk=110, main_version_id=None, local_path=SimpleNamespace(name=""),
            download_url="https://www.ca10.uscourts.gov/other.pdf", sha1="b" * 40,
            cluster=SimpleNamespace(docket_id=99, blocked=False, date_filed=filing.date_filed),
        )
        with (
            patch.object(intake, "tenth_circuit_provider_docket", return_value=docket) as anchor,
            patch.object(intake.Opinion.objects, "select_related") as opinions,
        ):
            store = opinions.return_value.select_for_update.return_value.order_by.return_value
            store.filter.side_effect = [[], [], [], [row]]
            self.assertEqual(intake.disposition(replace(filing, docket_id=100), lock=True)[2], "docket_identity_unavailable")
            self.assertEqual(intake.disposition(filing, lock=True)[2], "ready")
            self.assertEqual(intake.disposition(filing, lock=True)[2], "unidentified_same_day_opinion")
            anchor.assert_called_with("ca10", "26-09600", lock=True)

    def test_docket_anchor_observes_family_hold_if_pacer_case_id_is_added(self):
        filing = self.docket_bound_filing()
        docket = SimpleNamespace(pk=99, pacer_case_id="811", docket_number_raw="26-9600", case_name="Case", blocked=False)
        with (
            patch.object(intake, "tenth_circuit_provider_docket", return_value=docket),
            patch.object(intake.Docket.objects, "filter") as query,
        ):
            family = query.return_value.select_related.return_value.order_by.return_value
            family.select_for_update.return_value = [docket, SimpleNamespace(pk=102, blocked=True)]
            self.assertEqual(intake.disposition(filing, lock=True)[2], "docket_policy_hold")
            query.assert_called_once_with(court_id="ca10", pacer_case_id="811")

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
            ({"blocked": False}, {"download_url": "other-edition.pdf"}, False, False,
             "already_held_by_source_or_bytes"),
            # Same court, docket, date and current URL can belong to another filing.
            ({"blocked": False}, {"sha1": "b" * 40}, False, False,
             "source_or_digest_identity_conflict"),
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
