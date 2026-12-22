"""Restore exact provider originals in the isolated source engine."""

import json
import os
import re
import sys
from contextlib import closing
from time import monotonic

import boto3
from asgiref.sync import async_to_sync
from botocore import UNSIGNED
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand
from django.db import transaction
from django.db.models import Q
from httpx import HTTPError
from juriscraper.lib.exceptions import InvalidDocumentError

from cl.scrapers.management.commands.cl_scrape_opinions import (
    ARCHIVE_PDF_HEADER_BYTES,
    LARGE_ARCHIVE_WITNESS_MAX_BYTES,
    ArchiveOriginal,
    Command as OpinionScraper,
)
from cl.lib.crypto import sha1
from cl.lib.microservice_utils import microservice
from cl.lib.recap_utils import get_bucket_name, get_document_filename
from cl.scrapers.utils import get_extension
from cl.search.cluster_sources import ClusterSources
from cl.search.models import Court, Docket, Opinion, RECAPDocument


def restore_originals(candidates, bucket, *, deadline):
    if not candidates:
        return {"overall": "pass", "candidate_count": 0, "counts": {}, "open": []}
    s3 = None
    if bucket and any(len(row) == 3 for row in candidates):
        s3 = boto3.client("s3", config=Config(
            signature_version=UNSIGNED, connect_timeout=5, read_timeout=10,
            retries={"total_max_attempts": 1},
        ))
    counts = {}
    unresolved = []
    for opinion_id, path, digest, *mode in candidates:
        if mode and (len(mode) != 1 or mode[0] is not True):
            status = "invalid_recovery_mode"
        elif monotonic() >= deadline:
            status = "deferred"
        elif not mode and s3 is None:
            status = "bucket_unconfigured"
        else:
            status = restore_candidate(s3, bucket, opinion_id, path, digest, verify_only=bool(mode))
        counts[status] = counts.get(status, 0) + 1
        if status not in {"restored", "already_present"}:
            unresolved.append({"opinion_id": opinion_id, "status": status})
    return {"overall": "not_passed" if unresolved else "pass",
            "candidate_count": len(candidates), "counts": counts, "open": unresolved}


def verified_version_lineage(pk, cluster_id, path, parent, parent_cluster,
                             parent_version, parent_path):
    """Verify a same-cluster, acyclic native edition chain without altering it."""
    seen = {pk}
    while parent is not None:
        if parent in seen or parent_cluster != cluster_id or (
                path is not None and parent_path == path):
            return False
        seen.add(parent)
        if parent_version is None:
            return True
        parent = parent_version
        reference = Opinion.objects.filter(pk=parent).values_list(
            "cluster_id", "main_version_id", "local_path",
        ).first()
        if not isinstance(reference, tuple) or len(reference) != 3:
            return False
        parent_cluster, parent_version, parent_path = reference
    return True


def verified_original_references(opinion_id, path, digest):
    references = list(Opinion.objects.filter(local_path=path).values_list(
        "pk", "sha1", "cluster__blocked", "cluster__date_blocked",
        "cluster__docket__blocked", "cluster__docket__date_blocked", "main_version_id",
        "cluster_id", "main_version__cluster_id", "main_version__main_version_id",
        "main_version__local_path", "cluster__source",
    ))
    if (not any(row[:2] == (opinion_id, digest) for row in references)
            or any(row[1] != digest for row in references)):
        return "identity_unverified", [], {}
    originals = []
    versions = {}
    for (pk, _, blocked, date_blocked, docket_blocked, docket_date, main_version,
         cluster_id, parent_cluster, parent_version, parent_path, source) in references:
        if (blocked != (date_blocked is not None)
                or docket_blocked != (docket_date is not None)):
            return "held", [], {}
        if docket_blocked and not (ClusterSources.COURT_WEBSITE in source
                                   or ClusterSources.RECAP in source):
            return "held", [], {}
        if main_version is not None and not verified_version_lineage(
            pk, cluster_id, path, main_version, parent_cluster,
            parent_version, parent_path,
        ):
            return "held", [], {}
        originals.append(ArchiveOriginal(pk, digest, path, None, date_blocked))
        versions[pk] = (main_version, docket_blocked, docket_date, source)
    return None, originals, versions



def verified_federal_source_original(path, originals, *, docket_index_flagged=False):
    if OpinionScraper.is_federal_archive_original(path, originals):
        return True
    # The native current-edition helper requires the cluster to have RECAP as
    # its sole source. A public original can survive a source merge, including
    # on the current edition, while retaining the exact federal docket and path.
    if len(originals) != 1:
        return False
    match = re.fullmatch(
        r"recap/[^/]+/gov[.]uscourts[.][a-z0-9]+[.][0-9]+[.]([1-9][0-9]*)[.]0"
        r"(_[0-9]+)?[.]pdf", path,
    )
    if match is None:
        return False
    opinion = Opinion.objects.select_related("cluster__docket__court").filter(pk=originals[0].pk).first()
    if opinion is None:
        return False
    docket = opinion.cluster.docket
    source = opinion.cluster.source
    merged_source = source != ClusterSources.RECAP
    flagged_docket = docket_index_flagged and docket.blocked and docket.date_blocked is not None
    bankruptcy = docket.court.jurisdiction == Court.FEDERAL_BANKRUPTCY
    if (not (merged_source or flagged_docket or bankruptcy) or ClusterSources.RECAP not in source
            or docket.court.jurisdiction not in (Court.FEDERAL_DISTRICT, Court.FEDERAL_BANKRUPTCY)
            or not re.fullmatch(r"[1-9][0-9]*", docket.pacer_case_id or "")):
        return False
    bucket = get_bucket_name(docket.court_id, docket.pacer_case_id)
    filename = get_document_filename(docket.court_id, docket.pacer_case_id, match[1], 0)
    if match[2]:
        filename = filename.removesuffix(".pdf") + match[2] + ".pdf"
    aliases = Docket.objects.filter(court_id=docket.court_id, pacer_case_id=docket.pacer_case_id)
    if flagged_docket:
        # Consistent crawler flags are recorded publication metadata. Inconsistent
        # alias metadata still prevents restoration to a shared original path.
        held_alias = aliases.filter(Q(blocked=True, date_blocked__isnull=True)
                                    | Q(blocked=False, date_blocked__isnull=False)).exists()
    else:
        held_alias = aliases.filter(Q(blocked=True) | Q(date_blocked__isnull=False)).exists()
    return (path == f"recap/{bucket}/{filename}" and not held_alias
            and not RECAPDocument.objects.filter(filepath_local=path).exists())



def verified_prefixed_pdf(content):
    # Preserve the original bytes, including a publisher's leading preamble.
    # The native PDF service must recognize the entire document and count pages.
    if not 0 < content[:ARCHIVE_PDF_HEADER_BYTES].find(b"%PDF-"):
        return False
    try:
        if get_extension(content) != ".pdf":
            return False
        response = async_to_sync(microservice)(service="page-count", file=content, file_type="pdf")
        pages = response.json()
    except (HTTPError, ValueError):
        return False
    return response.status_code == 200 and type(pages) is int and pages > 0


@transaction.atomic
def restore_distinct_original(s3, bucket, opinion_id, path, digest, *, is_html):
    """Separate a proven two-edition native filename collision without overwriting either edition."""
    if not default_storage.exists(path):
        return "identity_unverified"
    references = list(Opinion.objects.select_for_update(of=("self",)).filter(
        Q(local_path=path) | Q(pk=opinion_id),
    ).select_related("cluster__docket", "main_version").order_by("pk"))
    target = next((row for row in references if row.pk == opinion_id and row.sha1 == digest), None)
    if target is None or len(references) != 2:
        return "identity_unverified"
    other = next(row for row in references if row.pk != target.pk)
    if (other.local_path.name != path or other.sha1 == digest
            or not re.fullmatch(r"[0-9a-f]{40}", other.sha1)
            or ClusterSources.COURT_WEBSITE not in target.cluster.source
            or RECAPDocument.objects.filter(filepath_local=path).exists()):
        return "identity_unverified"
    for row in references:
        cluster = row.cluster
        if (cluster.blocked != (cluster.date_blocked is not None)
                or cluster.docket.blocked or cluster.docket.date_blocked is not None
                or (row.main_version_id is not None and not verified_version_lineage(
                    row.pk, row.cluster_id, None, row.main_version_id,
                    row.main_version.cluster_id, row.main_version.main_version_id,
                    row.main_version.local_path.name,
                ))):
            return "held"
    field = target.local_path.field
    extension = "html" if is_html else "pdf"
    destination = field.generate_filename(target, f"provider-original-{target.pk}-{digest}.{extension}")
    limit = OpinionScraper.archive_original_byte_limit(path)
    if not OpinionScraper.stored_archive_digest_matches(path, other.sha1, limit=limit):
        return "identity_unverified"
    if target.local_path.name == destination:
        return ("already_present" if OpinionScraper.stored_archive_digest_matches(destination, digest, limit=limit)
                else "existing_digest_mismatch")
    if (target.local_path.name != path or Opinion.objects.filter(local_path=destination).exists()
            or RECAPDocument.objects.filter(filepath_local=destination).exists()):
        return "identity_unverified"
    response = s3.get_object(Bucket=bucket, Key=path)
    with closing(response["Body"]) as body:
        if response["ContentLength"] > limit:
            return "object_too_large"
        content = body.read(limit + 1)
    if len(content) > limit or sha1(content) != digest:
        return "native_guard_refused"
    if is_html:
        valid = get_extension(content) == ".html"
    else:
        valid = content.startswith(b"%PDF-") or verified_prefixed_pdf(content)
    if not valid:
        return "native_guard_refused"
    if not default_storage.exists(destination):
        if default_storage.save(destination, ContentFile(content), max_length=field.max_length) != destination:
            return "native_guard_refused"
    if not OpinionScraper.stored_archive_digest_matches(destination, digest, limit=limit):
        return "existing_digest_mismatch"
    if not OpinionScraper.stored_archive_digest_matches(path, other.sha1, limit=limit):
        return "existing_digest_mismatch"
    updated = Opinion.objects.filter(pk=target.pk, local_path=path, sha1=digest).update(local_path=destination)
    return "restored" if updated == 1 else "identity_unverified"



def stored_original_matches(path, digest, originals, *, is_html, limit):
    with default_storage.open(path, "rb") as stored:
        if is_html:
            matches_header = get_extension(stored.read(limit + 1)) == ".html"
        else:
            header = stored.read(ARCHIVE_PDF_HEADER_BYTES)
            matches_header = OpinionScraper.archive_pdf_header_matches(originals, header)
            if not matches_header and 0 < header.find(b"%PDF-"):
                content = header + stored.read(limit + 1 - len(header))
                matches_header = (len(content) <= limit and sha1(content) == digest
                                  and verified_prefixed_pdf(content))
    return matches_header and OpinionScraper.stored_archive_digest_matches(
        path, digest, limit=limit,
    )


def verified_existing_cross_cluster_original(opinion_id, path, digest, *, is_html):
    """Verify two stored public editions without treating the alias as a writeable lineage."""
    if not default_storage.exists(path):
        return False
    references = list(Opinion.objects.filter(local_path=path).select_related(
        "cluster__docket", "main_version__cluster__docket",
    )[:2])
    if len(references) != 1:
        return False
    target = references[0]
    parent = target.main_version
    if (target.pk != opinion_id or target.sha1 != digest or parent is None
            or target.cluster_id == parent.cluster_id or parent.main_version_id is not None
            or target.type != parent.type):
        return False
    cluster, prior = target.cluster, parent.cluster
    docket, prior_docket = cluster.docket, prior.docket
    parent_path = parent.local_path.name
    if (not parent_path or parent_path == path
            or not cluster.case_name or cluster.case_name != prior.case_name
            or cluster.date_filed is None or cluster.date_filed != prior.date_filed
            or not docket.docket_number or docket.docket_number != prior_docket.docket_number
            or docket.court_id != prior_docket.court_id
            or ClusterSources.COURT_WEBSITE not in cluster.source
            or ClusterSources.COURT_WEBSITE not in prior.source
            or cluster.blocked != (cluster.date_blocked is not None)
            or docket.blocked != (docket.date_blocked is not None)
            or RECAPDocument.objects.filter(filepath_local__in=(path, parent_path)).exists()):
        return False
    # A terminal parent must independently pass the ordinary storage-only guard.
    if restore_candidate(None, None, parent.pk, parent_path, parent.sha1,
                         verify_only=True) != "already_present":
        return False
    limit = (OpinionScraper.archive_original_byte_limit(path) if is_html
             else LARGE_ARCHIVE_WITNESS_MAX_BYTES)
    originals = [ArchiveOriginal(target.pk, digest, path, None, cluster.date_blocked)]
    return stored_original_matches(path, digest, originals, is_html=is_html, limit=limit)


def restore_candidate(s3, bucket, opinion_id, path, digest, *, verify_only=False):
    is_federal_archive = path.startswith("recap/")
    is_html = bool(re.fullmatch(r"html/[0-9]{4}/[0-9]{2}/[0-9]{2}/[^/\\\x00-\x1f]+[.]html", path, re.I))
    is_pdf = bool(re.fullmatch(r"pdf/[0-9]{4}/[0-9]{2}/[0-9]{2}/[^/\\\x00-\x1f]+[.]pdf", path, re.I))
    if not (is_federal_archive or is_html or is_pdf):
        return "unsupported_path"
    if not re.fullmatch(r"[0-9a-f]{40}", digest):
        return "unverified_digest"
    status, originals, versions = verified_original_references(opinion_id, path, digest)
    if status:
        if status == "held" and (is_html or is_pdf):
            try:
                if verified_existing_cross_cluster_original(
                    opinion_id, path, digest, is_html=is_html,
                ):
                    return "already_present"
            except (InvalidDocumentError, OSError):
                return status
        if (status == "identity_unverified" and not verify_only and (is_html or is_pdf)
                and default_storage.exists(path)):
            try:
                return restore_distinct_original(s3, bucket, opinion_id, path, digest, is_html=is_html)
            except (BotoCoreError, ClientError):
                return "provider_read_failed"
            except OSError:
                return "storage_failed"
        return status
    versioned = any(parent is not None for parent, _, _, _ in versions.values())
    docket_index_flagged = any(blocked for _, blocked, _, _ in versions.values())
    merged_federal_archive = is_federal_archive and any(
        ClusterSources.RECAP in source and source != ClusterSources.RECAP
        for _, _, _, source in versions.values()
    )
    bankruptcy_archive = is_federal_archive and Opinion.objects.filter(
        pk=opinion_id, cluster__docket__court__jurisdiction=Court.FEDERAL_BANKRUPTCY,
    ).exists()
    limit = (LARGE_ARCHIVE_WITNESS_MAX_BYTES if is_pdf and versioned
             else OpinionScraper.archive_original_byte_limit(path))
    try:
        if is_federal_archive:
            if versioned or docket_index_flagged or bankruptcy_archive or merged_federal_archive:
                if not verified_federal_source_original(path, originals, docket_index_flagged=docket_index_flagged):
                    return "native_guard_refused"
            else:
                OpinionScraper.check_archive_original_paths(originals, digest)
        if default_storage.exists(path):
            if stored_original_matches(path, digest, originals, is_html=is_html, limit=limit):
                return "already_present"
            return "existing_digest_mismatch"
        if verify_only:
            return "awaiting_verified_original"
        response = s3.get_object(Bucket=bucket, Key=path)
        with closing(response["Body"]) as body:
            if response["ContentLength"] > limit:
                return "object_too_large"
            content = body.read(limit + 1)
        if len(content) > limit:
            return "object_too_large"
    except InvalidDocumentError:
        return "native_guard_refused"
    except (BotoCoreError, ClientError):
        return "provider_read_failed"
    except OSError:
        return "storage_failed"

    try:
        guarded_storage = (
            is_html or versioned or docket_index_flagged or bankruptcy_archive
            or merged_federal_archive
        )
        prefixed_current = False
        if (
            not guarded_storage
            and 0 < content[:ARCHIVE_PDF_HEADER_BYTES].find(b"%PDF-")
            and not OpinionScraper.archive_pdf_header_matches(originals, content)
        ):
            if sha1(content) != digest or not verified_prefixed_pdf(content):
                return "native_guard_refused"
            prefixed_current = True
        if guarded_storage or prefixed_current:
            # Current merged federal originals and valid prefixed PDFs retain
            # their exact original bytes through the same guarded storage path
            # used for historical versions.
            matches_header = (
                get_extension(content) == ".html" if is_html
                else OpinionScraper.archive_pdf_header_matches(originals, content)
            )
            if sha1(content) != digest:
                return "native_guard_refused"
            if not matches_header and not is_html:
                matches_header = prefixed_current or verified_prefixed_pdf(content)
            if not matches_header:
                return "native_guard_refused"
            status, refreshed, refreshed_versions = verified_original_references(opinion_id, path, digest)
            if (status or refreshed_versions != versions
                    or set(refreshed) != set(originals)):
                return status or "identity_unverified"
            if is_federal_archive and not verified_federal_source_original(
                    path, refreshed, docket_index_flagged=docket_index_flagged):
                return "native_guard_refused"
            if not default_storage.exists(path):
                if default_storage.save(path, ContentFile(content)) != path:
                    return "native_guard_refused"
            if not OpinionScraper.stored_archive_digest_matches(path, digest, limit=limit):
                return "existing_digest_mismatch"
        else:
            OpinionScraper.restore_archive_original(originals, content)
    except InvalidDocumentError:
        return "native_guard_refused"
    except OSError:
        return "storage_failed"
    return "restored"


class Command(BaseCommand):
    help = "Restore exact provider originals or verify existing originals supplied on stdin."

    def handle(self, *args, **options):
        return json.dumps(restore_originals(
            [json.loads(line) for line in sys.stdin],
            os.environ.get("LITIGUS_PROVIDER_STORAGE_BUCKET"),
            deadline=monotonic() + 180,
        ))
