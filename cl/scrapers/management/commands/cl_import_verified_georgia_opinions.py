"""Reconcile staged original Georgia Supreme Court opinion text."""

import json
import re
import sys
from datetime import date, datetime
from hashlib import sha1, sha256
from urllib.parse import quote

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.db.models import Q

from cl.scrapers.management.commands.cl_import_verified_govinfo import (
    NATIVE_ID_FLOOR,
    check_identity_sequence,
)
from cl.scrapers.management.commands.cl_import_verified_scotus_orders import (
    check_docket_sequence,
)
from cl.scrapers.management.commands.cl_scrape_opinions import (
    make_objects,
    save_everything,
)
from cl.search.cluster_sources import ClusterSources
from cl.search.models import (
    PRECEDENTIAL_STATUS,
    Court,
    Docket,
    Opinion,
    OpinionCluster,
)

COURT = "ga"
DOCKET = re.compile(r"\bS[0-9]{2}[A-Z][0-9]{4}\b")
FILED = re.compile(
    r"(?im)^[ \t]*(?:Argued:[ \t]*[A-Z][a-z]+[ \t]+[0-9]{1,2},[ \t]*[0-9]{4}"
    r"[ \t]*[–—-][ \t]*)?(?:Decided(?: and Filed)?|Filed)[ \t]*:[ \t]*"
    r"([A-Z][a-z]+\s+[0-9]{1,2},\s+[0-9]{4})\b"
)
PUBLISHER = re.compile(
    r"https://www\.gasupreme\.(?:gov|us)/wp-content/uploads/"
    r"[0-9]{4}/[0-9]{2}/[A-Za-z0-9_.-]+\.pdf"
)
MAX_ROWS = 100
MAX_BATCH = 32_000_000
MAX_TEXT = 2_500_000


def checked_row(row):
    dockets = row["dockets"]
    if (
        not isinstance(dockets, list)
        or not 1 <= len(dockets) <= 8
        or any(not DOCKET.fullmatch(docket) for docket in dockets)
        or len(set(dockets)) != len(dockets)
    ):
        raise ValueError("Invalid Georgia docket set")
    caption = row["caption"]
    needs_review = row["caption_requires_review"]
    if (
        not 4 <= len(caption) <= 500
        or " ".join(caption.split()) != caption
        or needs_review is not (len(dockets) > 1)
    ):
        raise ValueError("Invalid Georgia caption review state")
    identity = f"opinion:{dockets[0]}"
    version = row["version_id"]
    transfer = f"https://api.georgiacommons.org/api/documents/{identity}/text?version="
    if (
        identity != row["source_id"]
        or not version.startswith(identity + "@")
        or len(version) <= len(identity) + 1
        or row["text_url"] != transfer + quote(version, safe="")
        or not PUBLISHER.fullmatch(row["publisher_url"])
    ):
        raise ValueError(
            "Georgia opinion does not bind both exact source locators"
        )
    body = row["text"].encode("utf-8")
    if (
        not 0 < len(body) <= MAX_TEXT
        or sha256(body).hexdigest() != row["text_sha256"]
    ):
        raise ValueError("Georgia opinion text digest or size differs")
    header = row["text"][:3000]
    banner = re.search(r"(?i)\bSupreme Court of Georgia\b", header)
    filed = FILED.search(header)
    if banner is None or filed is None or banner.end() >= filed.start():
        raise ValueError("Georgia opinion lacks its dated court header")
    identity_block = re.split(
        r"(?im)^\s*On (?:Appeal|Writ).*",
        header[banner.end() : filed.start()],
        maxsplit=1,
    )[0]
    date_filed = datetime.strptime(filed[1], "%B %d, %Y").date()
    if date_filed.isoformat() != row["filed"] or set(dockets) != set(
        DOCKET.findall(identity_block)
    ):
        raise ValueError(
            "Georgia opinion date or dockets differ from its court header"
        )
    return {**row, "sha1": sha1(body).hexdigest()}


def prepare(raw):
    if len(raw) > MAX_BATCH:
        raise ValueError("Georgia intake exceeds its byte limit")
    rows = json.loads(raw)
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ROWS:
        raise ValueError("Georgia intake exceeds its row limit")
    checked = [checked_row(row) for row in rows]
    seen = set()
    for row in checked:
        keys = {(docket, row["filed"]) for docket in row["dockets"]}
        if seen.intersection(keys):
            raise ValueError(
                "A Georgia filing identity repeats within the batch"
            )
        seen.update(keys)
    return checked


def public(record):
    return record.blocked is False and record.date_blocked is None


def resolve(row, *, writer):
    dockets = row["dockets"]
    if writer:
        with connection.cursor() as cursor:
            for docket in sorted(dockets):
                cursor.execute(
                    "SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                    [f"{COURT}:{docket}"],
                )
    selector = r"(^|[^A-Z0-9])(" + "|".join(dockets) + r")([^A-Z0-9]|$)"
    candidates = (
        Docket.objects.filter(court_id=COURT)
        .filter(
            Q(docket_number__iregex=selector)
            | Q(docket_number_raw__iregex=selector)
        )
        .order_by("pk")
    )
    found = list(candidates.select_for_update() if writer else candidates)
    if any(not public(docket) for docket in found):
        return "policy_hold", None, None
    if len(found) > 1:
        return "ambiguous_dockets", None, None
    docket = found[0] if found else None
    if docket:
        stored = [
            set(DOCKET.findall((value or "").upper()))
            for value in (docket.docket_number, docket.docket_number_raw)
        ]
        if set(dockets) not in stored:
            return "conflicting_docket_identity", None, None
        clusters = list(
            OpinionCluster.objects.filter(
                docket=docket, date_filed=row["filed"]
            )[:2]
        )
        if clusters:
            if any(not public(cluster) for cluster in clusters):
                return "policy_hold", None, None
            if len(clusters) == 1:
                active = list(
                    Opinion.objects.filter(
                        cluster=clusters[0], main_version_id=None
                    )[:2]
                )
                if len(active) == 1 and active[0].plain_text == row["text"]:
                    # A full byte match is conclusive even when the ingest
                    # source or the original stored file's hash differed.
                    return "exact_existing", docket, active[0]
            return "same_day_hold", None, None
    if row["caption_requires_review"]:
        return "caption_review", None, None
    if Opinion.objects.filter(sha1=row["sha1"]).exists():
        return "shared_body_hold", None, None
    return "ready", docket, None


def create_opinion(row, court, docket):
    item = {
        "case_names": row["caption"],
        "docket_numbers": docket.docket_number
        if docket
        else ", ".join(row["dockets"]),
        "case_dates": date.fromisoformat(row["filed"]),
        "date_filed_is_approximate": False,
        "blocked_statuses": False,
        "precedential_statuses": PRECEDENTIAL_STATUS.PUBLISHED,
        "cluster_source": ClusterSources.MANUAL_INPUT,
        "types": Opinion.COMBINED,
        "download_urls": row["text_url"],
    }
    resolved, opinions, cluster, citations, metadata = make_objects(
        item,
        court,
        [(item, row["text"].encode("utf-8"), row["sha1"])],
        resolved_docket=docket,
        qualified_archive_storage=True,
        qualified_archive_max_bytes=MAX_TEXT,
        qualified_archive_extension=".txt",
    )
    if (
        resolved.pk != (docket.pk if docket else None)
        or not public(resolved)
        or resolved.docket_number != item["docket_numbers"]
        or len(opinions) != 1
        or not opinions[0].local_path
    ):
        raise ValueError(
            "Native writer changed the verified Georgia docket or original"
        )
    opinion = opinions[0]
    opinion.plain_text = row["text"]
    save_everything(
        {
            "docket": resolved,
            "opinions": opinions,
            "cluster": cluster,
            "citations": citations,
            "originating_court_information": metadata,
        }
    )
    if (
        min(cluster.pk, opinion.pk) < NATIVE_ID_FLOOR
        or (docket is None and resolved.pk < NATIVE_ID_FLOOR)
        or cluster.docket_id != resolved.pk
        or opinion.cluster_id != cluster.pk
        or not public(cluster)
    ):
        raise ValueError(
            "Native writer did not conserve the verified Georgia identity"
        )
    return resolved, opinion


class Command(BaseCommand):
    help = "Reconcile or apply verified Georgia Supreme Court opinion text."

    def add_arguments(self, parser):
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        apply = options["apply"]
        try:
            rows = prepare(sys.stdin.buffer.read(MAX_BATCH + 1))
            court = Court.objects.get(pk=COURT, in_use=True)
            if apply:
                check_identity_sequence()
                check_docket_sequence()
            for row in rows:
                with transaction.atomic():
                    with connection.cursor() as cursor:
                        if not apply:
                            cursor.execute("SET TRANSACTION READ ONLY")
                        cursor.execute("SET LOCAL lock_timeout='4s'")
                        cursor.execute("SET LOCAL statement_timeout='12s'")
                    status, docket, opinion = resolve(row, writer=apply)
                    if status == "ready" and apply:
                        docket, opinion = create_opinion(row, court, docket)
                        status = "created"
                result = {
                    key: row[key]
                    for key in (
                        "dockets",
                        "filed",
                        "publisher_url",
                        "source_id",
                        "text_sha256",
                        "version_id",
                    )
                }
                result.update(event="filing", status=status)
                if opinion:
                    result.update(
                        opinion_id=opinion.pk,
                        cluster_id=opinion.cluster_id,
                        docket_id=docket.pk,
                    )
                self.stdout.write(json.dumps(result))
        except (
            OSError,
            TypeError,
            ValueError,
            KeyError,
            AttributeError,
        ) as error:
            raise CommandError(str(error)) from error
