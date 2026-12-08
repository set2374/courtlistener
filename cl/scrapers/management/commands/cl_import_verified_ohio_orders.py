"""Import a verified batch of separately signed Ohio Supreme Court orders."""

import json
import re
from dataclasses import dataclass
from datetime import date
from hashlib import sha1, sha256
from pathlib import Path

from celery import current_app
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.db.models import Q

from cl.scrapers.management.commands.cl_import_verified_govinfo import (
    NATIVE_ID_FLOOR,
    check_identity_sequence,
)
from cl.scrapers.management.commands.cl_scrape_opinions import (
    make_objects,
    save_everything,
)
from cl.search.cluster_sources import ClusterSources
from cl.search.models import Court, Docket, Opinion, OpinionCluster

OFFICIAL_URL = (
    "https://www.supremecourt.ohio.gov/pdf_viewer/pdf_viewer.aspx"
    "?pdf={file}&subdirectory={docket}%5CDecisionItems&source=DL_Clerk"
)
DOCKET = re.compile(r"20[0-9]{2}-[0-9]{4}")
FILE = re.compile(r"[0-9]{1,10}\.pdf")
DISPOSITIONS = frozenset({
    "Cause dismissed",
    "Appeal dismissed as moot",
    "Appeal not accepted for review",
    "Appeal and cross-appeal not accepted for review",
})
MAX_PDF_BYTES = 4_000_000
MAX_BATCH_BYTES = 32_000_000
MAX_ROWS = 80
SENSITIVE_CAPTION = re.compile(
    r"^(?:In re\s|[A-Z]\.(?:\s+v\.|[A-Z]\.))|\bv\. [A-Z]\.(?:[A-Z]\.|$)"
)


@dataclass(frozen=True)
class Filing:
    docket: str
    date_filed: date
    caption: str
    disposition: str
    source: str
    sha1: str


def load_batch(manifest):
    if manifest.is_symlink() or not manifest.is_file() or manifest.stat().st_size > 256_000:
        raise ValueError("Ohio batch is not a bounded staging manifest")
    rows = json.loads(manifest.read_bytes())
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ROWS:
        raise ValueError("Ohio batch has an invalid row count")
    filings = []
    total_bytes = 0
    for row in rows:
        docket = row["docket"]
        name = row["file"]
        caption = row["caption"]
        if (
            row["status"] != "qualified"
            or not DOCKET.fullmatch(docket)
            or not FILE.fullmatch(name)
            or row["source"] != OFFICIAL_URL.format(file=name, docket=docket)
            or row["disposition"] not in DISPOSITIONS
            or not 1 < len(caption) <= 500
            or not caption.endswith(".")
            or not all(char.isprintable() for char in caption)
            or SENSITIVE_CAPTION.search(caption)
        ):
            raise ValueError("Ohio row has an unqualified filing identity")
        path = manifest.parent / name
        if path.is_symlink() or not path.is_file():
            raise ValueError("Ohio original is not a regular staged file")
        with path.open("rb") as handle:
            body = handle.read(MAX_PDF_BYTES + 1)
        total_bytes += len(body)
        if (
            not body.startswith(b"%PDF-") or len(body) > MAX_PDF_BYTES or total_bytes > MAX_BATCH_BYTES
            or sha1(body).hexdigest() != row["sha1"] or sha256(body).hexdigest() != row["sha256"]
        ):
            raise ValueError("Ohio original does not match its public proof")
        filed = date.fromisoformat(row["date"])
        if filed.isoformat() != row["date"] or filed > date.today():
            raise ValueError("Ohio row has an invalid filing date")
        filings.append((Filing(docket, filed, caption, row["disposition"], row["source"], row["sha1"]), body))
    unique = lambda key: len({key(filing) for filing, _ in filings}) == len(filings)
    if not all(unique(key) for key in (lambda f: (f.docket, f.date_filed), lambda f: f.source, lambda f: f.sha1)):
        raise ValueError("Ohio batch repeats a filing identity")
    return filings


def check_docket_sequence():
    check_identity_sequence()
    with connection.cursor() as cursor:
        cursor.execute(
            """SELECT count(*) FROM pg_sequences WHERE schemaname = 'public'
            AND sequencename = 'search_docket_id_seq' AND increment_by = -1
            AND min_value = %s AND max_value = 2147483647 AND NOT cycle""",
            [NATIVE_ID_FLOOR],
        )
        if cursor.fetchone()[0] != 1:
            raise ValueError("The native docket identity range is not configured")


def disposition(filing, *, lock=False):
    if lock:
        # Serializes competing batches for either an existing or a new docket.
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", ["ohio:" + filing.docket])
    matched = Opinion.objects.filter(
        Q(sha1=filing.sha1) | Q(download_url=filing.source),
        cluster__docket__court_id="ohio",
    ).select_related("cluster__docket").order_by("id")
    matches = list(matched[:2])
    dockets = Docket.objects.filter(
        Q(docket_number=filing.docket) | Q(docket_number_raw=filing.docket), court_id="ohio"
    ).order_by("id")
    if lock:
        dockets = dockets.select_for_update()
    family = list(dockets[:3])
    if any(docket.blocked is not False or docket.date_blocked is not None for docket in family):
        return None, None, "policy_held"
    if len(family) > 1:
        # Reconcile an existing signed order only. A duplicate docket family
        # cannot authorize a new opinion or requeue unfinished extraction.
        if len(family) != 2 or len(matches) != 1:
            return None, None, "ambiguous_docket"
        exact = matches[0]
        if (
            exact.cluster.docket_id not in {alias.pk for alias in family}
            or any(
                alias.docket_number != filing.docket
                or alias.docket_number_raw not in ("", filing.docket, None)
                for alias in family
            )
            or exact.cluster.date_filed != filing.date_filed
            or exact.sha1 != filing.sha1
            or exact.download_url != filing.source
            or exact.main_version_id is not None
            or not exact.local_path
            or not exact.plain_text.strip()
            or OpinionCluster.objects.filter(
                docket__in=family, date_filed=filing.date_filed
            ).exclude(pk=exact.cluster_id).exists()
        ):
            return None, None, "ambiguous_docket"
        docket = exact.cluster.docket
    else:
        docket = family[0] if family else None
    if docket and (docket.docket_number != filing.docket
                   or docket.docket_number_raw not in ("", filing.docket, None)):
        return None, None, "docket_identity_conflict"
    if matches:
        opinion = matches[0]
        cluster = opinion.cluster
        if (
            len(matches) != 1 or docket is None or cluster.docket_id != docket.pk
            or cluster.date_filed != filing.date_filed or opinion.sha1 != filing.sha1
            or opinion.main_version_id is not None or not opinion.local_path
        ):
            return None, None, "existing_opinion_conflict"
        if cluster.blocked is True and cluster.date_blocked is not None:
            return docket, opinion, "exact_existing_index_private"
        if cluster.blocked is False and cluster.date_blocked is None:
            return docket, opinion, "exact_existing"
        return None, None, "policy_held"
    if docket and OpinionCluster.objects.filter(docket=docket, date_filed=filing.date_filed).exists():
        return None, None, "unidentified_same_day_opinion"
    return docket, None, "ready"


def save_filing(filing, court, docket, pdf):
    item = {
        "case_names": filing.caption, "docket_numbers": filing.docket,
        "case_dates": filing.date_filed, "date_filed_is_approximate": False,
        "precedential_statuses": "Unpublished", "blocked_statuses": False,
        "cluster_source": ClusterSources.DIRECT_COURT_INPUT,
        "disposition": filing.disposition,
    }
    new_docket, opinions, cluster, citations, info = make_objects(
        item, court, [({"download_urls": filing.source, "types": Opinion.LEAD}, pdf, filing.sha1)],
        resolved_docket=docket,
    )
    opinion = opinions[0]
    try:
        save_everything({
            "docket": new_docket, "cluster": cluster, "opinions": opinions,
            "citations": citations, "originating_court_information": info,
        })
        assigned = [opinion.pk, cluster.pk]
        if docket is None:
            assigned.append(new_docket.pk)
        if min(assigned) < NATIVE_ID_FLOOR:
            raise ValueError("Ohio order was allocated outside the native identity range")
    except Exception:
        opinion.local_path.delete(save=False)
        raise
    return opinion


def start_extraction(pk):
    current_app.send_task("cl.scrapers.tasks.extract_opinion_content", kwargs={
        "pk": pk, "ocr_available": True, "extract_metadata": False,
        "juriscraper_module": "juriscraper.opinions.united_states.state.ohio",
        "percolate_opinion": True,
    })


class Command(BaseCommand):
    help = __doc__

    def add_arguments(self, parser):
        parser.add_argument("--batch", required=True, type=Path)
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        try:
            filings = load_batch(options["batch"])
            with transaction.atomic(), connection.cursor() as cursor:
                cursor.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
                cursor.execute("SET LOCAL statement_timeout = '20s'")
                check_docket_sequence()
                court = Court.objects.get(pk="ohio", in_use=True)
                plans = [disposition(filing) for filing, _ in filings]
            applying = options["apply"]
            self.stdout.write(json.dumps({"event": "preflight", "applying": applying, "count": len(plans)}))
            for (filing, pdf), (_, opinion, status) in zip(filings, plans, strict=True):
                if applying:
                    with transaction.atomic(), connection.cursor() as cursor:
                        cursor.execute("SET LOCAL statement_timeout = '20s'")
                        docket, opinion, status = disposition(filing, lock=True)
                        if status == "ready":
                            opinion = save_filing(filing, court, docket, pdf)
                            status = "created"
                        if status in {"created", "exact_existing"} and not opinion.plain_text.strip():
                            transaction.on_commit(lambda pk=opinion.pk: start_extraction(pk))
                row = {
                    "event": "filing", "status": status, "docket": filing.docket,
                    "date": filing.date_filed.isoformat(), "source": filing.source, "sha1": filing.sha1,
                }
                if opinion:
                    row.update(opinion_id=opinion.pk, cluster_id=opinion.cluster_id)
                self.stdout.write(json.dumps(row))
                self.stdout.flush()
        except (KeyError, TypeError, ValueError, OSError, Court.DoesNotExist) as error:
            raise CommandError(str(error)) from error
