"""Apply a bounded batch of independently verified public court filings."""

import json
import re
from dataclasses import dataclass
from datetime import date
from hashlib import sha1, sha256
from pathlib import Path
from urllib.parse import unquote

from celery import current_app
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.db.models import Q

from cl.scrapers.management.commands.cl_prepare_govinfo_filings import (
    COURT_ALIASES,
    DIGEST_1,
    DIGEST_256,
    GOVINFO,
    JPML_PDF_URL,
    NATIVE_ID_FLOOR,
    PDF_LIMIT,
    TENTH_CIRCUIT_DOCKET,
    native_document_paths,
    tenth_circuit_provider_docket,
)
from cl.scrapers.management.commands.cl_scrape_opinions import (
    Command as ScrapeOpinionCommand,
    make_objects,
    save_everything,
)
from cl.search.cluster_sources import ClusterSources
from cl.search.models import Docket, Opinion

STANDARD_BATCH_LIMIT = 6
BATCH_LIMIT = 24
BATCH_PDF_LIMIT = STANDARD_BATCH_LIMIT * PDF_LIMIT
PDF_URL = re.compile(
    re.escape(GOVINFO) + r"/content/pkg/"
    r"(?P<package>USCOURTS-(?P<court>[A-Za-z0-9]+)-[A-Za-z0-9_.-]+)/"
    r"pdf/(?P=package)-[0-9]+\.pdf"
)
FLMD_PDF_URL = re.compile(
    r"https://ecf\.flmd\.uscourts\.gov/cgi-bin/show_public_doc\?"
    r"(?P<year>[0-9]{4})-(?P<serial>[0-9]{5})-"
    r"(?P<document>[1-9][0-9]*)(?:-(?P<attachment>[1-9][0-9]*))?"
    r"-(?P<office>[0-9]+)-(?P<kind>[a-z]+)"
)
NEVADA_FILED_PDF_URL = re.compile(
    r"https://storage\.courtlistener\.com/recap/"
    r"gov\.uscourts\.nvd\.(?P<pacer_case>[1-9][0-9]*)/"
    r"gov\.uscourts\.nvd\.(?P=pacer_case)\.(?P<document>[1-9][0-9]*)\.0\.pdf"
)
TRANSFER_PROOF_FIELDS = {
    "published_transfer_source_url",
    "published_transfer_pdf_sha256",
    "published_case_name",
}
WVSD_PDF_BASE = "https://www.wvsd.uscourts.gov/sites/wvsd/files/opinions/"
WVSD_PDF_NAME = re.compile(
    r"(?:[A-Za-z0-9_.,()'~!-]|%[a-fA-F0-9]{2})+(?i:\.pdf)",
)
DIRECT_DOCKET_NUMBER = re.compile(
    r"(?P<office>[0-9]+):(?P<year>[0-9]{2})-(?P<kind>[a-z]+)-"
    r"(?P<serial>[0-9]{1,5})(?:-[A-Za-z0-9_-]+)?",
    flags=re.IGNORECASE,
)
FLMD_CAPTION_CASE = re.compile(
    r"(?:^[ \t]*|[ \t]{2,})Case[ \t]+No\.?[ \t]*:?[ \t]*"
    r"([0-9]+:[0-9]{2}-(?:cv|cr)-[0-9]{1,5}(?:-[A-Za-z0-9_-]+)?)[ \t]*\r?$",
    flags=re.IGNORECASE | re.MULTILINE,
)
FLMD_ORDER_HEADING = re.compile(
    r"^[ \t]*(?:(?:MEMORANDUM[ \t]+)?OPINION[ \t]+AND[ \t]+)?ORDER\b",
    flags=re.IGNORECASE | re.MULTILINE,
)


@dataclass(frozen=True)
class Filing:
    docket_id: int
    court_id: str
    pacer_case_id: str | None
    date_filed: date
    document_number: int
    published_pdf_url: str
    sha1: str
    existing_opinion_id: int | None = None
    attachment_number: int = 0
    published_docket_number: str | None = None
    published_defendant_number: int | None = None
    published_transfer_source_url: str | None = None
    published_transfer_pdf_sha256: str | None = None
    published_case_name: str | None = None
    original_sha256: str | None = None

    @property
    def identity(self):
        return self.court_id, self.pacer_case_id or self.docket_id, self.document_number, self.attachment_number


def wvsd_pdf_url(url):
    if not url.startswith(WVSD_PDF_BASE) or len(url) > 2048:
        return False
    name = url.removeprefix(WVSD_PDF_BASE)
    if not WVSD_PDF_NAME.fullmatch(name):
        return False
    try:
        decoded = unquote(name, errors="strict")
    except UnicodeDecodeError:
        return False
    return re.search(r"[/\\%?#\x00-\x1f\x7f]", decoded) is None


def valid_transfer_proof(receipt, filed):
    if filed is None:
        return not TRANSFER_PROOF_FIELDS.intersection(receipt)
    source = FLMD_PDF_URL.fullmatch(receipt.get("published_transfer_source_url") or "")
    name = receipt.get("published_case_name")
    return (
        source is not None
        and source["kind"] == "cv"
        and source["attachment"] is None
        and "-cv-" in (receipt.get("published_docket_number") or "")
        and "published_defendant_number" not in receipt
        and DIGEST_256.fullmatch(receipt.get("published_transfer_pdf_sha256") or "")
        and filed["pacer_case"] == receipt["pacer_case_id"]
        and int(filed["document"]) == receipt["document_number"]
        and isinstance(name, str)
        and 0 < len(name) <= 255
        and name.isprintable()
        and name == " ".join(name.split())
        and "<" not in name
        and ">" not in name
        and re.fullmatch(r".+ v\. .+", name, re.IGNORECASE)
    )


def load_batch(batch):
    rows = json.loads(batch.read_text(encoding="utf-8"))
    if not isinstance(rows, list) or not 1 <= len(rows) <= BATCH_LIMIT:
        raise ValueError(f"Expected a batch of 1 to {BATCH_LIMIT} verified filings")
    filings = []
    pdf_bytes = 0
    for row in rows:
        receipt = row["receipt"]
        url = receipt["published_pdf_url"]
        match = PDF_URL.fullmatch(url)
        source_court = COURT_ALIASES.get(match["court"], match["court"]) if match else None
        if JPML_PDF_URL.fullmatch(url):
            source_court = "jpml"
        florida = FLMD_PDF_URL.fullmatch(url)
        if florida:
            source_court = "flmd"
        transfer = NEVADA_FILED_PDF_URL.fullmatch(url)
        if transfer:
            source_court = "nvd"
        west_virginia = wvsd_pdf_url(url)
        if west_virginia:
            source_court = "wvsd"
        docket = receipt["docket_id"]
        document = receipt["document_number"]
        attachment = receipt.get("attachment_number", 0)
        pacer_case_id = receipt["pacer_case_id"]
        tenth_circuit_docket = (
            match and source_court == "ca10"
            and TENTH_CIRCUIT_DOCKET.fullmatch(match["package"].removeprefix("USCOURTS-ca10-"))
        )
        docket_binding = pacer_case_id is None and tenth_circuit_docket
        digest = row["sha256"]
        existing = row.get("existing_opinion_id")
        if (
            type(docket) is not int or docket < 1
            or type(document) is not int or document < 1
            or florida and (
                document != int(florida["document"])
                or attachment != int(florida["attachment"] or 0)
            )
            or "attachment_number" in receipt and (
                not (tenth_circuit_docket or florida) or type(attachment) is not int or attachment < 1
            )
            or not (docket_binding or isinstance(pacer_case_id, str) and re.fullmatch(r"[0-9]+", pacer_case_id))
            or source_court is None or source_court != receipt["court_id"]
            or not valid_published_docket(receipt, west_virginia or transfer)
            or not valid_transfer_proof(receipt, transfer)
            or not DIGEST_1.fullmatch(receipt["sha1"])
            or not DIGEST_256.fullmatch(digest)
            or existing is not None and (type(existing) is not int or existing < NATIVE_ID_FLOOR)
        ):
            raise ValueError("Filing receipt has an inconsistent public court identity")
        filing = Filing(
            **{**receipt, "date_filed": date.fromisoformat(receipt["date_filed"])},
            existing_opinion_id=existing,
            original_sha256=digest,
        )
        suffix = f"-{attachment}" if attachment else ""
        path = batch.parent / f"govinfo-{docket}-{document}{suffix}.pdf"
        if path.is_symlink() or not path.is_file():
            raise ValueError("Filing PDF must be a regular staged file")
        remaining = BATCH_PDF_LIMIT - pdf_bytes
        with path.open("rb") as handle:
            pdf = handle.read(min(PDF_LIMIT, remaining) + 1)
        pdf_bytes += len(pdf)
        if pdf_bytes > BATCH_PDF_LIMIT:
            raise ValueError("Verified filing batch exceeds its aggregate PDF byte limit")
        if not (
            len(pdf) <= PDF_LIMIT and pdf.startswith(b"%PDF-")
            and sha1(pdf).hexdigest() == filing.sha1 and sha256(pdf).hexdigest() == digest
        ):
            raise ValueError(f"Official PDF failed receipt verification for {filing.identity}")
        filings.append((filing, pdf))
    if len(filings) > STANDARD_BATCH_LIMIT:
        case_days = {(filing.docket_id, *filing.identity[:2], filing.date_filed) for filing, _ in filings}
        if len(case_days) != 1:
            raise ValueError("An expanded filing batch must contain only one docket and filing date")
    for key in ("identity", "published_pdf_url", "sha1"):
        if len({getattr(filing, key) for filing, _ in filings}) != len(filings):
            raise ValueError(f"Batch repeats a filing {key}")
    return filings


def check_identity_sequence():
    with connection.cursor() as cursor:
        cursor.execute(
            """SELECT count(*) FROM pg_sequences
            WHERE schemaname = 'public' AND increment_by = -1
            AND min_value = %s AND max_value = 2147483647 AND NOT cycle
            AND sequencename IN ('search_opinioncluster_id_seq', 'search_opinion_id_seq')""",
            [NATIVE_ID_FLOOR],
        )
        if cursor.fetchone()[0] != 2:
            raise ValueError("The native opinion and cluster identity ranges are not configured")


def valid_published_docket(receipt, required):
    if not required:
        return not {"published_docket_number", "published_defendant_number"}.intersection(receipt)
    value = receipt.get("published_docket_number")
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]+:[0-9]{2}-(?:cv|cr)-[0-9]{5}", value):
        return False
    if "published_defendant_number" not in receipt:
        return True
    defendant = receipt["published_defendant_number"]
    return "-cr-" in value and type(defendant) is int and 1 <= defendant <= 32767


def docket_identity(value):
    number = DIRECT_DOCKET_NUMBER.fullmatch((value or "").strip())
    if number:
        return number["office"], number["year"], number["kind"].lower(), int(number["serial"])
    return None


def matches_native_docket(docket, identity):
    return identity is not None and all(
        docket_identity(value) == identity
        for value in (docket.docket_number, docket.docket_number_raw)
    )


def matches_flmd_docket(docket, source, filed):
    """Bind the assigned docket number and preserve the original opening date."""
    expected = (source["office"], source["year"][-2:], source["kind"], int(source["serial"]))
    assigned_year = int(source["year"])
    if not matches_native_docket(docket, expected) or assigned_year > filed.year:
        return False
    if docket.date_filed is not None:
        # A transfer can retain the earlier opening date under a new number.
        return docket.date_filed.year <= assigned_year and docket.date_filed <= filed
    return True


def verified_flmd_companion(filing, opinion, docket):
    """Allow a different public filing only when the Court caption binds both dockets."""
    source = FLMD_PDF_URL.fullmatch(opinion.download_url or "")
    if (
        not source
        or not filing.original_sha256
        or opinion.cluster.source != ClusterSources.DIRECT_COURT_INPUT
        or opinion.main_version_id is not None
        or opinion.pk < NATIVE_ID_FLOOR
        or opinion.cluster.date_filed != filing.date_filed
        or opinion.cluster.blocked is not False
        or opinion.cluster.date_blocked is not None
        or opinion.cluster.docket_id == docket.pk
        or not opinion.local_path.name
    ):
        return False
    companion = opinion.cluster.docket
    if (
        companion.court_id != "flmd"
        or companion.blocked is not False
        or companion.date_blocked is not None
        or not re.fullmatch(r"[0-9]+", companion.pacer_case_id or "")
        or companion.pacer_case_id == docket.pacer_case_id
        or not matches_flmd_docket(companion, source, filing.date_filed)
    ):
        return False
    text = (opinion.plain_text or "")[:3000]
    heading = FLMD_ORDER_HEADING.search(text)
    if heading is None:
        return False
    caption = text[:heading.start()]
    docket_numbers = {docket_identity(number) for number in FLMD_CAPTION_CASE.findall(caption)}
    expected = {docket_identity(docket.docket_number), docket_identity(companion.docket_number)}
    return (
        len(expected) == 2
        and expected <= docket_numbers
        and "MIDDLE DISTRICT OF FLORIDA" in caption.upper()
        and ScrapeOpinionCommand.stored_archive_digest_matches(
            opinion.local_path.name, filing.sha1, limit=PDF_LIMIT,
            sha256_digest=filing.original_sha256,
        )
    )


def wvsd_defendant_dockets(docket, identity, defendant, *, lock):
    dockets = Docket.objects.filter(
        court_id="wvsd", docket_number_core=docket.docket_number_core,
    ).order_by("pk")
    if lock:
        dockets = dockets.select_for_update(of=("self",))
    siblings = [
        row for row in dockets
        if identity in (docket_identity(row.docket_number), docket_identity(row.docket_number_raw))
    ]
    matching = [row for row in siblings if row.federal_defendant_number == defendant]
    if len(matching) != 1 or matching[0].pk != docket.pk:
        return None
    return {row.pk for row in siblings}


def disposition(filing, *, lock=False, known_opinions=()):
    pacer_case_id = filing.pacer_case_id
    anchored = None
    if pacer_case_id is None:
        match = PDF_URL.fullmatch(filing.published_pdf_url)
        number = match["package"].removeprefix("USCOURTS-ca10-") if match else ""
        anchored = tenth_circuit_provider_docket(filing.court_id, number, lock=lock)
        if not anchored or anchored.pk != filing.docket_id:
            return None, None, "docket_identity_unavailable"
        pacer_case_id = anchored.pacer_case_id
        if pacer_case_id and not re.fullmatch(r"[0-9]+", pacer_case_id):
            return None, None, "docket_identity_unavailable"
    if pacer_case_id:
        dockets = Docket.objects.filter(
            court_id=filing.court_id, pacer_case_id=pacer_case_id,
        ).select_related("court").order_by("pk")
        if lock:
            dockets = dockets.select_for_update(of=("self",))
        family = {docket.pk: docket for docket in dockets}
    elif anchored is not None:
        family = {anchored.pk: anchored}
    else:
        return None, None, "docket_identity_unavailable"
    docket = family.get(filing.docket_id)
    if docket is None or not docket.docket_number_raw or not (
        (docket.case_name or "").strip() or filing.published_case_name
    ):
        return None, None, "docket_identity_unavailable"
    if panel := JPML_PDF_URL.fullmatch(filing.published_pdf_url):
        if f"MDL No. {panel['mdl']}" not in (docket.docket_number, docket.docket_number_raw):
            return None, None, "docket_identity_unavailable"
    if any(member.blocked for member in family.values()):
        return None, None, "docket_policy_hold"
    florida = FLMD_PDF_URL.fullmatch(filing.published_pdf_url)
    transfer = NEVADA_FILED_PDF_URL.fullmatch(filing.published_pdf_url)
    west_virginia = filing.published_docket_number if wvsd_pdf_url(filing.published_pdf_url) else None
    direct_court = florida or west_virginia or transfer
    if direct_court:
        if docket.blocked is not False or docket.date_blocked is not None:
            return None, None, "docket_policy_hold"
        if len(family) != 1:
            return None, None, "docket_identity_unavailable"
    if florida and not matches_flmd_docket(docket, florida, filing.date_filed):
        return None, None, "docket_identity_unavailable"
    if transfer and (
        not matches_native_docket(docket, docket_identity(filing.published_docket_number))
        or docket.date_filed is not None and docket.date_filed > filing.date_filed
    ):
        return None, None, "docket_identity_unavailable"
    holding_docket_ids = set(family)
    if west_virginia:
        identity = docket_identity(west_virginia)
        if not matches_native_docket(docket, identity) or (
            docket.date_filed is not None and docket.date_filed > filing.date_filed
        ):
            return None, None, "docket_identity_unavailable"
        if filing.published_defendant_number is not None:
            holding_docket_ids = wvsd_defendant_dockets(
                docket, identity, filing.published_defendant_number, lock=lock,
            )
            if holding_docket_ids is None:
                return None, None, "docket_identity_unavailable"

    exact_path = other_document_path = None
    if pacer_case_id:
        exact_path, other_document_path = native_document_paths(
            filing.court_id, pacer_case_id, filing.document_number, filing.attachment_number,
        )
    public_url = filing.published_transfer_source_url or filing.published_pdf_url
    direct = Q(download_url=filing.published_pdf_url) | Q(sha1=filing.sha1)
    if transfer:
        direct |= Q(download_url=filing.published_transfer_source_url)
    opinions = Opinion.objects.select_related("cluster")
    if lock:
        opinions = opinions.select_for_update(of=("self",)).order_by("pk")
    holdings = {opinion.pk: opinion for opinion in opinions.filter(direct)}
    for opinion in opinions.filter(cluster__docket_id__in=holding_docket_ids, main_version__isnull=True):
        holdings.setdefault(opinion.pk, opinion)
    official = []
    provider = []
    unknown_same_day = False
    for opinion in holdings.values():
        public_primary = (
            opinion.cluster.docket_id in family and not opinion.cluster.blocked
            and opinion.main_version_id is None
            and opinion.cluster.date_filed == filing.date_filed
            and (
                not direct_court or opinion.cluster.blocked is False
                and opinion.cluster.date_blocked is None
            )
        )
        url_matches = opinion.download_url == public_url
        same_bytes = opinion.sha1 == filing.sha1
        path = opinion.local_path.name or ""
        path_matches = exact_path and exact_path.fullmatch(path)
        if (
            public_primary and opinion.pk < NATIVE_ID_FLOOR
            and (path_matches or (not path and same_bytes))
        ):
            provider.append(opinion)
        elif (
            public_primary and url_matches and same_bytes
            and opinion.pk >= NATIVE_ID_FLOOR
            and opinion.cluster.source == ClusterSources.DIRECT_COURT_INPUT
        ):
            official.append(opinion)
        elif florida and same_bytes and not url_matches and verified_flmd_companion(
            filing, opinion, docket,
        ):
            # A shared decision has its own official filing on each caption docket.
            continue
        elif url_matches or same_bytes or path_matches or (
            transfer and opinion.download_url == filing.published_pdf_url
        ):
            return None, None, "existing_source_conflict"
        elif (
            opinion.cluster.date_filed == filing.date_filed
            and (opinion.cluster.docket_id not in family or not (other_document_path and other_document_path.fullmatch(path)))
            and opinion.pk not in known_opinions
        ):
            unknown_same_day = True

    if len(provider) > 1 or len(official) > 1:
        return None, None, "multiple_existing_opinions"
    if provider:
        return docket, provider[0], "provider_existing"
    if official:
        return docket, official[0], "official_existing"
    if unknown_same_day:
        return None, None, "unidentified_same_day_opinion"
    return docket, None, "ready"


def save_filing(filing, docket, pdf):
    has_native_caption = bool((docket.case_name or "").strip())
    public_url = filing.published_transfer_source_url or filing.published_pdf_url
    item = {
        "case_names": docket.case_name if has_native_caption else filing.published_case_name,
        "case_name_shorts": docket.case_name_short if has_native_caption else "",
        "docket_numbers": docket.docket_number,
        "case_dates": filing.date_filed,
        "date_filed_is_approximate": False,
        "precedential_statuses": "Unknown",
        "blocked_statuses": docket.blocked,
        "cluster_source": ClusterSources.DIRECT_COURT_INPUT,
    }
    docket, opinions, cluster, citations, info = make_objects(
        item,
        docket.court,
        [({"download_urls": public_url, "types": Opinion.TRIAL_COURT}, pdf, filing.sha1)],
        resolved_docket=docket,
        qualified_archive_storage=True,
        qualified_archive_max_bytes=PDF_LIMIT,
    )
    opinion = opinions[0]
    try:
        save_everything({
            "docket": docket, "cluster": cluster, "opinions": opinions,
            "citations": citations, "originating_court_information": info,
        })
        if min(opinion.pk, cluster.pk) < NATIVE_ID_FLOOR:
            raise ValueError("The new filing was allocated outside the native identity range")
    except Exception:
        opinion.local_path.delete(save=False)
        raise
    return opinion


class Command(BaseCommand):
    help = __doc__

    def add_arguments(self, parser):
        parser.add_argument("--batch", required=True, type=Path)
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        try:
            filings = load_batch(options["batch"])
            applying = options["apply"]
            with transaction.atomic(), connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                cursor.execute("SET LOCAL statement_timeout = '20s'")
                cursor.execute("SET LOCAL max_parallel_workers_per_gather = 0")
                check_identity_sequence()
                plans = [disposition(filing)[2] for filing, _ in filings]
            self.stdout.write(json.dumps({"event": "preflight", "applying": applying, "plans": plans}))
            self.stdout.flush()
            if applying:
                self.apply_batch(filings)
        except (KeyError, TypeError, ValueError, OSError) as error:
            raise CommandError(str(error)) from error

    def apply_batch(self, filings):
        known_opinions = set()
        held_case_days = set()
        for filing, pdf in filings:
            case_day = (filing.docket_id, *filing.identity[:2], filing.date_filed)
            with transaction.atomic(), connection.cursor() as cursor:
                cursor.execute("SET LOCAL statement_timeout = '20s'")
                cursor.execute("SET LOCAL max_parallel_workers_per_gather = 0")
                docket, opinion, status = disposition(filing, lock=True, known_opinions=known_opinions)
                # Historical proof may corroborate a held row only. A matching
                # publisher URL alone is insufficient after an edition changes.
                if filing.existing_opinion_id is not None and (
                    status != "official_existing" or opinion.pk != filing.existing_opinion_id
                ):
                    held_case_days.add(case_day)
                if case_day in held_case_days:
                    opinion, status = None, "existing_source_conflict"
                elif status == "ready":
                    opinion = save_filing(filing, docket, pdf)
                    status = "created"
                result = {
                    "event": "filing", "status": status,
                    "docket_id": filing.docket_id, "document_number": filing.document_number,
                    "court_id": filing.court_id, "date_filed": filing.date_filed.isoformat(),
                    "published_pdf_url": filing.published_pdf_url,
                }
                if filing.attachment_number:
                    result["attachment_number"] = filing.attachment_number
                if opinion is not None:
                    known_opinions.add(opinion.pk)
                    result.update(opinion_id=opinion.pk, cluster_id=opinion.cluster_id)
                    if (
                        filing.existing_opinion_id is None and status in {"created", "official_existing"}
                        and not opinion.plain_text.strip()
                    ):
                        transaction.on_commit(lambda pk=opinion.pk: current_app.send_task(
                            "cl.scrapers.tasks.extract_opinion_content",
                            kwargs={
                                "pk": pk,
                                "ocr_available": True,
                                "extract_metadata": False,
                                "assess_pdf_text_density": True,
                            },
                        ))
            self.stdout.write(json.dumps(result))
            self.stdout.flush()
