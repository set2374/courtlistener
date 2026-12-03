"""Import case dispositions printed in the Oregon Court of Appeals register."""


from datetime import date
from hashlib import sha1
import json
from pathlib import Path
import re
import sys

from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction
from django.db.models import Q

from cl.scrapers.management.commands.cl_import_verified_govinfo import NATIVE_ID_FLOOR, check_identity_sequence
from cl.scrapers.management.commands.cl_import_verified_scotus_orders import check_docket_sequence
from cl.scrapers.management.commands.cl_scrape_opinions import make_objects, save_everything
from cl.search.cluster_sources import ClusterSources
from cl.search.models import Court, Docket, Opinion, OpinionCluster, PRECEDENTIAL_STATUS

REGISTER = "https://www.courts.oregon.gov/publications/coa/Pages/default.aspx"
HEADING = "Cases Affirmed Without Opinion"
DISPOSITION = "Affirmed without opinion"
DOCKET = re.compile(r"A[0-9]{5,7}")
PAGE = re.compile(r"[0-9]{1,4} Or App (?:[0-9]{1,4}|_{2,6})")
DIGEST = re.compile(r"[0-9a-f]{64}")
TEXT_FIELDS = ("plain_text", "html", "html_with_citations", "html_columbia",
               "html_lawbox", "html_anon_2020", "xml_harvard", "xml_scan")
MAX_BYTES = 1_000_000
MAX_ROWS = 60


def transcript(row):
    filed = date.fromisoformat(row["date"])
    return (
        f"Court of Appeals Opinions\n{filed:%m/%d/%Y}\n{HEADING}\n"
        f"{row['reported_table']}\n{', '.join(row['dockets'])} {row['caption']}\n"
    )


def prepare(data):
    if len(data) > MAX_BYTES:
        raise ValueError("Oregon register batch exceeds its byte limit")
    batch = json.loads(data)
    if batch["source"] != REGISTER or not DIGEST.fullmatch(batch["source_sha256"]):
        raise ValueError("Oregon register batch does not name an archived official page")
    rows = batch["rows"]
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ROWS:
        raise ValueError("Oregon register batch exceeds its row limit")
    seen = set()
    receipts = []
    for row in rows:
        filed = date.fromisoformat(row["date"])
        dockets = row["dockets"]
        caption = row["caption"]
        citation = row["reported_table"]
        if (row["date"] != filed.isoformat() or row["heading"] != HEADING or not PAGE.fullmatch(citation)
                or not isinstance(dockets, list) or not 1 <= len(dockets) <= 8 or len(set(dockets)) != len(dockets)
                or any(not DOCKET.fullmatch(docket) for docket in dockets)
                or dockets[0] != row["docket"] or not isinstance(caption, str) or not 1 <= len(caption) <= 1000
                or " ".join(caption.split()) != caption):
            raise ValueError("Oregon register row does not bind an official affirmance identity")
        keys = {(docket, filed) for docket in dockets}
        if keys & seen:
            raise ValueError("An Oregon docket and decision date repeat within the batch")
        seen.update(keys)
        exact_text = transcript(row)
        receipts.append({**row,"source":REGISTER,"source_sha256":batch["source_sha256"],
                         "transcript":exact_text,"sha1":sha1(exact_text.encode()).hexdigest()})
    return receipts


def docket_tokens(value):
    return set(re.findall(r"(?<![A-Z0-9])A[0-9]{5,7}(?![A-Z0-9])", (value or "").upper()))


def resolve(row, *, writer):
    dockets = row["dockets"]
    raw_regex = r"(^|[^A-Z0-9])(" + "|".join(dockets) + r")([^A-Z0-9]|$)"
    if writer:
        with connection.cursor() as cursor:
            for docket in sorted(dockets):
                cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", ["orctapp:" + docket])
    matches = Docket.objects.filter(court_id="orctapp").filter(
        Q(docket_number__iregex=raw_regex) | Q(docket_number_raw__iregex=raw_regex)
    ).order_by("id")
    found = list(matches.select_for_update() if writer else matches)
    if any(docket.blocked is not False or docket.date_blocked is not None for docket in found):
        return "policy_held", None, None
    if len(found) > 1:
        return "ambiguous_docket", None, None
    if not found:
        return "ready", None, None
    docket = found[0]
    if set(dockets) not in {frozenset(docket_tokens(docket.docket_number)),
                            frozenset(docket_tokens(docket.docket_number_raw))}:
        return "docket_combination_conflict", None, None
    clusters = list(OpinionCluster.objects.filter(docket=docket, date_filed=row["date"])[:2])
    if not clusters:
        return "ready", docket, None
    if len(clusters) != 1:
        return "same_day_conflict", docket, None
    cluster = clusters[0]
    if cluster.blocked is not False or cluster.date_blocked is not None:
        return "policy_held", None, None
    opinions = list(Opinion.objects.filter(cluster=cluster, main_version_id=None)[:2])
    if len(opinions) != 1 or cluster.disposition.strip().rstrip(".").casefold() != DISPOSITION.lower():
        return "same_day_conflict", docket, None
    opinion = opinions[0]
    if opinion.sha1 == row["sha1"] and opinion.plain_text == row["transcript"] and opinion.download_url == REGISTER:
        return "exact_existing", docket, opinion
    if not any((getattr(opinion, field, "") or "").strip() for field in TEXT_FIELDS):
        # The provider intentionally records this disposition without an opinion.
        return "existing_disposition", docket, opinion
    return "same_day_conflict", docket, None


def save_register_row(row, court, docket):
    if Opinion.objects.filter(sha1=row["sha1"]).exists():
        raise ValueError("Oregon public transcript hash already attached to another identity")
    number = docket.docket_number if docket else ", ".join(row["dockets"])
    item = {
        "case_names": row["caption"], "docket_numbers": number,
        "case_dates": date.fromisoformat(row["date"]), "date_filed_is_approximate": False,
        "blocked_statuses": False, "precedential_statuses": PRECEDENTIAL_STATUS.UNPUBLISHED,
        "cluster_source": ClusterSources.DIRECT_COURT_INPUT, "types": Opinion.LEAD,
        "disposition": DISPOSITION, "download_urls": REGISTER,
    }
    table = row["reported_table"]
    if "_" not in table:
        item["citations"] = table
    original, opinions, cluster, citations, metadata = make_objects(
        item, court, [(item, row["transcript"].encode(), row["sha1"])], resolved_docket=docket,
    )
    if (original.pk != (docket.pk if docket else None) or original.docket_number != number
            or original.blocked is not False or original.date_blocked is not None
            or len(opinions) != 1 or not opinions[0].local_path or ("citations" in item and len(citations) != 1)):
        raise ValueError("Native writer did not conserve the affirmed docket and reporter table")
    opinion = opinions[0]
    opinion.plain_text = row["transcript"]
    save_everything({"docket":original,"opinions":opinions,"cluster":cluster,"citations":citations,
                     "originating_court_information":metadata})
    if (min(cluster.pk, opinion.pk) < NATIVE_ID_FLOOR or (docket is None and original.pk < NATIVE_ID_FLOOR)
            or cluster.docket_id != original.pk or opinion.cluster_id != cluster.pk
            or cluster.blocked is not False or cluster.date_blocked is not None):
        raise ValueError("Native writer did not conserve the public affirmed decision")
    return original, opinion


def replay(command, rows, *, apply):
    court = Court.objects.get(pk="orctapp", in_use=True)
    if apply:
        check_identity_sequence()
        check_docket_sequence()
    command.stdout.write(json.dumps({"event":"preflight","applying":apply,"count":len(rows)}))
    for row in rows:
        # A bounded record transaction leaves earlier receipts independently resumable.
        with transaction.atomic():
            if not apply:
                with connection.cursor() as cursor:
                    cursor.execute("SET TRANSACTION READ ONLY")
            status, docket, opinion = resolve(row, writer=apply)
            if status == "ready" and apply:
                docket, opinion = save_register_row(row, court, docket)
                status = "created"
            result = {"event":"filing","status":status,**{key:row[key] for key in
                      ("docket","dockets","date","source","source_sha256","sha1","reported_table")}}
            if opinion:
                result.update(opinion_id=opinion.pk,cluster_id=opinion.cluster_id,docket_id=docket.pk)
        command.stdout.write(json.dumps(result))


class Command(BaseCommand):
    help = "Reconcile or apply exact public Oregon register affirmances."

    def add_arguments(self, parser):
        parser.add_argument("--batch", required=True)
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        try:
            if options["batch"] == "-":
                raw = sys.stdin.buffer.read(MAX_BYTES + 1)
            else:
                with Path(options["batch"]).open("rb") as stream:
                    raw = stream.read(MAX_BYTES + 1)
            replay(self, prepare(raw), apply=options["apply"])
        except (OSError, TypeError, ValueError, KeyError) as error:
            raise CommandError(str(error)) from error
