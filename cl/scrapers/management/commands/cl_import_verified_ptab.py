"""Apply verified USPTO decision originals through the native scraper."""

import asyncio
import json
from collections import Counter
from datetime import date
from itertools import groupby
from pathlib import Path
import re
from urllib.parse import unquote, urlsplit

from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from juriscraper.lib.utils import clean_attribute

from cl.scrapers.management.commands.cl_import_verified_maryland_tax import (
    StagedOpinions,
    TaxDecisionSource,
    load_batch,
)
from cl.scrapers.management.commands.cl_import_verified_ohio_orders import (
    check_docket_sequence,
)
from cl.scrapers.management.commands.cl_scrape_opinions import Command as NativeScraper
from cl.search.models import Court, Docket, Opinion, OpinionCluster, PRECEDENTIAL_STATUS

CATALOGUE = "https://www.uspto.gov/patents/ptab/precedential-informative-decisions"
PDF_PATH = re.compile(
    r"/(?:sites/default/files/documents|(?:sites/default/files/)?ip/boards/bpai/decisions/(?:prec|inform))/"
    r"[^/\\?#\x00-\x1f]+[.]pdf",
    re.I,
)
DIRECTOR = "Director of the United States Patent and Trademark Office"
DIRECTOR_ISSUERS = {DIRECTOR, f"Acting {DIRECTOR}"}
ISSUERS = {
    "ptab": {"Patent Trial and Appeal Board", "Appeals Review Panel"} | DIRECTOR_ISSUERS,
    "bpai": {"Board of Patent Appeals and Interferences"},
}
PTAB_START = date(2012, 9, 16)
STATUSES = {
    "Precedential": PRECEDENTIAL_STATUS.PUBLISHED,
    "Informative": PRECEDENTIAL_STATUS.UNPUBLISHED,
}


def board_pdf(url):
    parts = urlsplit(url)
    return (
        parts.scheme == "https" and parts.netloc == "www.uspto.gov"
        and not parts.query and not parts.fragment
        and PDF_PATH.fullmatch(unquote(parts.path)) is not None
    )


PTAB = TaxDecisionSource("PTAB", CATALOGUE, "ptab", ("ptab", "bpai"), board_pdf)


def director_authority(row):
    return f"{row['issuing_official']}, {row['issuer']}"


class BoardOriginals(StagedOpinions):
    def __init__(self, court_id, rows, originals):
        super().__init__(court_id, rows, originals, source=PTAB)
        for case, row in zip(self.cases, rows, strict=True):
            case["status"] = STATUSES[row["designation"]]
            case["author"] = row.get("issuing_official", "")
            case["judge"] = director_authority(row) if case["author"] else ""

    def _get_blocked_statuses(self):
        return [False] * len(self.cases)


async def ingest(rows, originals):
    def court_id(row):
        return row["court_id"]

    for court, grouped in groupby(sorted(rows, key=court_id), key=court_id):
        site = BoardOriginals(court, list(grouped), originals)
        try:
            await site.parse()
            await NativeScraper().scrape_court(site, ocr_available=True)
        finally:
            await site.request["session"].aclose()


def identity(row):
    originals = list(Opinion.objects.filter(download_url=row["url"]).select_related("cluster__docket")[:2])
    if originals:
        opinion = originals[0]
        cluster = opinion.cluster
        docket = cluster.docket
        exact = (
            len(originals) == 1 and docket.court_id == row["court_id"] and docket.docket_number == row["docket"]
            and cluster.date_filed.isoformat() == row["date"] and opinion.sha1 == row["sha1"]
            and cluster.case_name == clean_attribute("case_names", row["caption"])
            and opinion.main_version_id is None
            and opinion.local_path and default_storage.exists(opinion.local_path.name)
            and docket.blocked is False and docket.date_blocked is None
            and cluster.blocked == (cluster.date_blocked is not None)
        )
        if not exact:
            return "existing_identity_conflict", None
        if row["issuer"] in DIRECTOR_ISSUERS and (
            cluster.judges != clean_attribute("judges", director_authority(row))
            or opinion.author_str != clean_attribute("authors", row["issuing_official"])
        ):
            return "existing_identity_conflict", None
        if cluster.precedential_status != STATUSES[row["designation"]]:
            return "designation_changed", None
        return "exact_existing", opinion

    if Opinion.objects.filter(sha1=row["sha1"]).exists():
        return "existing_identity_conflict", None
    family = list(Docket.objects.filter(court_id=row["court_id"], docket_number=row["docket"])[:2])
    if len(family) > 1 or any(d.blocked is not False or d.date_blocked for d in family):
        return "docket_policy_conflict", None
    if family and OpinionCluster.objects.filter(docket=family[0], date_filed=row["date"]).exists():
        return "unidentified_same_day_opinion", None
    return "ready", None


class Command(BaseCommand):
    help = __doc__

    def add_arguments(self, parser):
        parser.add_argument("--batch", required=True, type=Path)
        parser.add_argument("--apply", action="store_true")
        parser.add_argument("--reviewed-courts", action="store_true")

    def handle(self, *args, **options):
        try:
            rows, originals = load_batch(options["batch"], reviewed_courts=options["reviewed_courts"], source=PTAB)
            for row in rows:
                court = row["court_id"]
                if (row["issuer"] not in ISSUERS[court] or row["designation"] not in STATUSES
                        or (court == "bpai" and date.fromisoformat(row["date"]) >= PTAB_START)):
                    raise ValueError("Unqualified PTAB issuer or designation")
                official = row.get("issuing_official", "")
                if row["issuer"] in DIRECTOR_ISSUERS:
                    if not re.fullmatch(r"[A-Z][A-Z .'\-]{0,79}", official) or official != " ".join(official.split()):
                        raise ValueError("Unqualified USPTO Director name")
                elif official:
                    raise ValueError("Named Director authority requires a Director role")
            dates = Counter((row["court_id"], row["docket"], row["date"]) for row in rows)
            if any(count > 1 for count in dates.values()):
                raise ValueError("PTAB batch contains distinct documents on the same docket and date")

            with transaction.atomic(), connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                cursor.execute("SET LOCAL statement_timeout = '25s'")
                check_docket_sequence()
                for court in {row["court_id"] for row in rows}:
                    Court.objects.get(pk=court, in_use=(court == "ptab"))
                before = [identity(row) for row in rows]

            applying = options["apply"]
            approved = [row for row, (status, _) in zip(rows, before, strict=True) if status == "ready"]
            self.stdout.write(json.dumps({"event": "preflight", "applying": applying, "count": len(rows)}))
            if applying and approved:
                asyncio.run(ingest(approved, originals))

            for row, previous in zip(rows, before, strict=True):
                status, opinion = previous
                if applying and status == "ready":
                    status, opinion = identity(row)
                    if status == "ready":
                        status = "native_apply_pending"
                    elif status == "exact_existing":
                        status = "created"
                result = {"event": "filing", "status": status, **{
                    key: row[key] for key in ("court_id", "docket", "date", "url", "sha1", "issuer", "designation")
                }}
                if opinion is not None:
                    result.update(opinion_id=opinion.pk, cluster_id=opinion.cluster_id)
                if row["issuer"] in DIRECTOR_ISSUERS:
                    result["issuing_official"] = row["issuing_official"]
                self.stdout.write(json.dumps(result))
        except (KeyError, TypeError, ValueError, OSError, Court.DoesNotExist) as exc:
            raise CommandError(str(exc)) from exc
