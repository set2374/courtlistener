"""Apply hash-qualified Maryland Tax Court decisions through native intake."""

import asyncio
import json
import re
from collections import defaultdict
from collections.abc import Callable
from datetime import date
from hashlib import sha1, sha256
from pathlib import Path
from typing import NamedTuple
from urllib.parse import unquote, urlsplit

from django.core.management.base import BaseCommand, CommandError
from django.core.files.storage import default_storage
from django.db import connection, transaction
from juriscraper.OpinionSiteLinear import OpinionSiteLinear
from juriscraper.lib.utils import clean_attribute

from cl.scrapers.management.commands.cl_import_verified_ohio_orders import (
    check_docket_sequence,
)
from cl.scrapers.management.commands.cl_scrape_opinions import Command as NativeScraper
from cl.scrapers.utils import get_extension
from cl.search.models import Court, Docket, Opinion, OpinionCluster

HOST = "taxcourt.maryland.gov"
CATALOG = f"https://{HOST}/Decisions.shtml"
DEFAULT_COURT = "mdtc"
REVIEWED_COURTS = (DEFAULT_COURT, "mdcirctctfred")
MAX_ROWS = 192
MAX_PDF = 15 * 1024 * 1024
MAX_BATCH = 64 * 1024 * 1024
DIGEST = re.compile(r"[0-9a-f]{64}")


def official_url(url):
    parts = urlsplit(url)
    path = unquote(parts.path)
    filename = path.removeprefix("/PDF/Decisions/")
    return (
        parts.scheme == "https" and parts.netloc == HOST and not parts.query
        and (not parts.fragment or re.fullmatch(r"page=[1-9][0-9]{0,3}", parts.fragment))
        and filename != path and "/" not in filename and "\\" not in filename
        and filename.casefold().endswith(".pdf") and all(c.isprintable() for c in filename)
    )


class TaxDecisionSource(NamedTuple):
    name: str
    catalogue_url: str
    default_court: str
    reviewed_courts: tuple[str, ...]
    official_url: Callable[[str], bool]
    max_docket_length: int = 200
    original_formats: tuple[str, ...] = ("pdf",)


MARYLAND = TaxDecisionSource(
    "Maryland", CATALOG, DEFAULT_COURT, REVIEWED_COURTS, official_url
)


def load_batch(path, reviewed_courts=False, *, source=MARYLAND):
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 512_000:
        raise ValueError(f"{source.name} native manifest is not a bounded regular file")
    rows = json.loads(path.read_bytes())
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ROWS:
        raise ValueError(f"{source.name} native manifest has an invalid filing count")
    originals = {}
    total = 0
    for row in rows:
        digest = row["sha256"]
        filed = date.fromisoformat(row["date"])
        court_id = row.get("court_id", source.default_court)
        if court_id not in source.reviewed_courts or (
            court_id != source.default_court and not reviewed_courts
        ):
            raise ValueError(f"Unqualified {source.name} issuing court")
        row["court_id"] = court_id
        if (
            not source.official_url(row["url"]) or row["url"] in originals
            or filed.isoformat() != row["date"] or filed > date.today()
            or not 1 <= len(row["docket"]) <= source.max_docket_length
            or not 1 <= len(row["caption"]) <= 500
            or not (row["docket"] + row["caption"]).isprintable() or not DIGEST.fullmatch(digest)
        ):
            raise ValueError(f"Unqualified {source.name} native filing identity")
        original_format = row.get("original_format", "pdf")
        if original_format not in source.original_formats:
            raise ValueError(f"Unsupported {source.name} publishing format")
        original = path.parent / f"{digest}.{original_format}"
        if original.is_symlink() or not original.is_file():
            raise ValueError(f"Missing {source.name} native filing original")
        with original.open("rb") as handle:
            data = handle.read(MAX_PDF + 1)
        total += len(data)
        if (len(data) > MAX_PDF or total > MAX_BATCH
                or sha1(data).hexdigest() != row["sha1"] or sha256(data).hexdigest() != digest):
            raise ValueError(f"{source.name} native filing digest disagrees with qualified original")
        matches_format = (
            data.startswith(b"%PDF-") if original_format == "pdf"
            else get_extension(data) == f".{original_format}"
        )
        if not matches_format:
            raise ValueError(f"{source.name} native filing format disagrees with qualified original")
        originals[row["url"]] = data
    return rows, originals


class StagedOpinions(OpinionSiteLinear):
    checkpoint_published_originals = True
    recheck_all_published_documents = True
    publisher_metadata_authoritative = True
    assess_pdf_text_density = True

    def __init__(self, court_id, rows, originals, *, source=MARYLAND):
        super().__init__()
        self.court_id = f"juriscraper.opinions.united_states.state.{court_id}"
        self.url = source.catalogue_url
        self.status = "Unknown"
        self.downloader_executed = True
        self.cases = [{"url": r["url"], "date": r["date"], "name": r["caption"], "docket": r["docket"]} for r in rows]
        self.originals = originals

    def _get_blocked_statuses(self):
        return [True] * len(self.cases)

    async def download_content(self, download_url, **kwargs):
        return self.originals[download_url]


def check_identity(row):
    matches = list(Opinion.objects.filter(download_url=row["url"]).select_related("cluster__docket")[:2])
    if matches:
        opinion = matches[0]
        cluster = opinion.cluster
        # The native parser cleans the published caption before storing it.
        caption = clean_attribute("case_names", row["caption"])
        if (len(matches) != 1 or cluster.docket.court_id != row["court_id"] or opinion.sha1 != row["sha1"]
                or cluster.docket.docket_number != row["docket"] or cluster.case_name != caption
                or str(cluster.date_filed) != row["date"] or opinion.main_version_id is not None
                or not opinion.local_path or not default_storage.exists(opinion.local_path.name)
                or ("original_format" in row and Path(opinion.local_path.name).suffix.lower() != f".{row['original_format']}")
                or cluster.precedential_status != "Unknown" or not cluster.blocked or not cluster.date_blocked
                or not cluster.docket.blocked or not cluster.docket.date_blocked):
            return "existing_identity_conflict", None
        return "exact_existing_index_private", opinion
    family = list(Docket.objects.filter(court_id=row["court_id"], docket_number=row["docket"])[:2])
    if len(family) > 1 or any(not d.blocked or not d.date_blocked for d in family):
        return "docket_policy_conflict", None
    if family and OpinionCluster.objects.filter(docket=family[0], date_filed=row["date"]).exists():
        return "unidentified_same_day_opinion", None
    return "ready", None


async def ingest(rows, originals, stderr, *, source=MARYLAND):
    by_court = defaultdict(list)
    for row in rows:
        by_court[row["court_id"]].append(row)
    for court_id, group in by_court.items():
        site = StagedOpinions(court_id, group, originals, source=source)
        try:
            await site.parse()
            await NativeScraper().scrape_court(site, ocr_available=True)
        except CommandError as exc:
            # Some rows may already be stored or awaiting extraction.
            stderr.write(str(exc))
        finally:
            await site.request["session"].aclose()


class Command(BaseCommand):
    help = __doc__
    source = MARYLAND

    def add_arguments(self, parser):
        parser.add_argument("--batch", required=True, type=Path)
        parser.add_argument("--apply", action="store_true")
        if len(self.source.reviewed_courts) > 1:
            parser.add_argument("--reviewed-courts", action="store_true")

    def handle(self, *args, **options):
        try:
            rows, originals = load_batch(
                options["batch"], options.get("reviewed_courts", False), source=self.source
            )
            with transaction.atomic(), connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                cursor.execute("SET LOCAL statement_timeout = '25s'")
                check_docket_sequence()
                courts = {row["court_id"] for row in rows}
                registered = set(Court.objects.filter(pk__in=courts, in_use=True).values_list("pk", flat=True))
                if courts != registered:
                    raise ValueError(f"{self.source.name} batch includes an inactive or unregistered issuing court")
                before = [check_identity(row) for row in rows]
            applying = options["apply"]
            eligible = [row for row, (status, _) in zip(rows, before, strict=True)
                        if status in {"ready", "exact_existing_index_private"}]
            self.stdout.write(json.dumps({"event": "preflight", "applying": applying, "count": len(rows)}))
            if applying and eligible:
                asyncio.run(ingest(eligible, originals, self.stderr, source=self.source))
            for row, (original_status, original_opinion) in zip(rows, before, strict=True):
                status, opinion = check_identity(row) if applying else (original_status, original_opinion)
                if applying and status == "ready":
                    status = "native_apply_pending"
                elif applying and original_status == "ready" and opinion is not None:
                    status = "created"
                result = {"event": "filing", "status": status, **{k: row[k] for k in ("docket", "date", "url", "sha1", "court_id")}}
                if opinion is not None:
                    result.update(opinion_id=opinion.pk, cluster_id=opinion.cluster_id)
                self.stdout.write(json.dumps(result))
                self.stdout.flush()
        except (ValueError, TypeError, KeyError, OSError, Court.DoesNotExist) as exc:
            raise CommandError(str(exc)) from exc
