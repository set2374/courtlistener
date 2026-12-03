"""Apply docket-bound published Supreme Court order transcripts."""

import json
import re
import sys
from datetime import date
from hashlib import sha1
from pathlib import Path
from urllib.parse import urldefrag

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
from cl.search.models import Court, Docket, Opinion, OpinionCluster, PRECEDENTIAL_STATUS

MAX_ROWS = 80
MAX_BYTES = 2_000_000
DOCKET = re.compile(r"(?:[0-9]{2}(?:-|[AMO])[0-9]{1,6}|D-[0-9]{1,6}|[0-9]{1,6}, ORIG[.])")
SOURCE = re.compile(r"https://www[.]supremecourt[.]gov/orders/courtorders/[A-Za-z0-9_-]+[.]pdf(?:#page=[1-9][0-9]{0,2})?")
ANONYMOUS = re.compile(r"(?:DOE|SEALED|REDACTED|ANONYMOUS|NAME WITHHELD)", re.I)
HEX_64 = re.compile(r"[0-9a-f]{64}")


def docket_identity(value):
    value = re.sub(r"^NO[.]\s*", "", (value or "").upper())
    original = re.fullmatch(r"([0-9]{1,6})(?:,\s*ORIG[.]|\s+ORIGINAL)", value)
    if original:
        return "22O" + original[1]
    return re.sub(r"[^A-Z0-9]", "", value) if re.search(r"[AMO]", value) else value


def load_batch(data):
    if len(data) > MAX_BYTES:
        raise ValueError("Published order batch exceeds the size bound")
    rows = json.loads(data)
    if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_ROWS:
        raise ValueError("Invalid published order batch count")
    keys = set()
    identities = set()
    hashes = set()
    for row in rows:
        if not isinstance(row, dict) or not DOCKET.fullmatch(row["docket"]) or not SOURCE.fullmatch(row["source"]):
            raise ValueError("Invalid docket or official publication URL")
        identity = docket_identity(row["docket"])
        aliases = row["aliases"]
        if not isinstance(aliases, list) or not 1 <= len(aliases) <= 10 or row["docket"] not in aliases:
            raise ValueError("Invalid native docket aliases")
        if any(not isinstance(alias, str) or not 1 <= len(alias) <= 36 or
               not re.fullmatch(r"[A-Za-z0-9., -]+", alias) or docket_identity(alias) != identity for alias in aliases):
            raise ValueError("Docket alias changes the published identity")
        filed = date.fromisoformat(row["date"])
        if filed.isoformat() != row["date"]:
            raise ValueError("Noncanonical filing date")
        transcript = row["transcript"]
        operative_text = row["disposition"]
        if (not isinstance(transcript, str) or not transcript or len(transcript) > 25000
                or not isinstance(operative_text, str) or not operative_text
                or transcript.count(operative_text) != 1
                or not isinstance(row["caption"], str) or not 1 <= len(row["caption"]) <= 1000
                or not HEX_64.fullmatch(row["original_sha256"])
                or sha1(transcript.encode()).hexdigest() != row["sha1"]):
            raise ValueError("Transcript disagrees with the verified publication")
        if not isinstance(row["key"], str) or not re.fullmatch(
            re.escape(urldefrag(row["source"]).url) + r"#[1-9][0-9]{0,4}", row["key"]
        ):
            raise ValueError("Invalid publication key")
        new = row.get("new_public_docket")
        if new is not None:
            evidence = new["evidence"]
            expected = (
                f"https://www.supremecourt.gov/search.aspx?filename=/docket/docketfiles/html/public/{identity.lower()}.html"
            )
            if (new["number"] != identity or not HEX_64.fullmatch(new["sha256"])
                    or evidence not in {expected, row["source"]}
                    or (evidence == row["source"] and (
                        not row["docket"].startswith("D-") or "ATTORNEY DISCIPLINE" not in transcript.splitlines()
                        or new["sha256"] != row["original_sha256"]
                    ))):
                raise ValueError("New docket lacks a verified public identity")
        docket_day = (identity, filed)
        if docket_day in identities or row["key"] in keys or row["sha1"] in hashes:
            raise ValueError("Published order identities repeat within the batch")
        keys.add(row["key"])
        identities.add(docket_day)
        hashes.add(row["sha1"])
    return rows


def resolve(row, lock):
    identity = docket_identity(row["docket"])
    if lock:
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", ["scotus:" + identity])
    search = Docket.objects.filter(court_id="scotus").filter(
        Q(docket_number__in=row["aliases"]) | Q(docket_number_raw__in=row["aliases"])
    ).order_by("id")
    family = list(search.select_for_update() if lock else search)
    if any(docket.blocked is not False or docket.date_blocked is not None for docket in family):
        return None, None, "policy_held"
    if len(family) > 1:
        return None, None, "ambiguous_docket"
    docket = family[0] if family else None
    if docket:
        if ANONYMOUS.search(row["caption"]) and (
            " ".join((docket.case_name or "").upper().split()) != " ".join(row["caption"].upper().split())
        ):
            return None, None, "policy_held"
        dated = OpinionCluster.objects.filter(docket=docket, date_filed=row["date"])
        if dated.exists():
            if dated.count() != 1:
                return None, None, "existing_opinion_conflict"
            cluster = dated.get()
            if cluster.blocked is not False or cluster.date_blocked is not None:
                return None, None, "policy_held"
            matches = list(Opinion.objects.filter(cluster=cluster, main_version_id=None)[:2])
            if len(matches) == 1:
                opinion = matches[0]
                if (opinion.sha1 == row["sha1"] and opinion.download_url == row["source"]
                        and opinion.plain_text == row["transcript"] and opinion.local_path
                        and not Opinion.objects.filter(sha1=row["sha1"]).exclude(pk=opinion.pk).exists()):
                    return docket, opinion, "exact_existing"
            return None, None, "existing_opinion_conflict"
        if Opinion.objects.filter(sha1=row["sha1"]).exists():
            return None, None, "existing_opinion_conflict"
        return docket, None, "ready"
    if Opinion.objects.filter(sha1=row["sha1"]).exists():
        return None, None, "existing_opinion_conflict"
    # Avoid creating a second record if another intake normalized the same
    # public docket with punctuation outside our supported search aliases.
    normalized = {re.sub(r"[^A-Z0-9]", "", alias.upper()) for alias in row["aliases"]}
    variants = sorted(normalized | {"NO" + alias for alias in normalized})
    with connection.cursor() as cursor:
        cursor.execute(
            """SELECT EXISTS (
                 SELECT 1 FROM search_docket WHERE court_id=%s AND (
                   regexp_replace(upper(coalesce(docket_number,'')), '[^A-Z0-9]', '', 'g')=ANY(%s)
                   OR regexp_replace(upper(coalesce(docket_number_raw,'')), '[^A-Z0-9]', '', 'g')=ANY(%s)
                 ))""",
            ["scotus", variants, variants],
        )
        if cursor.fetchone()[0]:
            return None, None, "docket_identity_conflict"
    return None, None, "ready" if row.get("new_public_docket") else "unverified_new_docket"


def check_docket_sequence():
    with connection.cursor() as cursor:
        cursor.execute(
            """SELECT count(*) FROM pg_sequences WHERE schemaname = 'public'
            AND sequencename = 'search_docket_id_seq' AND increment_by = -1
            AND min_value = %s AND max_value = 2147483647 AND NOT cycle""",
            [NATIVE_ID_FLOOR],
        )
        if cursor.fetchone()[0] != 1:
            raise ValueError("The native docket identity range is not configured")


def save_order(row, court, docket):
    number = docket.docket_number if docket else row["new_public_docket"]["number"]
    item = {
        "case_names": row["caption"],
        "docket_numbers": number,
        "case_dates": date.fromisoformat(row["date"]),
        "date_filed_is_approximate": False,
        "precedential_statuses": PRECEDENTIAL_STATUS.RELATING_TO,
        "blocked_statuses": False,
        "cluster_source": ClusterSources.DIRECT_COURT_INPUT,
        "disposition": row["disposition"],
        "download_urls": row["source"],
        "types": Opinion.LEAD,
    }
    assigned, opinions, cluster, citations, info = make_objects(
        item, court, [(item, row["transcript"].encode(), row["sha1"])], resolved_docket=docket
    )
    if (assigned.pk != (docket.pk if docket else None) or assigned.docket_number != number
            or assigned.blocked is not False or assigned.date_blocked is not None
            or len(opinions) != 1 or not opinions[0].local_path):
        raise ValueError("Native writer returned a conflicting public identity")
    opinion = opinions[0]
    opinion.plain_text = row["transcript"]
    save_everything({
        "docket": assigned, "opinions": opinions, "cluster": cluster,
        "citations": citations, "originating_court_information": info,
    })
    if (min(opinion.pk, cluster.pk) < NATIVE_ID_FLOOR or (docket is None and assigned.pk < NATIVE_ID_FLOOR)
            or cluster.docket_id != assigned.pk or opinion.cluster_id != cluster.pk
            or cluster.blocked is not False or cluster.date_blocked is not None):
        raise ValueError("Native order left the verified public identity range")
    return assigned, opinion


class Command(BaseCommand):
    help = "Reconcile or apply verified public Supreme Court order transcripts."

    def add_arguments(self, parser):
        parser.add_argument("--batch", required=True)
        parser.add_argument("--apply", action="store_true")

    def handle(self, *args, **options):
        apply = options["apply"]
        try:
            if options["batch"] == "-":
                data = sys.stdin.buffer.read(MAX_BYTES + 1)
            else:
                with Path(options["batch"]).open("rb") as stream:
                    data = stream.read(MAX_BYTES + 1)
            rows = load_batch(data)
            court = Court.objects.get(pk="scotus", in_use=True)
            if apply:
                check_identity_sequence()
                if any(row.get("new_public_docket") for row in rows):
                    check_docket_sequence()
            self.stdout.write(json.dumps({"event":"preflight", "applying":apply, "count":len(rows)}))
            for row in rows:
                with transaction.atomic():
                    if not apply:
                        with connection.cursor() as cursor:
                            cursor.execute("SET TRANSACTION READ ONLY")
                    docket, opinion, status = resolve(row, apply)
                    if status == "ready" and apply:
                        docket, opinion = save_order(row, court, docket)
                        status = "created"
                    result = {"event":"filing", "status":status}
                    result.update({key:row[key] for key in ("key","docket","date","source","sha1")})
                    if opinion:
                        result.update(opinion_id=opinion.pk, cluster_id=opinion.cluster_id, docket_id=docket.pk)
                self.stdout.write(json.dumps(result))
        except (KeyError, TypeError, ValueError, OSError) as error:
            raise CommandError(str(error)) from error
