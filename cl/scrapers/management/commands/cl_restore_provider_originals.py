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
from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand
from juriscraper.lib.exceptions import InvalidDocumentError

from cl.scrapers.management.commands.cl_scrape_opinions import (
    ARCHIVE_PDF_HEADER_BYTES,
    QUALIFIED_ARCHIVE_PDF_MAX_BYTES,
    ArchiveOriginal,
    Command as OpinionScraper,
)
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


def restore_candidate(s3, bucket, opinion_id, path, digest, *, verify_only=False):
    is_federal_archive = path.startswith("recap/")
    if not is_federal_archive and not re.fullmatch(r"pdf/[0-9]{4}/[0-9]{2}/[0-9]{2}/[^/\\\x00-\x1f]+[.]pdf", path, re.I):
        return "unsupported_path"
    if not re.fullmatch(r"[0-9a-f]{40}", digest):
        return "unverified_digest"
    # Check exact ownership before fetching. The native writer repeats this
    # query before saving, including the dated index-private distinction.
    references = list(Opinion.objects.filter(local_path=path).values_list(
        "pk", "sha1", "cluster__blocked", "cluster__date_blocked",
        "cluster__docket__blocked", "cluster__docket__date_blocked", "main_version_id",
    )[:2])
    if len(references) != 1 or references[0][:2] != (opinion_id, digest):
        return "identity_unverified"
    _, _, blocked, date_blocked, docket_blocked, docket_date, main_version = references[0]
    if (blocked != (date_blocked is not None) or docket_blocked is not False
            or docket_date is not None or main_version is not None):
        return "held"
    original = ArchiveOriginal(opinion_id, digest, path, None, date_blocked)
    try:
        if is_federal_archive:
            OpinionScraper.check_archive_original_paths([original], digest)
        if default_storage.exists(path):
            with default_storage.open(path, "rb") as stored:
                matches_header = OpinionScraper.archive_pdf_header_matches(
                    [original], stored.read(ARCHIVE_PDF_HEADER_BYTES),
                )
            if matches_header and OpinionScraper.stored_archive_digest_matches(path, digest):
                return "already_present"
            return "existing_digest_mismatch"
        if verify_only:
            return "awaiting_verified_original"
        response = s3.get_object(Bucket=bucket, Key=path)
        with closing(response["Body"]) as body:
            if response["ContentLength"] > QUALIFIED_ARCHIVE_PDF_MAX_BYTES:
                return "object_too_large"
            content = body.read(QUALIFIED_ARCHIVE_PDF_MAX_BYTES + 1)
        if len(content) > QUALIFIED_ARCHIVE_PDF_MAX_BYTES:
            return "object_too_large"
    except InvalidDocumentError:
        return "native_guard_refused"
    except (BotoCoreError, ClientError):
        return "provider_read_failed"
    except OSError:
        return "storage_failed"

    try:
        OpinionScraper.restore_archive_original([original], content)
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
