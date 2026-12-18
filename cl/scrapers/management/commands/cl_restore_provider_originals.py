"""Restore exact provider originals in the isolated source engine."""

import json
import os
import re
import sys
from contextlib import closing
from time import monotonic

import boto3
from botocore import UNSIGNED
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand
from juriscraper.lib.exceptions import InvalidDocumentError

from cl.scrapers.management.commands.cl_scrape_opinions import (
    ARCHIVE_PDF_HEADER_BYTES,
    ArchiveOriginal,
    Command as OpinionScraper,
)
from cl.lib.crypto import sha1
from cl.scrapers.utils import get_extension
from cl.search.models import Opinion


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


def verified_original_references(opinion_id, path, digest):
    references = list(Opinion.objects.filter(local_path=path).values_list(
        "pk", "sha1", "cluster__blocked", "cluster__date_blocked",
        "cluster__docket__blocked", "cluster__docket__date_blocked", "main_version_id",
    ))
    if (not any(row[:2] == (opinion_id, digest) for row in references)
            or any(row[1] != digest for row in references)):
        return "identity_unverified", []
    originals = []
    for pk, _, blocked, date_blocked, docket_blocked, docket_date, main_version in references:
        if (blocked != (date_blocked is not None) or docket_blocked is not False
                or docket_date is not None or main_version is not None):
            return "held", []
        originals.append(ArchiveOriginal(pk, digest, path, None, date_blocked))
    return None, originals


def restore_candidate(s3, bucket, opinion_id, path, digest, *, verify_only=False):
    is_federal_archive = path.startswith("recap/")
    is_html = bool(re.fullmatch(r"html/[0-9]{4}/[0-9]{2}/[0-9]{2}/[^/\\\x00-\x1f]+[.]html", path, re.I))
    is_pdf = bool(re.fullmatch(r"pdf/[0-9]{4}/[0-9]{2}/[0-9]{2}/[^/\\\x00-\x1f]+[.]pdf", path, re.I))
    if not (is_federal_archive or is_html or is_pdf):
        return "unsupported_path"
    if not re.fullmatch(r"[0-9a-f]{40}", digest):
        return "unverified_digest"
    status, originals = verified_original_references(opinion_id, path, digest)
    if status:
        return status
    limit = OpinionScraper.archive_original_byte_limit(path)
    try:
        if is_federal_archive:
            OpinionScraper.check_archive_original_paths(originals, digest)
        if default_storage.exists(path):
            with default_storage.open(path, "rb") as stored:
                if is_html:
                    matches_header = get_extension(stored.read(limit + 1)) == ".html"
                else:
                    matches_header = OpinionScraper.archive_pdf_header_matches(
                        originals, stored.read(ARCHIVE_PDF_HEADER_BYTES),
                    )
            if matches_header and OpinionScraper.stored_archive_digest_matches(path, digest, limit=limit):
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
        if is_html:
            if sha1(content) != digest or get_extension(content) != ".html":
                return "native_guard_refused"
            status, refreshed = verified_original_references(opinion_id, path, digest)
            if status or {(r.pk, r.index_private_since) for r in refreshed} != {(r.pk, r.index_private_since) for r in originals}:
                return status or "identity_unverified"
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
