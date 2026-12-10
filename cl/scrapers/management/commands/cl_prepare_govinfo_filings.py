"""Prepare native intake receipts for verified GovInfo court filings."""

from __future__ import annotations

import json
import re
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from hashlib import sha1, sha256
from pathlib import Path
from tempfile import NamedTemporaryFile

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.db.models import Q

from cl.lib.model_helpers import make_docket_number_core
from cl.lib.pacer import pacer_to_cl_ids
from cl.lib.recap_utils import get_bucket_name, get_document_filename
from cl.search.models import Docket, Opinion

PROOF_VERSION = 1
COURT_ORDER_ATTACHMENT = "court_order_attachment_verified"
# Keep the Library's public proof and queue limits aligned with native intake.
PDF_LIMIT = 40_000_000
GOVINFO = "https://www.govinfo.gov"
NATIVE_ID_FLOOR = 1_500_000_000
COURT_ALIASES = {**pacer_to_cl_ids, "ca13": "cafc", "caDC": "cadc"}
DISTRICT_DOCKET = re.compile(r"[0-9]+:[0-9]{2}-[a-z]{2,4}-[0-9]+", re.IGNORECASE)
TENTH_CIRCUIT_PADDED_DOCKET = re.compile(r"(?P<year>[0-9]{2})-0+(?P<serial>[1-9][0-9]{0,4})")
TENTH_CIRCUIT_DOCKET = re.compile(r"(?P<year>[0-9]{2})-0?(?P<serial>[1-9][0-9]{3})")
NEBRASKA_BANKRUPTCY_DOCKET = re.compile(
    r"[48]:(?P<year>[0-9]{2})-(?:bk|ap)-(?P<serial>[0-9]{5})"
)
JPML_PACKAGE_DOCKET = re.compile(r"[0-9]+:[0-9]{2}-F-0*(?P<mdl>[1-9][0-9]*)", re.IGNORECASE)
JPML_PDF_URL = re.compile(
    r"https://www\.jpml\.uscourts\.gov/sites/jpml/files/MDL-(?P<mdl>[1-9][0-9]*)-"
    r"(?:[A-Za-z0-9_.-]|%20)+\.pdf"
)
DIGEST_256 = re.compile(r"[a-f0-9]{64}")
DIGEST_1 = re.compile(r"[a-f0-9]{40}")
OPINION_FIELDS = (
    "pk", "sha1", "download_url", "local_path", "main_version_id",
    "cluster__date_filed", "cluster__docket_id", "cluster__blocked",
)


def unique_by_granule(items):
    by_granule = {item["granule"]: item for item in items}
    if len(by_granule) != len(items):
        raise ValueError("Repeated publisher granule")
    return by_granule


def read_window(manifest_path, reconciliation_path, filing_path):
    manifest_data = manifest_path.read_bytes()
    digest = sha256(manifest_data).hexdigest()
    manifest = json.loads(manifest_data)
    reconciliation = json.loads(reconciliation_path.read_text())
    filing_data = filing_path.read_bytes()
    filings = json.loads(filing_data)
    if reconciliation["source_manifest_sha256"] != digest or filings["source_manifest_sha256"] != digest:
        raise ValueError("Window and filing evidence have different manifest digests")
    offers = unique_by_granule(manifest["opinions"])
    reconciled = unique_by_granule(reconciliation["publications"])
    stamps = unique_by_granule(filings["results"])
    if set(offers) != set(reconciled) or not set(stamps) <= set(offers):
        raise ValueError("Window evidence does not conserve the manifest identities")
    selected = filings["selected"]
    if type(selected) is not int or not len(stamps) <= selected <= len(offers):
        raise ValueError("Filing report selection is inconsistent with the manifest")
    proof_counts = {
        "manifest_publications": len(offers),
        "selected_for_stamp_audit": selected,
        "missing_stamp_result": len(offers) - len(stamps),
    }
    verified = []
    for granule, stamp in stamps.items():
        offer = offers[granule]
        if any(stamp.get(field) != value for field, value in offer.items()):
            raise ValueError(f"Receipt fields differ from the publisher manifest for {granule}")
        if verified_stamp(stamp):
            verified.append(stamp)
    return digest, sha256(filing_data).hexdigest(), reconciled, verified, proof_counts


def matching_dockets(court, docket):
    search = Q(docket_number=docket)
    # A reassigned case can carry the publisher's original number in the native
    # raw field. The native core narrows lookup, but does not prove identity.
    if DISTRICT_DOCKET.fullmatch(docket):
        core = make_docket_number_core(docket)
        if core:
            search |= Q(docket_number_core=core, docket_number_raw=docket)
    if court == "nebraskab" and (number := NEBRASKA_BANKRUPTCY_DOCKET.fullmatch(docket)):
        search |= Q(docket_number=f"{number['year']}-{number['serial']}")
    if court == "ca10" and (number := TENTH_CIRCUIT_PADDED_DOCKET.fullmatch(docket)):
        search |= Q(docket_number=f"{number['year']}-{number['serial']}")
    if court == "jpml" and (package := JPML_PACKAGE_DOCKET.fullmatch(docket)):
        panel_docket = f"MDL No. {package['mdl']}"
        search = Q(docket_number=panel_docket) | Q(docket_number_raw=panel_docket)
    return list(
        Docket.objects.filter(search, court_id=court)
        .only("pk", "court_id", "pacer_case_id", "docket_number_raw", "blocked", "case_name")
        .order_by("pk")[:2]
    )


def tenth_circuit_provider_docket(court, docket_number, *, lock=False):
    if court != "ca10" or not (number := TENTH_CIRCUIT_DOCKET.fullmatch(docket_number)):
        return None
    short = f"{number['year']}-{number['serial']}"
    forms = (short, f"{number['year']}-0{number['serial']}")
    query = Docket.objects.filter(
        Q(docket_number__in=forms) | Q(docket_number_raw__in=forms), court_id=court,
    ).select_related("court").order_by("pk")
    if lock:
        query = query.select_for_update(of=("self",))
    matches = list(query[:2])
    if len(matches) != 1:
        return None
    docket = matches[0]
    if (
        not 0 < docket.pk < NATIVE_ID_FLOOR or docket.source not in Docket.RECAP_SOURCES()
        or docket.docket_number not in forms or docket.docket_number_raw not in forms
        or docket.blocked is not False or docket.date_blocked is not None
        or not (docket.case_name or "").strip()
    ):
        return None
    return docket


def native_document_paths(court, case_number, document, attachment=0):
    bucket = get_bucket_name(court, case_number)
    filename = get_document_filename(court, case_number, document, attachment)
    zero = get_document_filename(court, case_number, 0, 0)
    prefix = r"recap/(?:" + re.escape(bucket) + r"/)?"
    collision = r"(?:_[A-Za-z0-9]+)?\.pdf"
    exact = prefix + re.escape(filename.removesuffix(".pdf")) + collision
    any_document = prefix + re.escape(zero.removesuffix("0.0.pdf")) + r"[0-9]+\.[0-9]+" + collision
    return re.compile(exact), re.compile(any_document)


def verified_stamp(stamp):
    if stamp["status"] == "stamp_verified":
        return stamp.get("attachment_number") is None
    attachment, pages = stamp.get("attachment_number"), stamp.get("attachment_order_pages")
    return (
        stamp["status"] == COURT_ORDER_ATTACHMENT and stamp.get("court") == "ca10"
        and type(attachment) is int and attachment > 0 and type(pages) is int and pages > 0
    )


def validate_stamp(stamp, cache):
    if stamp.get("proof_version") != PROOF_VERSION or not verified_stamp(stamp):
        raise ValueError("Unsupported filing stamp proof")
    number = stamp.get("document_number")
    if type(number) is not int or number <= 0:
        raise ValueError("Invalid PACER document number")
    court = stamp["court"]
    package = stamp["package"]
    granule = stamp["granule"]
    prefix = f"USCOURTS-{court}-"
    if stamp.get("publisher") == "jpml-panel":
        file = JPML_PDF_URL.fullmatch(stamp["pdf"])
        if (
            court != "jpml" or not file or package != f"JPML-{file['mdl']}"
            or granule != f"{package}-{number}" or stamp["docket_number"] != f"MDL No. {file['mdl']}"
        ):
            raise ValueError("Receipt has an inconsistent panel publication identity")
    elif not (
        re.fullmatch(r"[A-Za-z0-9]+", court)
        and re.fullmatch(re.escape(prefix) + r"[A-Za-z0-9_.-]+", package)
        and re.fullmatch(re.escape(package) + r"-[0-9]+", granule)
        and stamp["pdf"] == f"{GOVINFO}/content/pkg/{package}/pdf/{granule}.pdf"
        and stamp["docket_number"] == package[len(prefix):].replace("_", ":")
    ):
        raise ValueError("Receipt has an inconsistent GovInfo publication identity")
    filename = stamp.get("pdf_file", "")
    if not filename.endswith(".pdf") or not DIGEST_256.fullmatch(filename.removesuffix(".pdf")):
        raise ValueError("Receipt has an invalid cache filename")
    revision = datetime.fromisoformat(stamp["package_modified_at"])
    if revision.utcoffset() is None:
        raise ValueError("Receipt package revision lacks a timezone")
    revision = revision.astimezone(timezone.utc).isoformat()
    key = sha256(f"{granule}\n{revision}".encode()).hexdigest()
    if filename != f"{key}.pdf":
        raise ValueError("Receipt filename does not match the publisher revision")
    path = cache / filename
    if path.is_symlink():
        raise ValueError("Receipt PDF must be stored in the proof cache")
    with path.open("rb") as source:
        pdf = source.read(PDF_LIMIT + 1)
    if not (
        len(pdf) <= PDF_LIMIT and pdf.startswith(b"%PDF-")
        and DIGEST_1.fullmatch(stamp.get("sha1", "")) and sha1(pdf).hexdigest() == stamp["sha1"]
        and sha256(pdf).hexdigest() == stamp.get("sha256")
    ):
        raise ValueError("Receipt PDF bytes disagree with the filing proof")


def exact_current_district_holding(stamp, court):
    """Recognize a verified public PDF without choosing a docket for import."""
    rows = list(
        Opinion.objects.filter(download_url=stamp["pdf"], main_version__isnull=True)
        .select_related("cluster__docket")
        .only(
            "pk", "sha1", "plain_text", "cluster__blocked", "cluster__date_blocked",
            "cluster__date_filed", "cluster__docket__court_id",
            "cluster__docket__docket_number", "cluster__docket__docket_number_raw",
            "cluster__docket__pacer_case_id", "cluster__docket__blocked",
            "cluster__docket__date_blocked",
        ).order_by("pk")[:2]
    )
    if len(rows) != 1:
        return None
    opinion = rows[0]
    cluster = opinion.cluster
    docket = cluster.docket
    if (
        opinion.sha1 != stamp["sha1"] or not (opinion.plain_text or "").strip()
        or cluster.blocked or cluster.date_blocked is not None
        or cluster.date_filed != date.fromisoformat(stamp["filed_date"])
        or docket.court_id != court or docket.blocked or docket.date_blocked is not None
        or stamp["docket_number"] not in (docket.docket_number, docket.docket_number_raw)
        or not docket.pacer_case_id
    ):
        return None
    family = Docket.objects.filter(court_id=court, pacer_case_id=docket.pacer_case_id)
    if family.filter(Q(blocked=True) | Q(date_blocked__isnull=False)).exists():
        return None
    return {"status": "already_held_by_source_or_bytes", "opinion_ids": [opinion.pk]}


def resolve_filing(stamp, court, repeated):
    if not court:
        return {"status": "court_needs_resolution"}
    dockets = matching_dockets(court, stamp["docket_number"])
    if len(dockets) != 1:
        if dockets and DISTRICT_DOCKET.fullmatch(stamp["docket_number"]):
            holding = exact_current_district_holding(stamp, court)
            if holding is not None:
                return holding
        return {"status": "docket_identity_unresolved"}
    docket = dockets[0]
    if docket.blocked or not docket.docket_number_raw or not docket.case_name:
        return {"status": "docket_restricted_or_incomplete"}
    if docket.pacer_case_id:
        docket_family = Docket.objects.filter(court_id=court, pacer_case_id=docket.pacer_case_id)
        if docket_family.filter(blocked=True).exists():
            return {"status": "docket_restricted_or_incomplete"}
        family_ids = list(docket_family.values_list("id", flat=True))
    else:
        bound = tenth_circuit_provider_docket(court, stamp["docket_number"])
        if not bound or bound.pk != docket.pk:
            return {"status": "docket_restricted_or_incomplete"}
        family_ids = [docket.pk]
    filed = date.fromisoformat(stamp["filed_date"])
    direct = list(
        Opinion.objects.filter(Q(download_url=stamp["pdf"]) | Q(sha1=stamp["sha1"]))
        .select_related("cluster").only(*OPINION_FIELDS, "cluster__date_blocked")
    )
    if direct:
        if all(
            row.main_version_id is None and not row.cluster.blocked and row.cluster.docket_id in family_ids
            and row.cluster.date_filed == filed and row.sha1 == stamp["sha1"]
            for row in direct
        ):
            # GovInfo can reassign a granule URL to a different filing on the
            # same docket and date. Only the current PDF digest proves a holding.
            return {"status": "already_held_by_source_or_bytes", "opinion_ids": [row.pk for row in direct]}
        if len(direct) == 1:
            row = direct[0]
            if (
                row.cluster.blocked and row.cluster.date_blocked is not None
                and row.main_version_id is None and row.cluster.docket_id in family_ids
                and row.cluster.date_filed == filed
                and row.download_url == stamp["pdf"] and row.sha1 == stamp["sha1"]
                and (row.plain_text or "").strip()
            ):
                # Preserve index privacy and exclude this receipt from write witnesses.
                return {"status": "already_held_index_private", "opinion_ids": [row.pk]}
        return {"status": "source_or_digest_identity_conflict"}
    if repeated:
        return {"status": "multiple_publisher_granules_for_filing"}
    related = (
        Opinion.objects.filter(cluster__docket_id__in=family_ids, main_version__isnull=True)
        .select_related("cluster").only(*OPINION_FIELDS)
    )
    if not docket.pacer_case_id:
        if related.filter(cluster__date_filed=filed).exists():
            return {"status": "same_day_opinion_identity_unresolved"}
        return intake_receipt(stamp, court, docket, "ready_for_native_import")
    exact_path, other_path = native_document_paths(
        court, docket.pacer_case_id, stamp["document_number"], stamp.get("attachment_number", 0),
    )
    providers = [row for row in related if exact_path.fullmatch(row.local_path.name or "")]
    if providers:
        if len(providers) == 1 and providers[0].cluster.date_filed == filed and not providers[0].cluster.blocked:
            return {"status": "already_held_by_pacer_document", "opinion_ids": [providers[0].pk]}
        return {"status": "provider_document_needs_review"}
    if any(not other_path.fullmatch(row.local_path.name or "") for row in related.filter(cluster__date_filed=filed)):
        return intake_receipt(stamp, court, docket, "same_day_opinion_identity_unresolved")
    return intake_receipt(stamp, court, docket, "ready_for_native_import")


def intake_receipt(stamp, court, docket, status):
    return {
        "status": status,
        "pdf_file": stamp["pdf_file"],
        "sha256": stamp["sha256"],
        "receipt": {
            "docket_id": docket.pk,
            "court_id": court,
            "pacer_case_id": docket.pacer_case_id or None,
            "date_filed": date.fromisoformat(stamp["filed_date"]).isoformat(),
            "document_number": stamp["document_number"],
            **({"attachment_number": stamp["attachment_number"]} if stamp.get("attachment_number") else {}),
            "published_pdf_url": stamp["pdf"],
            "sha1": stamp["sha1"],
        },
    }


def qualify_same_day_filings(groups):
    # The importer also uses this module's publisher validation functions.
    from cl.scrapers.management.commands.cl_import_verified_govinfo import (
        BATCH_LIMIT,
        Filing,
        disposition,
    )

    for (court, docket_number, filed), group in groups.items():
        if not any(r["status"] == "same_day_opinion_identity_unresolved" for _, r in group):
            continue
        witnesses = [
            (stamp, result) for stamp, result in group
            if result["status"] == "already_held_by_source_or_bytes" and len(result["opinion_ids"]) == 1
        ]
        if not witnesses or len(witnesses) >= BATCH_LIMIT:
            continue
        dockets = matching_dockets(court, docket_number)
        if len(dockets) != 1:
            continue
        docket = dockets[0]
        if not re.fullmatch(r"[0-9]+", docket.pacer_case_id or ""):
            continue
        day = date.fromisoformat(filed)
        known = set()
        bindings = {}
        for stamp, result in witnesses:
            proof = intake_receipt(stamp, court, docket, "official_existing_batch_witness")
            filing = Filing(**{**proof["receipt"], "date_filed": day})
            matched, incumbent, status = disposition(filing)
            if status == "official_existing" and incumbent.pk == result["opinion_ids"][0]:
                if matched.pk != docket.pk or incumbent.pk in known:
                    break
                known.add(incumbent.pk)
                bindings[stamp["granule"]] = (proof, result)
        else:
            if not known:
                continue
            admitted = False
            for stamp, result in group:
                if result["status"] != "same_day_opinion_identity_unresolved":
                    continue
                proof = intake_receipt(stamp, court, docket, "ready_for_native_import")
                filing = Filing(**{**proof["receipt"], "date_filed": day})
                matched, _, status = disposition(filing, known_opinions=known)
                if status == "ready" and matched.pk == docket.pk:
                    result.update(proof, required_siblings=sorted(bindings))
                    admitted = True
            if admitted:
                for proof, result in bindings.values():
                    result.update(proof)


def prepare(manifest, reconciliation, filing_report, cache):
    digest, report_digest, candidates, stamps, proof_counts = read_window(manifest, reconciliation, filing_report)

    def key(stamp):
        return (
            stamp["court"], stamp["docket_number"], stamp["filed_date"], stamp["document_number"],
            stamp.get("attachment_number", 0),
        )

    frequency = Counter(map(key, stamps))
    output = []
    groups = defaultdict(list)
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        cursor.execute("SET LOCAL statement_timeout = '12s'")
        cursor.execute("SET LOCAL max_parallel_workers_per_gather = 0")
        for stamp in stamps:
            granule = stamp["granule"]
            try:
                validate_stamp(stamp, cache)
            except (ValueError, OSError) as error:
                result = {"status": "invalid_filing_proof", "detail": str(error)}
            else:
                candidate = candidates[granule]
                source_court = stamp["court"]
                if (
                    candidate["court"] is not None
                    and candidate["court"] != COURT_ALIASES.get(source_court, source_court)
                ) or any(candidate[field] != stamp[field] for field in ("docket_number", "filed_date")):
                    result = {"status": "reconciliation_identity_conflict"}
                else:
                    repeated = frequency[key(stamp)] > 1
                    result = resolve_filing(stamp, candidate["court"], repeated)
                    if not repeated and result["status"] in {
                        "already_held_by_source_or_bytes", "same_day_opinion_identity_unresolved",
                    }:
                        scope = candidate["court"], stamp["docket_number"], stamp["filed_date"]
                        groups[scope].append((stamp, result))
            result["granule"] = granule
            output.append(result)
        qualify_same_day_filings(groups)

    def receipt_key(entry):
        receipt = entry["receipt"]
        return (
            receipt["court_id"], receipt["pacer_case_id"] or receipt["docket_id"],
            receipt["document_number"], receipt.get("attachment_number", 0),
        )

    ready = Counter(receipt_key(row) for row in output if "receipt" in row)
    for row in output:
        if "receipt" in row and ready[receipt_key(row)] > 1:
            granule = row["granule"]
            row.clear()
            row.update(granule=granule, status="multiple_publisher_granules_for_filing")
    return {
        "source_manifest_sha256": digest,
        "stamp_report_sha256": report_digest,
        **proof_counts,
        "compared": len(output),
        "counts": Counter(row["status"] for row in output),
        "results": output,
    }


class Command(BaseCommand):
    help = __doc__

    def add_arguments(self, parser):
        parser.add_argument("--manifest", required=True, type=Path)
        parser.add_argument("--reconciliation", required=True, type=Path)
        parser.add_argument("--filing-report", required=True, type=Path)
        parser.add_argument("--proof-cache", required=True, type=Path)
        parser.add_argument("--output", required=True, type=Path)

    def handle(self, *args, **options):
        try:
            report = prepare(
                options["manifest"], options["reconciliation"], options["filing_report"], options["proof_cache"]
            )
        except (KeyError, ValueError, OSError) as error:
            raise CommandError(str(error)) from error
        destination = options["output"]
        with NamedTemporaryFile(mode="w", dir=destination.parent, delete=False, encoding="utf-8") as handle:
            temporary = Path(handle.name)
            try:
                json.dump(report, handle, indent=2, sort_keys=True)
                handle.write("\n")
                handle.flush()
                temporary.replace(destination)
            finally:
                temporary.unlink(missing_ok=True)
