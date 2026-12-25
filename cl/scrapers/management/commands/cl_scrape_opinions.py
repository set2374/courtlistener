import json
import os
import re
import signal
import sys
import time
import traceback
from collections import Counter
import unicodedata
from datetime import date, timedelta
from functools import cache
from io import BytesIO
from itertools import chain
from pathlib import Path
from stat import S_ISREG
from types import ModuleType
from typing import Any, Literal, NamedTuple
from urllib.parse import unquote, urlsplit, urlunsplit

import httpx
from socksio.exceptions import ProtocolError as SocksProtocolError
from asgiref.sync import async_to_sync, sync_to_async
from courts_db import find_court_by_id
from django.core.files.base import ContentFile
from django.core.files.storage import default_storage
from django.core.management.base import CommandError
from django.db import transaction
from django.db.models import F, Q, Value
from django.db.models.functions import Length, Replace, Substr, Trim
from django.utils.encoding import force_bytes
from django.utils.html import strip_tags
from juriscraper.lib.exceptions import BadContentError, InvalidDocumentError
from juriscraper.lib.importer import build_module_list
from juriscraper.lib.string_utils import CaseNameTweaker, harmonize
from sentry_sdk import capture_exception

from cl import settings
from cl.lib.command_utils import ScraperCommand, logger
from cl.lib.crypto import sha1, sha256
from cl.lib.decorators import retry
from cl.lib.microservice_utils import microservice
from cl.lib.privacy_tools import anonymize, set_blocked_status
from cl.lib.recap_utils import get_bucket_name, get_document_filename
from cl.lib.string_utils import trunc
from cl.people_db.lookup_utils import lookup_judges_by_messy_str
from cl.scrapers import ca4_editions, ca5_editions, ca7_editions
from cl.scrapers.DupChecker import DupChecker
from cl.scrapers.exceptions import (
    ConsecutiveDuplicatesError,
    SingleDuplicateError,
)
from cl.scrapers.tasks import (
    extract_opinion_content,
    find_citations_and_parentheticals_for_opinion_by_pks,
)
from cl.scrapers.utils import (
    check_duplicate_ingestion,
    get_child_court,
    get_extension,
    make_citation,
    save_response,
    signal_handler,
    update_or_create_docket,
    update_or_create_originating_court_information,
)
from cl.search.cluster_sources import ClusterSources
from cl.search.models import (
    Citation,
    Court,
    Docket,
    Opinion,
    OpinionCluster,
    OriginatingCourtInformation,
    RECAPDocument,
)

# for use in catching the SIGINT (Ctrl+4)
die_now = False
cnt = CaseNameTweaker()


class TransientOpinionSourceError(Exception):
    """An upstream court response that is safe to retry briefly."""


class DisconnectedOpinionDownload(Exception):
    """The court disconnected before returning an original."""


TRANSIENT_SOURCE_ERRORS = (httpx.TransportError, TransientOpinionSourceError)


DELAWARE_CCLD = re.compile(
    r"([A-Z][0-9]{2}C-[0-9]{2}-[0-9]{3})[ -]([A-Z]{3}) CCLD", re.I
)


MICHIGAN_CATALOGUE = "juriscraper.opinions.united_states.state.michigan_business_catalogue"
LEHIGH_SOURCE = "juriscraper.opinions.united_states.state.pactcompllehigh"
CONNECTICUT_BOARD_SOURCE = "juriscraper.opinions.united_states.state.connworkcompcom"
CONNECTICUT_BOARD_ARCHIVE_SOURCE = f"{CONNECTICUT_BOARD_SOURCE}_archive"
LEHIGH_ORIGINAL = re.compile(r"https://www[.]lccpa[.]org/opinions/PDFs/OPS[0-9]{2}/LCCPA_OP_[0-9]+[.]pdf")
CA4_SOURCE = "juriscraper.opinions.united_states.federal_appellate.ca4"
CAVC_RECENT_SOURCE = "juriscraper.opinions.united_states.federal_special.cavc_recent"
NM_COURT_MEMORANDUM_SOURCE = "juriscraper.opinions.united_states.state.nmctapp_court_memorandum"
CA10_ARCHIVE_SOURCE = "juriscraper.opinions.united_states.federal_appellate.ca10_archive"
QUALIFIED_ARCHIVE_PDF_MAX_BYTES = 16 * 1024 * 1024
LARGE_ARCHIVE_WITNESS_MAX_BYTES = 25_000_000
ARCHIVE_PDF_HEADER_BYTES = 512


CA9_SOURCES = frozenset(
    f"juriscraper.opinions.united_states.federal_appellate.ca9_{suffix}"
    for suffix in ("p", "u", "catalogue_p", "catalogue_u")
)
CA9_CATALOGUE_EXTRACTION_MODULES = {
    f"juriscraper.opinions.united_states.federal_appellate.ca9_catalogue_{suffix}":
    f"juriscraper.opinions.united_states.federal_appellate.ca9_{suffix}"
    for suffix in ("p", "u")
}
CA9_DECISION_URL = re.compile(
    r"https://cdn\.ca9\.uscourts\.gov/datastore/(?P<stream>opinions|memoranda)/"
    r"(?P<day>[0-9]{4}/[0-9]{2}/[0-9]{2})/"
    r"(?P<docket>[0-9]{2}-[0-9]+)(?P<edition>_[A-Za-z0-9_-]+)?\.pdf"
)
CA9_DOCKET = re.compile(r"[0-9]{2}-[0-9]+")
CA9_DOCKET_LIST = r"[0-9]{2}-[0-9]+(?:[ \t]*(?:&|,|and)[ \t]*[0-9]{2}-[0-9]+)*"
CA9_CAPTION_DOCKETS = re.compile(
    rf"(?m)(?:^|[ \t]{{2,}})(?P<label>Nos?)\.[ \t]+(?P<numbers>{CA9_DOCKET_LIST})"
)
CA9_CONTINUATION_DOCKETS = re.compile(rf"{CA9_DOCKET_LIST}[ \t]*")
CA9_COUNSEL = re.compile(
    r"(?ms)^[ \t]*COUNSEL[ \t]*\n(?P<entries>.{1,4000}?)"
    r"(?=^[ \t]*(?:OPINION|ORDER)[ \t]*$)"
)


def ca9_companion_urls(text, published, filed):
    """Read only the appellate docket column in the official PDF caption."""
    # A panel line can begin the next PDF page after a consolidated caption.
    caption = "\n".join(text[:8500].split("\f")[:4])
    heading = " ".join(caption[:1200].split()).upper()
    if not all(
        phrase in heading
        for phrase in ("UNITED STATES COURT OF APPEALS", "FOR THE NINTH CIRCUIT")
    ):
        raise InvalidDocumentError("Ninth Circuit decision lacks its court heading")
    if ("NOT FOR PUBLICATION" in heading) != (published["stream"] == "memoranda"):
        raise InvalidDocumentError("Ninth Circuit decision conflicts with its publication stream")
    boundary = re.search(r"(?mi)^[ \t]*Before:", caption)
    if not boundary:
        raise InvalidDocumentError(
            "Ninth Circuit decision lacks its cover panel line"
        )
    caption = caption[:boundary.start()]
    date_stamp = (
        rf"\bFILED\b[\s\S]{{0,120}}?\b(?:{filed:%B}|{filed:%b})\.?\s+"
        rf"0?{filed.day},?\s+{filed.year}\b"
    )
    if not re.search(date_stamp, caption, re.IGNORECASE):
        raise InvalidDocumentError(
            "Ninth Circuit decision lacks its published filing date"
        )
    docket_numbers = set()
    for found in CA9_CAPTION_DOCKETS.finditer(caption):
        docket_numbers.update(CA9_DOCKET.findall(found["numbers"]))
        if found["label"] != "Nos":
            continue
        line_end = caption.find("\n", found.end())
        if line_end < 0 or caption[found.end():line_end].strip():
            continue
        # A plural caption can continue in the same right-hand docket column.
        # Require adjacent, aligned lines containing only appellate docket numbers.
        column = found.start("numbers") - caption.rfind("\n", 0, found.start("numbers")) - 1
        for line in caption[line_end + 1:].splitlines():
            if not line[column - 2:column].isspace():
                break
            continuation = CA9_CONTINUATION_DOCKETS.fullmatch(line[column:])
            if not continuation:
                break
            docket_numbers.update(CA9_DOCKET.findall(continuation[0]))
    if published["docket"] not in docket_numbers:
        raise InvalidDocumentError("Ninth Circuit decision lacks its published appellate docket")
    if published["edition"]:
        # Separate orders may share an appellate docket and filing day.
        return {published[0]}
    source = "https://cdn.ca9.uscourts.gov/datastore"
    return {
        f"{source}/{published['stream']}/{published['day']}/{docket}.pdf"
        for docket in docket_numbers
    }


def ca9_decision_text(text):
    """Compare an entire decision, disregarding a separately headed counsel list."""
    # The court may correct its list of appearances without reissuing the decision.
    # Keep the rest of the rendering, including the summary and every opinion.
    text = CA9_COUNSEL.sub("COUNSEL\n", text, count=1)
    # PDF text extraction splits words differently when the court re-renders the
    # same decision, so whitespace carries no meaning here; every other character does.
    return "".join(unicodedata.normalize("NFKC", text).split())


def read_edition_receipt(path):
    with open(
        path, encoding="utf-8",
        opener=lambda name, flags: os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK),
    ) as source:
        details = os.fstat(source.fileno())
        if (
            not S_ISREG(details.st_mode)
            or details.st_uid != 0 or details.st_mode & 0o022
            or details.st_size > 1024 * 1024
        ):
            raise ValueError("Edition receipt must be a bounded operator-owned file")
        return json.load(source)


@cache
def ca9_edition_receipts():
    """Load optional, operator-verified comparisons for the current sweep."""
    path = os.environ.get("LITIGUS_NATIVE_CA9_EDITION_RECEIPTS")
    if not path:
        return {}
    try:
        packet = read_edition_receipt(path)
        if packet.get("schema_version") != 1 or not isinstance(packet.get("editions"), dict):
            raise ValueError("Unrecognized edition receipt format")
        for url, receipt in packet["editions"].items():
            if (
                not CA9_DECISION_URL.fullmatch(url)
                or type(receipt.get("witness_id")) is not int
                or receipt["witness_id"] <= 0
                or not re.fullmatch(r"[0-9a-f]{40}", receipt.get("witness_sha1", ""))
                or any(
                    not re.fullmatch(r"[0-9a-f]{64}", receipt.get(field, ""))
                    for field in ("publisher_sha256", "witness_text_sha256", "comparison_sha256")
                )
            ):
                raise ValueError("Invalid Ninth Circuit edition receipt")
        return packet["editions"]
    except (AttributeError, OSError, TypeError, ValueError) as exc:
        raise InvalidDocumentError("Could not verify Ninth Circuit edition receipts") from exc


def read_distinct_order_groups(path, source, accepts_court, accepts_url):
    """Bind operator-reviewed distinct orders to their court, docket, day and bytes."""
    if not path:
        return {}
    by_url = {}
    try:
        packet = read_edition_receipt(path)
        if packet.get("schema_version") != 1 or not isinstance(packet.get("groups"), list):
            raise ValueError("Unrecognized edition receipt format")
        for group in packet["groups"]:
            court, docket = group["court_id"], group["docket"]
            filed = date.fromisoformat(group["date_filed"])
            originals = group["originals"]
            if (
                not accepts_court(court)
                or not isinstance(docket, str) or not docket.strip()
                or not isinstance(originals, list) or not 2 <= len(originals) <= 8
            ):
                raise ValueError("Invalid edition group")
            identities = {}
            subjects, hashes, digests = set(), set(), set()
            for original in originals:
                url, digest, checksum = (original[key] for key in ("url", "sha1", "sha256"))
                subject = " ".join(original["subject"].casefold().split())
                if (
                    not accepts_url(url)
                    or not re.fullmatch(r"[0-9a-f]{40}", digest)
                    or not re.fullmatch(r"[0-9a-f]{64}", checksum)
                    or not subject or subject in subjects or checksum in hashes or digest in digests
                    or url in identities or url in by_url
                ):
                    raise ValueError("Conflicting edition identities")
                subjects.add(subject)
                hashes.add(checksum)
                digests.add(digest)
                identities[url] = (digest, checksum)
            by_url.update({url: (court, docket, filed, identities) for url in identities})
        return by_url
    except (AttributeError, KeyError, OSError, TypeError, ValueError) as exc:
        raise InvalidDocumentError(f"Could not verify {source} edition receipts") from exc


@cache
def michigan_edition_receipts():
    return read_distinct_order_groups(
        os.environ.get("LITIGUS_NATIVE_MICHIGAN_EDITION_RECEIPTS"),
        "Michigan",
        re.compile(r"micirct(?:[1-9]|[1-5][0-9])").fullmatch,
        lambda url: url.startswith("https://www.courts.michigan.gov/"),
    )


@cache
def lehigh_edition_receipts():
    return read_distinct_order_groups(
        os.environ.get("LITIGUS_NATIVE_LEHIGH_EDITION_RECEIPTS"),
        "Lehigh",
        lambda court: court == "pactcompllehigh",
        LEHIGH_ORIGINAL.fullmatch,
    )

async def ca9_matches_edition_receipt(item, content, companion_urls):
    if item["precedential_statuses"] != "Published":
        return False
    receipt = ca9_edition_receipts().get(item["download_urls"])
    if not receipt or receipt["publisher_sha256"] != sha256(content):
        return False
    text = await Opinion.objects.filter(
        pk=receipt["witness_id"],
        sha1=receipt["witness_sha1"],
        download_url__in=companion_urls,
        cluster__docket__court_id="ca9",
        cluster__date_filed=item["case_dates"],
        cluster__precedential_status="Published",
        cluster__blocked=False,
        cluster__date_blocked__isnull=True,
        cluster__docket__blocked=False,
        cluster__docket__date_blocked__isnull=True,
        main_version__isnull=True,
    ).values_list("plain_text", flat=True).afirst()
    if not text or sha256(force_bytes(text)) != receipt["witness_text_sha256"]:
        return False
    logger.info(
        "Ninth Circuit publication edition verified by receipt: %s (%s)",
        item["download_urls"], receipt["comparison_sha256"],
    )
    return True


async def ca9_covered_by_companion(item, content, digest):
    if await Opinion.objects.filter(sha1=digest).aexists():
        return False  # Use the native content-hash duplicate path.
    published = CA9_DECISION_URL.fullmatch(item["download_urls"])
    if (
        not published or published["docket"] != item["docket_numbers"]
        or published["day"] != item["case_dates"].strftime("%Y/%m/%d")
    ):
        raise InvalidDocumentError("Unexpected Ninth Circuit decision URL")
    if not content.startswith(b"%PDF-"):
        raise InvalidDocumentError("Ninth Circuit original is not a PDF")
    with BytesIO(content) as original:
        extraction = await microservice("document-extract", file=original, file_type="pdf")
    extraction.raise_for_status()
    text = extraction.json().get("content")
    if not isinstance(text, str) or not text.strip():
        raise InvalidDocumentError("Ninth Circuit original has no extracted text")
    urls = ca9_companion_urls(text, published, item["case_dates"])
    if await ca9_matches_edition_receipt(item, content, urls):
        return True
    candidates = Opinion.objects.filter(
        download_url__in=urls,
        cluster__docket__court_id="ca9",
        cluster__date_filed=item["case_dates"],
        cluster__precedential_status=item["precedential_statuses"],
        main_version__isnull=True,
    ).values_list(
        "download_url", "cluster__docket__docket_number", "plain_text",
        "cluster__blocked", "cluster__date_blocked",
        "cluster__docket__blocked", "cluster__docket__date_blocked",
    )
    expected = ca9_decision_text(text)
    found_other_release = False
    async for url, docket, stored, *restrictions in candidates:
        found_other_release = True
        if (
            CA9_DECISION_URL.fullmatch(url)["docket"] == docket
            and not any(restrictions)
            and stored
            and ca9_decision_text(stored) == expected
        ):
            return True
    if found_other_release:
        raise InvalidDocumentError("Ninth Circuit companion original requires edition verification")
    return False


def delaware_ccld_docket_key(docket):
    match = DELAWARE_CCLD.fullmatch(docket or "")
    return tuple(part.upper() for part in match.groups()) if match else None


def archive_caption_words(caption):
    return tuple(re.findall(r"\w+", harmonize(caption or "").casefold()))


def delaware_alias_matches(official, stored, raw, official_caption, stored_caption):
    key = delaware_ccld_docket_key(official)
    return bool(
        key and stored == raw and key == delaware_ccld_docket_key(stored)
        and official_caption and archive_caption_words(stored_caption) == official_caption
    )


class ArchiveOriginal(NamedTuple):
    pk: int
    digest: str
    path: str
    text_chars: int | None
    index_private_since: date | None = None

DELAYED_RETRY_SECONDS = 60
ARKANSAS_COMMISSION_SOURCES = frozenset(
    f"juriscraper.opinions.united_states.state.{module}"
    for module in ("arkworkcompcom", "arkworkcompcom_fc")
)
PUERTO_RICO_LEDGER = "juriscraper.opinions.united_states.territories.prapp"
PUERTO_RICO_PUBLISHER_HOSTS = frozenset({
    "poderjudicial.pr",
    "www.poderjudicial.pr",
    "dts.poderjudicial.pr",
})


def set_ordering_keys(opinions_content: list[tuple[dict]]) -> None:
    """Set a value for Opinion.ordering_key

    To know the relative order inside the cluster, we must know all the
    opinion types. Opinion types have an inherent order given by the first
    3 digits "010combined" < "020lead" < "030concurrence" < "040dissent" ...

    For scraped clusters we may
    - get 2 of one type. For example, 2 concurrences

    :param opinions_content: a list of tuples; where the first element of each
        tuple is a metadata dict
    :return None
    """
    types = [
        # we are sure the types key exist, since this is a cluster with more
        # than 1 opinion
        (opinion_metadata["types"], index)
        for index, (opinion_metadata, _, _) in enumerate(opinions_content)
    ]
    order = 1
    for _, index in sorted(types):
        opinions_content[index][0]["ordering_key"] = order
        order += 1


@transaction.atomic
def make_objects(
    item: dict[str, str | Any],
    court: Court,
    opinions_content: list[tuple[dict, bytes, str]],
    *,
    resolved_docket: Docket | None = None,
    qualified_archive_storage: bool = False,
    qualified_archive_max_bytes: int = QUALIFIED_ARCHIVE_PDF_MAX_BYTES,
    qualified_archive_extension: Literal[".pdf", ".txt"] = ".pdf",
) -> tuple[
    Docket,
    list[Opinion],
    OpinionCluster,
    list[Citation],
    OriginatingCourtInformation,
]:
    """Takes the meta data from the scraper and associates it with objects.

    The keys returned by juriscraper scrapers are defined by `self._all_attrs`
    on OpinionSite and OralArgumentSite, where the legacy convention is to use
    plural names.

    However, this function is also used by importers and user pages, that
    may not respect this convention, thus the duplication of singular and
    plural names, like in
    `item.get("disposition") or item.get("dispositions", "")`

    :return: the created objects.
    """
    blocked = item["blocked_statuses"]
    if blocked:
        date_blocked = date.today()
    else:
        date_blocked = None

    case_name_short = item.get("case_name_shorts") or cnt.make_case_name_short(
        item["case_names"]
    )

    if resolved_docket is None:
        docket = update_or_create_docket(
            item["case_names"],
            case_name_short,
            court,
            item.get("docket_numbers", ""),
            item.get("source") or Docket.SCRAPER,
            from_harvard=False,
            blocked=blocked,
            date_blocked=date_blocked,
            appeal_from_str=item.get("lower_courts", ""),
            appeal_from_id=item.get("lower_court_ids", ""),
        )
    else:
        if not resolved_docket.pk or resolved_docket.court_id != court.pk:
            raise ValueError("Resolved docket does not belong to the filing court")
        docket = resolved_docket

    # The cluster inherits the applicable restriction from its docket.
    blocked = docket.blocked
    date_blocked = docket.date_blocked
    originating_court_info = update_or_create_originating_court_information(
        docket,
        item.get("lower_court_numbers", ""),
        item.get("lower_court_judges", ""),
    )

    # Note that if opinion.author_str has no value, and cluster.judges find
    # a single judge, opinion.author will be populated with that Person object
    # Check `save_everything`

    # For a discussion on syllabus vs summary, check
    # https://github.com/freelawproject/juriscraper/issues/66
    cluster = OpinionCluster(
        date_filed=item["case_dates"],
        date_filed_is_approximate=item["date_filed_is_approximate"],
        case_name=item["case_names"],
        case_name_short=case_name_short,
        source=item.get("cluster_source") or ClusterSources.COURT_WEBSITE,
        precedential_status=item["precedential_statuses"],
        blocked=blocked,
        date_blocked=date_blocked,
        judges=item.get("judges", ""),
        nature_of_suit=item.get("nature_of_suit", ""),
        disposition=item.get("disposition") or item.get("dispositions", ""),
        other_dates=item.get("other_dates", ""),
        summary=item.get("summary", ""),
        syllabus=item.get("summaries", ""),
    )

    cites = [item.get(key, "") for key in ["citations", "parallel_citations"]]
    citations = [
        make_citation(cite, cluster, court.id) for cite in cites if cite
    ]
    # Remove citations that did not parse correctly.
    citations = [cite for cite in citations if cite]

    opinions = []

    if len(opinions_content) > 1:
        set_ordering_keys(opinions_content)

    for opinion_metadata, content, sha1_hash in opinions_content:
        url = opinion_metadata["download_urls"]
        if court.id == "tax":
            url = ""

        opinion = Opinion(
            type=opinion_metadata.get("types", Opinion.COMBINED),
            sha1=sha1_hash,
            download_url=url,
            joined_by_str=opinion_metadata.get("joined_by", ""),
            per_curiam=opinion_metadata.get("per_curiam", False),
            author_str=opinion_metadata.get("author_str")
            or opinion_metadata.get("authors", ""),
            ordering_key=opinion_metadata.get("ordering_key"),
        )

        # Encode str content to bytes so the file's reported size is the UTF-8
        # byte count, not the character count. django-storages sends that size
        # as x-amz-decoded-content-length on the aws-chunked PUT; for non-ASCII
        # text (e.g. Westlaw HTML with curly quotes/em-dashes) a character count
        # is short of the real byte count, and S3 rejects the upload with
        # 500 InternalError. See #7504.
        cf = ContentFile(force_bytes(content))
        extension = get_extension(content)
        file_name = trunc(item["case_names"].lower(), 75) + extension
        opinion.file_with_date = cluster.date_filed
        if qualified_archive_storage:
            save_qualified_archive_file(
                opinion,
                cf,
                max_bytes=qualified_archive_max_bytes,
                extension=qualified_archive_extension,
            )
        else:
            opinion.local_path.save(file_name, cf, save=False)
        check_duplicate_ingestion(opinion.local_path.name)

        opinions.append(opinion)

    return docket, opinions, cluster, citations, originating_court_info


def save_qualified_archive_file(
    opinion: Opinion, content: ContentFile, *,
    max_bytes: int = QUALIFIED_ARCHIVE_PDF_MAX_BYTES,
    extension: Literal[".pdf", ".txt"] = ".pdf",
) -> None:
    """Allocate the native path by publisher identity and bytes, not the caption."""
    if content.size > max_bytes:
        raise InvalidDocumentError("Publisher original exceeds its archive size bound")
    field = opinion.local_path.field
    identity = sha1(force_bytes(f"{opinion.download_url}:{opinion.sha1}"))
    path = field.generate_filename(opinion, f"archive-{identity}{extension}")
    if Opinion.objects.filter(local_path=path).exists():
        raise InvalidDocumentError("Publisher original path already has a native reference")
    if not field.storage.exists(path):
        saved = field.storage.save(path, content, max_length=field.max_length)
        if saved != path:
            raise InvalidDocumentError("Native storage could not reserve the original path")
    if not Command.stored_archive_digest_matches(path, opinion.sha1, limit=max_bytes):
        raise InvalidDocumentError("Archive storage bytes do not match the publisher original")
    opinion.local_path = path


@transaction.atomic
def save_everything(
    items: dict[str, Any],
    backscrape: bool = False,
) -> None:
    """Saves all the sub items and associates them as appropriate."""
    docket, cluster = items["docket"], items["cluster"]
    opinions, citations = items["opinions"], items["citations"]
    originating_court_info = items.get("originating_court_information")

    # if the docket already had a related `originating_court_information`
    # the update was saved in the `make_objects` call
    if originating_court_info and not docket.originating_court_information:
        originating_court_info.save()
        docket.originating_court_information = originating_court_info

    docket.save()
    cluster.docket = docket
    cluster.save()

    for citation in citations:
        citation.cluster_id = cluster.pk
        citation.save()

    if cluster.judges:
        candidate_judges = async_to_sync(lookup_judges_by_messy_str)(
            cluster.judges, docket.court.pk, cluster.date_filed
        )

        if (
            len(candidate_judges) == 1
            and len(opinions) == 1
            and not opinions[0].author_str
        ):
            opinions[0].author = candidate_judges[0]
        elif len(candidate_judges) > 1:
            for candidate in candidate_judges:
                cluster.panel.add(candidate)

    for opinion in opinions:
        if opinion.author_str:
            candidate = async_to_sync(lookup_judges_by_messy_str)(
                opinion.author_str, docket.court.pk, cluster.date_filed
            )
            if len(candidate) == 1:
                opinion.author = candidate[0]

        opinion.cluster = cluster
        opinion.save()


class Command(ScraperCommand):
    help = "Runs the Juriscraper toolkit against one or many jurisdictions."
    juriscraper_module_type = "opinions"
    scrape_target_descr = "opinions"  # for logging purposes

    def __init__(self, stdout=None, stderr=None, no_color=False):
        super().__init__(stdout=None, stderr=None, no_color=False)

    def add_arguments(self, parser):
        super().add_arguments(parser)
        parser.add_argument(
            "--daemon",
            action="store_true",
            default=False,
            help=(
                "Use this flag to turn on daemon mode, in which all "
                "courts requested will be scraped in turn, "
                "nonstop, in a loop."
            ),
        )
        parser.add_argument(
            "--rate",
            type=int,
            default=30,
            help=(
                "The length of time in minutes it takes to crawl "
                "all requested courts. Particularly useful if it is "
                "desired to quickly scrape over all courts. Default "
                "is 30 minutes."
            ),
        )
        parser.add_argument(
            "--fullcrawl",
            dest="full_crawl",
            action="store_true",
            default=False,
            help="Disable duplicate aborting.",
        )
        parser.add_argument(
            "--source-inventory-json",
            help=(
                "Write the native scraper, court, and public-source identity "
                "inventory to this path; use '-' for stdout."
            ),
        )
        parser.add_argument(
            "--source-inventory-only",
            action="store_true",
            default=False,
            help="Write the requested source inventory without scraping.",
        )

    @staticmethod
    def inventory_sources(module_strings):
        for module_string in module_strings:
            package, module = module_string.rsplit(".", 1)
            mod = __import__(
                f"{package}.{module}", globals(), locals(), [module]
            )
            site = mod.Site()
            court_id = site.court_id.split(".")[-1].split("_")[0]
            court = Court.objects.get(id=court_id)
            if module_string == CA4_SOURCE and hasattr(mod, "OfficialRecentSite"):
                distributor_url = site.url
                site = mod.OfficialRecentSite()
                site.distributor_url = distributor_url
            yield module_string, court, True, site
            if module_string == MICHIGAN_CATALOGUE:
                for circuit in site.catalogue_circuits:
                    child = Court.objects.get(id=f"micirct{circuit}")
                    yield site.circuit_source_id(circuit), child, court.has_opinion_scraper, site

    @staticmethod
    def build_source_inventory(module_strings: list[str]) -> dict[str, Any]:
        """Return native source identities without fetching publisher data."""
        sources = []
        unmatched_courts = []
        for source_id, court, parent_enabled, site in Command.inventory_sources(module_strings):
            court_id = court.id
            court_matches = find_court_by_id(court_id)
            if not court_matches:
                unmatched_courts.append(court_id)
            scraper_identity = {
                "url": getattr(site, "url", None),
                "base_url": getattr(site, "base_url", None),
                "status": getattr(site, "status", None),
            }
            if (publication_scope := getattr(site, "publication_scope", None)) is not None:
                scraper_identity["publication_scope"] = publication_scope
            if (distributor_url := getattr(site, "distributor_url", None)) is not None:
                scraper_identity["distributor_url"] = distributor_url
            sources.append(
                {
                    "source_id": source_id,
                    "court_id": court_id,
                    "enabled": parent_enabled and court.has_opinion_scraper,
                    "court": {
                        "id": court.id,
                        "full_name": court.full_name,
                        "short_name": court.short_name,
                        "jurisdiction": court.jurisdiction,
                        "in_use": court.in_use,
                        "url": court.url,
                        "start_date": (
                            court.start_date.isoformat()
                            if court.start_date
                            else None
                        ),
                        "end_date": (
                            court.end_date.isoformat()
                            if court.end_date
                            else None
                        ),
                    },
                    "scraper": scraper_identity,
                    "courts_db_matches": [
                        {
                            key: match.get(key)
                            for key in (
                                "id",
                                "name",
                                "location",
                                "system",
                                "type",
                                "level",
                                "active",
                                "dates",
                                "court_url",
                            )
                            if key in match
                        }
                        for match in court_matches
                    ],
                }
            )
        return {
            "schema_version": 1,
            "inventory_complete": True,
            "courts_db_reconciliation_complete": not unmatched_courts,
            "source_count": len(sources),
            "enabled_source_count": sum(
                1 for source in sources if source["enabled"]
            ),
            "unmatched_court_ids": sorted(set(unmatched_courts)),
            "sources": sorted(sources, key=lambda source: source["source_id"]),
        }

    def write_source_inventory(
        self, module_strings: list[str], output: str
    ) -> dict[str, Any]:
        inventory = self.build_source_inventory(module_strings)
        serialized = json.dumps(inventory, indent=2, sort_keys=True) + "\n"
        if output == "-":
            self.stdout.write(serialized, ending="")
        else:
            output_path = Path(output)
            output_path.parent.mkdir(parents=True, exist_ok=True)
            temporary_path = output_path.with_suffix(
                output_path.suffix + ".tmp"
            )
            temporary_path.write_text(serialized, encoding="utf-8")
            temporary_path.replace(output_path)
        return inventory

    async def scrape_court(
        self,
        site,
        full_crawl: bool = False,
        ocr_available: bool = True,
        backscrape: bool = False,
    ):
        # Get the court object early for logging
        # opinions.united_states.federal.ca9_u --> ca9
        court_str = site.court_id.split(".")[-1].split("_")[0]
        court = await Court.objects.aget(pk=court_str)
        if court.pk == "nmctapp" and site.court_id == NM_COURT_MEMORANDUM_SOURCE:
            site.native_blank_docket_guard = True

        puerto_rico_ledger = site.court_id == PUERTO_RICO_LEDGER
        audit_originals = full_crawl or getattr(
            site, "audit_checkpoint_originals", False
        )
        full_crawl = (
            full_crawl
            or puerto_rico_ledger
            or site.court_id in CA9_SOURCES
            or site.court_id == ca5_editions.SOURCE
            or getattr(site, "recheck_all_published_documents", False)
        )
        dup_checker = DupChecker(court, full_crawl=full_crawl)
        if await sync_to_async(dup_checker.abort_by_url_hash)(
            site.url, site.hash
        ):
            logger.debug("Aborting by url hash.")
            return

        if site.cookies:
            logger.info("Using cookies: %s", site.cookies)

        logger.debug("#%s %s found.", len(site), self.scrape_target_descr)

        resume_originals = puerto_rico_ledger or getattr(
            site, "checkpoint_published_originals", False
        )
        checkpoint = {}
        companion_audit_digests: dict[str, str] = {}
        checkpoint_holds: set[str] = set()
        checkpoint_missing: dict[str, list[ArchiveOriginal]] = {}
        checkpoint_urls = getattr(
            site, "published_original_checkpoint_urls", None
        )
        qualified_archive = callable(getattr(site, "qualify_publisher_original", None))
        linked_archive = callable(getattr(site, "identify_publisher_document", None))
        if linked_archive and not resume_originals:
            raise CommandError("A document-identified publisher must enable original checkpoints")
        archive_editions = {}
        delaware_editions = {}
        if qualified_archive:
            for item in site:
                url = item["download_urls"]
                edition = (item["docket_numbers"], item["case_dates"])
                aliases = (url, *site.publisher_original_aliases(url))
                archive_editions.setdefault(edition, set()).update(aliases)
                if court.pk == "delsuperct":
                    docket_key = delaware_ccld_docket_key(edition[0])
                    caption = archive_caption_words(item.get("case_names"))
                    if docket_key and caption:
                        case_day = (docket_key, edition[1], caption)
                        delaware_editions.setdefault(case_day, set()).update(aliases)
        if resume_originals:
            checkpoint_options = {"puerto_rico_ledger": puerto_rico_ledger}
            if linked_archive:
                checkpoint_options.update(linked_archive=True, held_urls=checkpoint_holds)
                if (
                    audit_originals and site.court_id == CONNECTICUT_BOARD_SOURCE
                    or site.court_id == CONNECTICUT_BOARD_ARCHIVE_SOURCE
                ):
                    checkpoint_options["companion_audit_digests"] = companion_audit_digests
            if qualified_archive:
                checkpoint_options["held_urls"] = checkpoint_holds
                checkpoint_options["missing_originals"] = checkpoint_missing
            checkpoint = await sync_to_async(self.published_original_checkpoint)(
                site, court, **checkpoint_options
            )
            if site.court_id == CAVC_RECENT_SOURCE:
                await sync_to_async(site.forget_verified_originals)(checkpoint)

        # do not update the site hash on a backscrape or manual full crawl
        update_site_hash = not full_crawl

        added = 0
        added_originals = 0
        held = 0
        requeued = 0
        restored = 0
        skipped_invalid_documents = 0
        deferred_documents = 0
        disconnected_documents = 0
        deferred_downloads = []
        linked_to_inspect = self.linked_archive_work(site, checkpoint, checkpoint_holds) if linked_archive else set()
        # Let later rows proceed before re-requesting a disconnected original.
        for i, item, retrying in chain(
            ((i, item, False) for i, item in enumerate(site)),
            ((i, item, True) for i, item in deferred_downloads),
        ):
            url = item.get("download_urls")
            if url in checkpoint_holds:
                skipped_invalid_documents += 1
                continue
            stored = checkpoint.get(url)
            if stored:
                opinion_id, digest, text_length = stored
                if audit_originals:
                    content = await site.download_content(
                        item["download_urls"], media_root=settings.MEDIA_ROOT
                    )
                    companion_digest = companion_audit_digests.get(url)
                    if companion_digest is None:
                        original_matches = sha1(force_bytes(content)) == digest
                    else:
                        original_matches = sha256(force_bytes(content)) == companion_digest
                    if not original_matches:
                        raise CommandError(
                            "Publisher changed an original at an existing URL: "
                            f"{item['download_urls']}"
                        )
                if not text_length:
                    await self.queue_opinion_extraction(
                        opinion_id, site, ocr_available
                    )
                    requeued += 1
                held += 1
                continue
            if linked_archive and url not in linked_to_inspect:
                deferred_documents += 1
                continue
            try:
                next_date = site[i + 1]["case_dates"]
            except IndexError:
                next_date = None

            resolved_docket = None
            try:
                if linked_archive:
                    item, resolved_docket = await self.link_publisher_document(site, item, court, ocr_available)
                    next_date = None  # The register date need not be the issuing date.
                elif qualified_archive:
                    content = await site.download_content(
                        url, media_root=settings.MEDIA_ROOT
                    )
                    if url in checkpoint_missing:
                        original = await sync_to_async(self.restore_archive_original)(
                            checkpoint_missing[url], content
                        )
                        if not original.text_chars:
                            await self.queue_opinion_extraction(
                                original.pk, site, ocr_available
                            )
                            requeued += 1
                        held += 1
                        restored += 1
                        continue
                    await site.qualify_publisher_original(item, content)
                    if await sync_to_async(self.archive_digest_already_held)(
                        item, court, sha1(content)
                    ):
                        held += 1
                        continue
                    edition = (item["docket_numbers"], item["case_dates"])
                    edition_urls = archive_editions[edition]
                    if court.pk == "delsuperct":
                        docket_key = delaware_ccld_docket_key(edition[0])
                        caption = archive_caption_words(item.get("case_names"))
                        case_day = (docket_key, edition[1], caption)
                        edition_urls = edition_urls | delaware_editions.get(case_day, set())
                    resolved_docket = await sync_to_async(self.check_archive_docket_edition)(
                        site, item, court, edition_urls
                    )
                    item = dict(item, content=content)
                elif puerto_rico_ledger:
                    content = await self.puerto_rico_original(site, item)
                    if await sync_to_async(self.puerto_rico_duplicate)(
                        item, court, sha1(content)
                    ):
                        held += 1
                        continue
                    item = dict(item, content=content)
                await self.ingest_a_case(
                    item, next_date, ocr_available, site, dup_checker, court,
                    resolved_docket=resolved_docket,
                )
                added += 1
                if (
                    checkpoint_urls is None
                    or item["download_urls"] in checkpoint_urls
                ):
                    added_originals += 1
            except ConsecutiveDuplicatesError:
                break
            except SingleDuplicateError:
                if qualified_archive or linked_archive:
                    skipped_invalid_documents += 1
            except DisconnectedOpinionDownload:
                if retrying:
                    disconnected_documents += 1
                    update_site_hash = False
                    logger.warning("Publisher original still disconnected: %s", url)
                else:
                    deferred_downloads.append((i, item))
                    logger.info("Publisher original queued after disconnect: %s", url)
            except (BadContentError, InvalidDocumentError) as exc:
                logger.warning(
                    "Invalid publisher document: %s (%s)", item["download_urls"], exc
                )
                # do not update site hash to ensure a retry on the next scrape
                update_site_hash = False
                skipped_invalid_documents += 1

        # Update the hash if everything finishes properly.
        logger.debug(
            "%s: Successfully crawled %s/%s %s.",
            site.court_id,
            added,
            len(site),
            self.scrape_target_descr,
        )
        if resume_originals:
            if qualified_archive:
                logger.info("%s: Restored publisher originals=%s", site.court_id, restored)
            logger.info(
                "%s: Publisher originals held=%s added=%s extraction_requeued=%s",
                site.court_id,
                held,
                added_originals,
                requeued,
            )
            expected_originals = (
                len(site) if checkpoint_urls is None else len(checkpoint_urls)
            )
            accounted = held + added_originals
            if qualified_archive or linked_archive:
                accounted += skipped_invalid_documents + deferred_documents
            if accounted != expected_originals and (
                qualified_archive or linked_archive or not skipped_invalid_documents
            ):
                raise CommandError("Publisher original checkpoint did not reconcile")
            if requeued:
                raise CommandError(
                    f"Requeued {requeued} publisher originals pending text extraction"
                )

        if deferred_documents:
            raise CommandError(f"{site.court_id}: {deferred_documents} publisher originals await bounded review")
        if disconnected_documents:
            raise CommandError(
                f"{site.court_id}: {disconnected_documents} publisher original(s) "
                "still disconnected after one retry"
            )
        if update_site_hash:
            await sync_to_async(dup_checker.update_site_hash)(site.hash)
        if skipped_invalid_documents:
            raise CommandError(
                f"{site.court_id}: skipped {skipped_invalid_documents} "
                "opinion(s) with invalid document content"
            )

    @staticmethod
    def linked_archive_work(site, checkpoint, held_urls):
        # Reserve the recent share for new releases before rotating through the
        # rest of the archive. Keep rotating any oversubscribed window so that
        # unresolved originals cannot starve their peers.
        today = date.today()
        missing = sorted(
            ((item["case_dates"], item["download_urls"]) for item in site
             if item["download_urls"] not in checkpoint and item["download_urls"] not in held_urls),
            reverse=True,
        )
        current_cutoff = today - timedelta(days=14)
        package, _, module = site.court_id.rpartition(".")
        michigan_circuit = package == MICHIGAN_CATALOGUE.rpartition(".")[0] and re.fullmatch(
            r"micirct[0-9]+_business_catalogue", module
        )
        arkansas_register = site.court_id in ARKANSAS_COMMISSION_SOURCES
        budget = 32 if arkansas_register or site.court_id == CAVC_RECENT_SOURCE else 16
        recent_budget = budget * 3 // 4
        recent_cutoff = today - timedelta(days=365 if michigan_circuit or arkansas_register else 60)
        current, recent, historical = [], [], []
        for day, url in missing:
            if current_cutoff <= day <= today:
                current.append(url)
            elif day >= recent_cutoff:
                recent.append(url)
            else:
                historical.append(url)

        def rotate_selection(urls, amount):
            if not urls or amount <= 0:
                return []
            offset = today.toordinal() * amount % len(urls)
            return (urls[offset:] + urls[:offset])[:amount]

        if site.court_id in {NM_COURT_MEMORANDUM_SOURCE, CAVC_RECENT_SOURCE}:
            available = budget - bool(historical)
            recent_budget = min(available, max(recent_budget, len(current)))
        newest = rotate_selection(current, recent_budget)
        newest.extend(rotate_selection(recent, recent_budget - len(newest)))
        return set(newest + rotate_selection(historical, budget - len(newest)))

    async def link_publisher_document(self, site, item, court, ocr_available):
        content = await site.download_content(item["download_urls"], media_root=settings.MEDIA_ROOT)
        if getattr(site, "publisher_original_is_text", False) is True:
            if court.pk != "connworkcompcom" or site.court_id != CONNECTICUT_BOARD_SOURCE:
                raise InvalidDocumentError("This publisher is not registered for verified opinion text")
            try:
                text = content.decode("utf-8")
            except (AttributeError, UnicodeError) as error:
                raise InvalidDocumentError("Publisher opinion is not UTF-8 text") from error
            if not 1000 <= len(content) <= 200_000 or anonymize(text)[1]:
                raise InvalidDocumentError("Publisher text needs document or privacy review")
            item = dict(item, verified_publisher_text=text)
        else:
            text = await self.extract_linked_publisher_pdf(content, ocr_available)

        if not isinstance(text, str) or not text.strip():
            raise InvalidDocumentError("Publisher original has no extracted text")
        docket, filed = site.identify_publisher_document(item, text)
        item = dict(item, docket_numbers=docket, case_dates=filed, content=content)
        if await Opinion.objects.filter(sha1=sha1(content)).aexists():
            raise InvalidDocumentError("Publisher original digest already has a stored identity")
        resolved_docket = await sync_to_async(self.check_archive_docket_edition)(
            site, item, court, {item["download_urls"]}, linked_archive=True,
        )
        return item, resolved_docket

    @staticmethod
    async def extract_linked_publisher_pdf(content, ocr_available):
        with BytesIO(content) as original:
            response = await microservice("document-extract", file=original, file_type="pdf")
        response.raise_for_status()
        text = response.json().get("content")
        if ocr_available and isinstance(text, str) and not text.strip():
            with BytesIO(content) as original:
                response = await microservice(
                    "document-extract-ocr", file=original, file_type="pdf",
                    params={"ocr_available": True},
                )
            response.raise_for_status()
            extraction = response.json()
            if extraction.get("extracted_by_ocr") is not True:
                raise InvalidDocumentError("Publisher scan did not return verified OCR")
            text = extraction.get("content")
        return text

    @staticmethod
    async def puerto_rico_original(site, item):
        url = item["download_urls"]
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.netloc not in PUERTO_RICO_PUBLISHER_HOSTS:
            raise InvalidDocumentError("Publisher URL is outside the decision archive")
        try:
            content = await site.download_content(
                url, media_root=settings.MEDIA_ROOT
            )
        except httpx.HTTPStatusError as exc:
            if (
                exc.response.status_code in {404, 410}
                and "Retry-After" not in exc.response.headers
            ):
                raise InvalidDocumentError("Publisher original is missing") from exc
            raise
        if not isinstance(content, bytes) or not content.startswith(b"%PDF-"):
            raise InvalidDocumentError("Publisher original is not a PDF")
        return content

    @staticmethod
    def puerto_rico_duplicate(item, court, digest):
        """Credit a consolidated docket only when its original is already held."""
        rows = Opinion.objects.filter(sha1=digest)
        if not rows.exists():
            return False
        docket = item["docket_numbers"]
        docket_token = re.compile(rf"(?<![A-Z0-9]){re.escape(docket)}(?![A-Z0-9])")
        candidates = rows.filter(
            cluster__docket__court_id=court.pk,
            cluster__date_filed=item["case_dates"],
            main_version_id__isnull=True,
        ).annotate(publisher_header=Substr("plain_text", 1, 8000))
        for stored_docket, header, path in candidates.values_list(
            "cluster__docket__docket_number", "publisher_header", "local_path"
        ):
            if (
                header
                and header.strip()
                and path
                and (stored_docket == docket or docket_token.search(header.upper()))
                and default_storage.exists(path)
            ):
                return True
        raise InvalidDocumentError("Publisher original conflicts with stored identity")

    @staticmethod
    def puerto_rico_corrected_urls(item):
        """Recognize an already held exact original for a repeated year digit."""
        parts = urlsplit(item["download_urls"])
        if (
            parts.scheme != "https"
            or parts.netloc not in PUERTO_RICO_PUBLISHER_HOSTS
            or parts.query
            or parts.fragment
        ):
            return ()
        filed = item["case_dates"]
        docket = item["docket_numbers"]
        if not re.fullmatch(r"[A-Z0-9]+", docket):
            return ()
        expected = f"/ta/{filed:%Y}/{docket}-{filed:%d%m%Y}.PDF"
        malformed = expected[:-4] + str(filed.year)[-1] + ".PDF"
        if parts.path != malformed:
            return ()
        return tuple(
            urlunsplit(("https", domain, expected, "", ""))
            for domain in dict.fromkeys((parts.netloc, "dts.poderjudicial.pr"))
        )

    @staticmethod
    def published_original_checkpoint(
        site, court, *, puerto_rico_ledger=False, held_urls=None,
        missing_originals=None, linked_archive=False, companion_audit_digests=None,
    ):
        """Bind stored originals to all three publisher decision identifiers."""
        urls = getattr(site, "published_original_checkpoint_urls", None)
        items = [
            item
            for item in site
            if urls is None or item["download_urls"] in urls
        ]
        expected = {
            item["download_urls"]: (item["docket_numbers"], item["case_dates"])
            for item in items
            if not item.get("sub_opinions")
        }
        if len(expected) != len(items) or (
            urls is not None and expected.keys() != urls
        ):
            raise CommandError("Publisher archive requires one distinct PDF per row")
        lookup_urls = {url: url for url in expected}
        if puerto_rico_ledger:
            for item in items:
                for candidate in Command.puerto_rico_corrected_urls(item):
                    lookup_urls.setdefault(candidate, item["download_urls"])
        aliases = getattr(site, "publisher_original_aliases", None)
        if aliases:
            for url in expected:
                for alias in aliases(url):
                    if lookup_urls.setdefault(alias, url) != url:
                        raise CommandError("Publisher original aliases overlap")
        extracted = "plain_text"
        if linked_archive:
            for whitespace in ("\n", "\r", "\t", "\f"):
                extracted = Replace(extracted, Value(whitespace), Value(""))
        matches = (
            Opinion.objects.filter(download_url__in=lookup_urls)
            .annotate(extraction_chars=Length(Trim(extracted)))
            .values_list(
                "download_url",
                "cluster__docket__court_id",
                "cluster__docket__docket_number",
                "cluster__date_filed",
                "pk",
                "sha1",
                "local_path",
                "extraction_chars",
                "cluster__blocked",
                "cluster__date_blocked",
                "cluster__docket__blocked",
                "cluster__docket__date_blocked",
                "main_version_id",
                *(("cluster__precedential_status", "cluster__source") if linked_archive else ()),
            )
        )
        if held_urls is not None and not linked_archive:
            captions = {}
            if court.pk == "delsuperct":
                captions = {
                    item["download_urls"]: archive_caption_words(item.get("case_names"))
                    for item in items
                    if delaware_ccld_docket_key(item["docket_numbers"])
                }
            return Command.qualified_archive_checkpoint(
                matches.iterator(chunk_size=500), lookup_urls, expected,
                court.pk, held_urls, missing_originals, captions,
                reviewed_index_private_originals=getattr(site, "reviewed_index_private_originals", None),
            )
        checkpoint = {}
        public_files = {}
        publisher_matches = getattr(site, "publisher_checkpoint_matches", None)
        publisher_matches_consolidated = getattr(
            site, "publisher_checkpoint_matches_consolidated_source", None
        )
        publisher_sha256 = getattr(site, "publisher_checkpoint_sha256", None)
        max_listing_lag = getattr(site, "publisher_checkpoint_listing_lag_days", 3)
        publisher_companion = (
            getattr(site, "publisher_checkpoint_companion", None)
            if companion_audit_digests is not None
            and court.pk == "connworkcompcom"
            and site.court_id in {CONNECTICUT_BOARD_SOURCE, CONNECTICUT_BOARD_ARCHIVE_SOURCE}
            else None
        )
        for row in matches.iterator(chunk_size=500):
            (
                stored_url, court_id, docket, filed, pk, digest, path, chars,
                cluster_blocked, cluster_date, docket_blocked, docket_date,
                main_version, *linked_identity,
            ) = row
            url = lookup_urls[stored_url]
            if linked_archive:
                _, listed_date = expected[url]
                status, source = linked_identity
                reviewed_sha256 = publisher_sha256(url) if publisher_sha256 is not None else None
                allowed_identity = (status, source) == ("Unpublished", ClusterSources.COURT_WEBSITE)
                if court.pk == "arkworkcompcom" and callable(publisher_matches):
                    # Commissioners and ALJs do not mark every original with a
                    # publication designation. Manual intake needs a PDF witness.
                    allowed_identity = status in {"Unknown", "Unpublished"} and (
                        source == ClusterSources.COURT_WEBSITE
                        or (
                            source == ClusterSources.MANUAL_INPUT
                            and isinstance(reviewed_sha256, str)
                            and re.fullmatch(r"[0-9a-f]{64}", reviewed_sha256) is not None
                        )
                    )
                elif court.pk == "connworkcompcom" and callable(publisher_matches):
                    allowed_identity = (status, source) == ("Unknown", ClusterSources.COURT_WEBSITE)
                companion_publisher_sha256 = None
                if callable(publisher_companion) and stored_url != url:
                    witness = publisher_companion(url, stored_url)
                    allowed_identity = False
                    if witness is not None:
                        reviewed_sha1, reviewed_sha256, companion_publisher_sha256 = witness
                        allowed_identity = (
                            status == "Unknown"
                            and source in {ClusterSources.COURT_WEBSITE, ClusterSources.MANUAL_INPUT}
                            and digest == reviewed_sha1
                            and bool(chars)
                        )
                if (
                    url in held_urls or url in checkpoint or court_id != court.pk
                    or not docket or not filed or not 0 <= (listed_date - filed).days <= max_listing_lag
                    or len(digest) != 40 or not path
                    or not allowed_identity
                    or cluster_blocked is not (cluster_date is not None)
                    or docket_blocked is not False or docket_date is not None
                    or main_version is not None
                    or not Command.stored_archive_digest_matches(
                        path, digest, limit=LARGE_ARCHIVE_WITNESS_MAX_BYTES,
                        sha256_digest=reviewed_sha256,
                    )
                ):
                    checkpoint.pop(url, None)
                    held_urls.add(url)
                    continue
                if publisher_matches is not None and not publisher_matches(url, docket, filed):
                    # Keep the fast metadata check. A publisher may list only
                    # the lead docket of a verified consolidated original.
                    matches_consolidated = (
                        publisher_matches_consolidated is not None
                        and "," in docket
                        and publisher_matches_consolidated(
                            url, docket, filed,
                            Opinion.objects.filter(pk=pk).values_list("plain_text", flat=True).first(),
                        )
                    )
                    if not matches_consolidated:
                        held_urls.add(url)
                        continue
                checkpoint[url] = pk, digest, chars
                if companion_publisher_sha256 is not None:
                    companion_audit_digests[url] = companion_publisher_sha256
                continue
            if (
                court_id != court.pk
                or expected[url] != (docket, filed)
                or len(digest) != 40
                or not path
                or not default_storage.exists(path)
            ):
                raise CommandError(f"Stored original does not match publisher: {url}")
            is_public_current = (
                cluster_blocked is False
                and cluster_date is None
                and docket_blocked is False
                and docket_date is None
                and main_version is None
            )
            public_file = (path, digest) if is_public_current else None
            if url in checkpoint:
                # The provider can later mirror an original already ingested
                # directly. Count the shared, verified file once in the roster.
                if (
                    not puerto_rico_ledger
                    or public_file is None
                    or public_files[url] != public_file
                ):
                    raise CommandError(
                        f"Conflicting stored originals for publisher: {url}"
                    )
                with default_storage.open(path, "rb") as original:
                    if sha1(original.read()) != digest:
                        raise CommandError(
                            f"Stored duplicate bytes do not match publisher: {url}"
                        )
                prior_id, _, prior_chars = checkpoint[url]
                if (not chars, pk) >= (not prior_chars, prior_id):
                    continue
            checkpoint[url] = pk, digest, chars
            public_files[url] = public_file
        return checkpoint

    @staticmethod
    def qualified_archive_checkpoint(
        matches, lookup_urls, expected, court_id, held_urls, missing_originals,
        captions=None, reviewed_index_private_originals=None,
    ):
        copies: dict[str, list[ArchiveOriginal]] = {}
        superseded: dict[int, tuple[str, int]] = {}
        for row in matches:
            stored_url, stored_court, docket, filed, pk, digest, path, chars, *flags = row
            url = lookup_urls[stored_url]
            official, official_date = expected[url]
            main_version = flags[4] if court_id == "delsuperct" else None
            if main_version is not None:
                # Apply the same court, docket, date and access checks before
                # considering the superseded row for a current-edition link.
                flags[4] = None
            # Preserve the index privacy marker when rechecking stored bytes.
            # Nineteenth Circuit receipts must bind the canonical URL and exact native original.
            reviewed_private = (
                court_id in {"flacirct19ind", "flacirct19mar", "flacirct19oke", "flacirct19stl"}
                and stored_url == url
                and (reviewed_index_private_originals or {}).get(url) == (pk, digest)
            )
            private_since = flags[1] if (
                (court_id == "delsuperct" or reviewed_private) and docket == official
                and flags[0] is True and flags[1] is not None
                and flags[2:] == [False, None, None] and chars
            ) else None
            if (
                stored_court != court_id or filed != official_date
                or not re.fullmatch(r"[0-9a-f]{40}", digest or "")
                or not path or (private_since is None and flags != [False, None, False, None, None])
            ):
                held_urls.add(url)
                continue
            if official != docket:
                caption = (captions or {}).get(url)
                key = delaware_ccld_docket_key(official) if caption else None
                if (
                    court_id != "delsuperct" or not key
                    or key != delaware_ccld_docket_key(docket)
                ):
                    held_urls.add(url)
                    continue
                details = Opinion.objects.filter(pk=pk).values_list(
                    "cluster__docket__docket_number_raw", "cluster__docket__case_name"
                ).first()
                if not details or not delaware_alias_matches(
                    official, docket, details[0], caption, details[1]
                ):
                    held_urls.add(url)
                    continue
            if main_version is not None:
                superseded[pk] = (url, main_version)
            else:
                copies.setdefault(url, []).append(ArchiveOriginal(pk, digest, path, chars, private_since))

        if superseded:
            verified_links = dict(
                Opinion.objects.filter(
                    pk__in=superseded,
                    cluster_id=F("main_version__cluster_id"),
                    main_version__main_version_id__isnull=True,
                ).values_list("pk", "main_version_id")
            )
            for pk, (url, target) in superseded.items():
                # A different publisher locator or an unqualified current
                # row cannot make an ambiguous archive checkpoint complete.
                if verified_links.get(pk) != target or not any(
                    entry.pk == target and entry.text_chars for entry in copies.get(url, ())
                ):
                    held_urls.add(url)
        checkpoint = {}
        for url, entries in copies.items():
            if url in held_urls:
                continue
            if (
                len({entry.digest for entry in entries}) != 1
                or len({entry.index_private_since is not None for entry in entries}) != 1
            ):
                held_urls.add(url)
                continue
            existing = [entry for entry in entries if default_storage.exists(entry.path)]
            if any(
                not Command.stored_archive_digest_matches(entry.path, entry.digest)
                for entry in existing
            ):
                held_urls.add(url)
                continue
            if existing:
                entry = min(existing, key=lambda row: (not row.text_chars, row.pk))
                checkpoint[url] = entry.pk, entry.digest, entry.text_chars
            elif missing_originals is not None:
                missing_originals[url] = entries
            else:
                held_urls.add(url)
        for url in sorted(held_urls):
            logger.warning("Stored publisher original placed on hold: %s", url)
        return checkpoint

    @staticmethod
    def is_federal_archive_original(path, opinions):
        match = re.fullmatch(
            r"recap/[^/]+/gov[.]uscourts[.][a-z0-9]+[.][0-9]+[.]([1-9][0-9]*)[.]0"
            r"(_[0-9]+)?[.]pdf",
            path,
        )
        if match is None or len(opinions) != 1:
            return False
        opinion = Opinion.objects.select_related("cluster__docket__court").filter(pk=opinions[0].pk).first()
        if opinion is None:
            return False
        docket = opinion.cluster.docket
        if (
            opinion.cluster.source != ClusterSources.RECAP
            or docket.court.jurisdiction != Court.FEDERAL_DISTRICT
            or not re.fullmatch(r"[1-9][0-9]*", docket.pacer_case_id or "")
        ):
            return False
        bucket = get_bucket_name(docket.court_id, docket.pacer_case_id)
        filename = get_document_filename(docket.court_id, docket.pacer_case_id, match[1], 0)
        if match[2]:
            filename = filename.removesuffix(".pdf") + match[2] + ".pdf"
        return (
            path == f"recap/{bucket}/{filename}"
            and not Docket.objects.filter(
                court_id=docket.court_id, pacer_case_id=docket.pacer_case_id,
            ).filter(Q(blocked=True) | Q(date_blocked__isnull=False)).exists()
            and not RECAPDocument.objects.filter(filepath_local=path).exists()
        )

    @staticmethod
    def check_archive_original_paths(originals, digest):
        paths = {entry.path for entry in originals}
        for path in paths:
            normalized = Path(path)
            path_opinions = [entry for entry in originals if entry.path == path]
            expected = {
                (entry.pk, digest, entry.index_private_since is not None,
                 entry.index_private_since, False, None, None)
                for entry in path_opinions
            }
            references = Opinion.objects.filter(local_path=path).values_list(
                "pk", "sha1", "cluster__blocked", "cluster__date_blocked",
                "cluster__docket__blocked", "cluster__docket__date_blocked",
                "main_version_id",
            )
            if (
                normalized.is_absolute() or ".." in normalized.parts
                or set(references) != expected
                or not (
                    re.fullmatch(r"pdf/\d{4}/\d{2}/\d{2}/[^/]+[.]pdf", path, re.I)
                    or Command.is_federal_archive_original(path, path_opinions)
                )
            ):
                raise InvalidDocumentError("Stored original path needs identity review")
        return paths

    @staticmethod
    def archive_pdf_header_matches(originals, content):
        if content.startswith(b"%PDF-"):
            return True
        if len(originals) != 1:
            return False
        opinion = (
            Opinion.objects.select_related("cluster__docket")
            .filter(pk=originals[0].pk, cluster__docket__court_id="ca7",
                    cluster__source=ClusterSources.COURT_WEBSITE)
            .first()
        )
        if opinion is None:
            return False
        document = ca7_editions.DECISION.fullmatch(unquote(opinion.download_url or ""))
        if not document or document["docket"] != opinion.cluster.docket.docket_number:
            return False
        filed = f"{document['year']}-{document['month']}-{document['day']}"
        return (
            opinion.cluster.date_filed is not None
            and filed == opinion.cluster.date_filed.isoformat()
            and ca7_editions.opinion_pdf(document, content[:ARCHIVE_PDF_HEADER_BYTES]) is not None
        )

    @staticmethod
    def archive_original_byte_limit(path: str) -> int:
        if path.startswith("recap/"):
            return LARGE_ARCHIVE_WITNESS_MAX_BYTES
        return QUALIFIED_ARCHIVE_PDF_MAX_BYTES

    @staticmethod
    def restore_archive_original(originals, content):
        digest = sha1(content)
        if (
            any(row.digest != digest for row in originals)
            or not Command.archive_pdf_header_matches(originals, content)
        ):
            raise InvalidDocumentError("Publisher bytes differ from the recorded native original")
        paths = Command.check_archive_original_paths(originals, digest)
        if any(len(content) > Command.archive_original_byte_limit(path) for path in paths):
            raise InvalidDocumentError("Publisher original exceeds the qualified archive size limit")
        for path in sorted(paths):
            if not default_storage.exists(path):
                if default_storage.save(path, ContentFile(content)) != path:
                    raise InvalidDocumentError("Native storage could not restore the original path")
            if not Command.stored_archive_digest_matches(
                path, digest, limit=Command.archive_original_byte_limit(path)
            ):
                raise InvalidDocumentError("Restored original digest does not match publisher bytes")
        return min(originals, key=lambda row: (not row.text_chars, row.pk))

    @staticmethod
    def stored_archive_digest_matches(path, digest, *, limit=QUALIFIED_ARCHIVE_PDF_MAX_BYTES, sha256_digest=None):
        try:
            with default_storage.open(path, "rb") as original:
                body = original.read(limit + 1)
        except FileNotFoundError:
            return False
        return (
            len(body) <= limit and sha1(body) == digest
            and (sha256_digest is None or sha256(body) == sha256_digest)
        )

    @staticmethod
    def archive_digest_already_held(item, court, digest):
        copies = (
            Opinion.objects.filter(sha1=digest)
            .annotate(extraction_chars=Length(Trim("plain_text")))
            .values_list(
                "cluster__docket__court_id", "cluster__docket__docket_number",
                "cluster__date_filed", "local_path", "extraction_chars",
                "cluster__blocked", "cluster__date_blocked",
                "cluster__docket__blocked", "cluster__docket__date_blocked",
                "main_version_id",
            )
        )
        found = False
        for copy in copies.iterator(chunk_size=100):
            (court_id, docket, filed, path, chars, cluster_blocked, cluster_date,
             docket_blocked, docket_date, main_version) = copy
            if (
                (court_id, docket, filed)
                != (court.pk, item["docket_numbers"], item["case_dates"])
                or not path or not chars
                or (cluster_blocked, cluster_date, docket_blocked, docket_date, main_version)
                != (False, None, False, None, None)
                or not default_storage.exists(path)
                or not Command.stored_archive_digest_matches(path, digest)
            ):
                raise InvalidDocumentError("Publisher digest has an unverified stored identity")
            found = True
        return found

    @staticmethod
    def match_reviewed_same_day(site, item, court, siblings):
        source = type(site).__module__
        if source == MICHIGAN_CATALOGUE and site.court_id.rsplit(".", 1)[-1] == f"{court.pk}_business_catalogue":
            receipts = michigan_edition_receipts()
        elif source == site.court_id == LEHIGH_SOURCE and court.pk == "pactcompllehigh":
            receipts = lehigh_edition_receipts()
        else:
            return False
        url = item.get("download_urls")
        receipt = receipts.get(url)
        if not receipt:
            return False
        expected_court, docket, filed, originals = receipt
        content = item.get("content")
        if (
            (expected_court, docket, filed) != (court.pk, item["docket_numbers"], item["case_dates"])
            or not isinstance(content, bytes) or not content.startswith(b"%PDF-")
            or (sha1(content), sha256(content)) != originals[url]
            or any(not site.publisher_checkpoint_matches(locator, docket, filed) for locator in originals)
        ):
            return False
        witnesses = siblings.order_by("pk").values_list(
            "pk", "blocked", "date_blocked", "source", "precedential_status",
            "sub_opinions__download_url", "sub_opinions__sha1",
            "sub_opinions__local_path", "sub_opinions__main_version_id",
        )[:len(originals)]
        used_urls, used_clusters = set(), set()
        for pk, blocked, blocked_day, source, status, locator, digest, path, main_version in witnesses:
            witness = originals.get(locator)
            if (
                not witness or locator == url or locator in used_urls or pk in used_clusters
                or blocked is not (blocked_day is not None) or status != "Unpublished"
                or source != ClusterSources.COURT_WEBSITE or main_version is not None
                or not path or witness[0] != digest
                or not Command.stored_archive_digest_matches(
                    path, digest, limit=LARGE_ARCHIVE_WITNESS_MAX_BYTES, sha256_digest=witness[1]
                )
            ):
                return False
            used_urls.add(locator)
            used_clusters.add(pk)
        return bool(used_clusters)

    @staticmethod
    def check_new_mexico_unlabelled_docket(item, court) -> None:
        expected = set(item["docket_numbers"].split(", "))
        streams = (
            "plain_text", "html", "html_with_citations", "html_columbia",
            "html_lawbox", "xml_harvard", "html_anon_2020", "xml_scan",
        )
        opinions = Opinion.objects.filter(
            Q(cluster__docket__docket_number__isnull=True)
            | Q(cluster__docket__docket_number__regex=r"^[[:space:]]*$"),
            cluster__docket__court=court,
            cluster__date_filed=item["case_dates"],
            main_version_id__isnull=True,
        ).annotate(**{f"head_{column}": Substr(column, 1, 4500) for column in streams})
        for parts in opinions.values_list(*(f"head_{column}" for column in streams)).iterator(chunk_size=25):
            for part in parts:
                if not part:
                    continue
                docket_tokens = {
                    re.sub(r"\s+", "", printed).upper()
                    for printed in re.findall(r"\bA\s*-\s*1\s*-\s*CA\s*-\s*[0-9]{5}\b", strip_tags(part), re.I)
                }
                if docket_tokens & expected:
                    raise InvalidDocumentError(
                        "New Mexico publisher original has a current same-day opinion with a blank structured docket"
                    )

    @staticmethod
    def check_archive_docket_edition(site, item, court, edition_urls, *, linked_archive=False) -> Docket | None:
        if (
            linked_archive and court.pk == "nmctapp"
            and site.court_id == NM_COURT_MEMORANDUM_SOURCE
        ):
            Command.check_new_mexico_unlabelled_docket(item, court)
        pattern = site.publisher_docket_family(item["docket_numbers"])
        fields = Q(docket_number__iregex=pattern)
        if getattr(site, "publisher_match_raw_docket", False) is True:
            fields |= Q(docket_number_raw__iregex=pattern)
        families = list(
            Docket.objects.filter(fields, court=court)
            .only("pk", "court_id", "blocked", "date_blocked", "docket_number",
                  "docket_number_raw", "case_name")
        )
        if any(
            docket.blocked is not False or docket.date_blocked is not None for docket in families
        ):
            raise InvalidDocumentError("Publisher docket family needs identity or access review")
        if not families:
            return
        selected = None
        official = item["docket_numbers"]
        if linked_archive:
            if len(families) != 1 or official != families[0].docket_number:
                raise InvalidDocumentError("Publisher docket family needs identity review")
            siblings = OpinionCluster.objects.filter(docket=families[0], date_filed=item["case_dates"])
            if siblings.exists() and not Command.match_reviewed_same_day(site, item, court, siblings):
                raise InvalidDocumentError("Publisher docket has an unverified same-day edition")
            return families[0]
        if len(families) > 1:
            exact = [
                docket for docket in families
                if docket.docket_number == docket.docket_number_raw == official
            ]
            if court.pk != "delsuperct" or len(exact) != 1:
                raise InvalidDocumentError("Publisher docket family needs identity or access review")
            caption = archive_caption_words(item.get("case_names"))
            saved_caption = archive_caption_words(exact[0].case_name)
            if not caption or caption != saved_caption:
                raise InvalidDocumentError("Publisher docket family needs identity or access review")
            selected = exact[0]
        elif court.pk == "delsuperct" and official != families[0].docket_number:
            docket = families[0]
            key = delaware_ccld_docket_key(official)
            if key and key == delaware_ccld_docket_key(docket.docket_number):
                caption = archive_caption_words(item.get("case_names"))
                if not delaware_alias_matches(
                    official, docket.docket_number, docket.docket_number_raw, caption, docket.case_name
                ):
                    raise InvalidDocumentError("Publisher docket family needs identity or access review")
                selected = docket
        siblings = Opinion.objects.filter(
            cluster__docket_id__in=[docket.pk for docket in families],
            cluster__date_filed=item["case_dates"],
        ).values_list("download_url", "cluster__blocked", "cluster__date_blocked", "cluster__docket_id")
        if any(
            url not in edition_urls or blocked is not False or blocked_date is not None
            or (selected is not None and docket_id != selected.pk)
            for url, blocked, blocked_date, docket_id in siblings.iterator(chunk_size=100)
        ):
            raise InvalidDocumentError("Publisher docket has an unverified same-day edition")
        return selected

    async def get_opinions_content(
        self, case_dict: dict, site, court, dup_checker, next_case_date
    ) -> list[tuple[dict, bytes, str]]:
        """Downloads opinions and checks if the content is duplicated

        :return: a list of dictionaries containing the binary content and the hash of the content
        """
        opinions_content = []
        opinions_to_download = []

        # this field is populated when usign cl_back_scrape_citations
        if case_dict.get("content"):
            content = case_dict.pop("content")
            opinions_content.append(
                (case_dict, content, sha1(force_bytes(content)))
            )
        elif case_dict.get("sub_opinions"):
            opinions_to_download = case_dict["sub_opinions"]
        else:
            opinions_to_download.append(case_dict)

        # download content
        for sub_opinion in opinions_to_download:
            try:
                content = await site.download_content(
                    sub_opinion["download_urls"], media_root=settings.MEDIA_ROOT
                )
            except (httpx.RemoteProtocolError, httpx.ReadError) as error:
                if site.court_id != CA10_ARCHIVE_SOURCE:
                    raise
                raise DisconnectedOpinionDownload from error
            opinions_content.append(
                (sub_opinion, content, sha1(force_bytes(content)))
            )

        checkpoint_urls = getattr(
            site, "published_original_checkpoint_urls", None
        )
        for metadata, content, sha1_hash in opinions_content:
            if site.court_id == ca5_editions.SOURCE:
                await ca5_editions.verify_original(metadata, content, sha1_hash)
            if (
                site.court_id in {
                    "juriscraper.opinions.united_states.federal_appellate.ca3_p",
                    "juriscraper.opinions.united_states.federal_appellate.ca3_u",
                }
                and await Opinion.objects.filter(
                    download_url=metadata["download_urls"],
                    cluster__docket__court_id=court.pk,
                    main_version__isnull=True,
                ).exclude(sha1=sha1_hash).aexists()
            ):
                raise InvalidDocumentError(
                    "Third Circuit publisher changed the bytes at a current opinion URL"
                )
            if (
                court.pk == "neb"
                or (
                    court.pk == "nev"
                    and case_dict["precedential_statuses"] == "Unpublished"
                )
                or (
                    getattr(site, "checkpoint_published_originals", False)
                    and (
                        checkpoint_urls is None
                        or metadata["download_urls"] in checkpoint_urls
                    )
                )
            ):
                # Nevada's non-precedential cases have different SHA1 sums
                # every time.

                # Nebraska updates the pdf causing the SHA1 to not match
                # the opinions in CL causing duplicates. See CL issue #1452
                # An opted-in archive's distinct document URLs identify its
                # records independently of equal bytes across separate dockets.

                lookup_params = {
                    "lookup_value": metadata["download_urls"],
                    "lookup_by": "download_url",
                }
            else:
                lookup_params = {
                    "lookup_value": sha1_hash,
                    "lookup_by": "sha1",
                }

            if site.court_id in CA9_SOURCES and await ca9_covered_by_companion(
                case_dict, content, sha1_hash
            ):
                logger.info(
                    "Ninth Circuit companion decision already held: %s",
                    metadata["download_urls"],
                )
                raise SingleDuplicateError(logger=logger)

            if (
                getattr(site, "verify_ca4_editions", False)
                and await ca4_editions.already_indexed(metadata, content, sha1_hash)
            ):
                logger.info(
                    "Fourth Circuit mirror already held: %s", metadata["download_urls"]
                )
                raise SingleDuplicateError(logger=logger)

            # Duplicates will raise errors
            try:
                await sync_to_async(dup_checker.press_on)(
                    Opinion,
                    case_dict["case_dates"],
                    next_case_date,
                    **lookup_params,
                )
            except SingleDuplicateError as exc:
                # track clusters if they have more than 1 sub opinions but one
                # of them is a duplicate
                if len(opinions_content) > 1:
                    logger.error(
                        "Cluster had 1 of %s duplicate sub opinion %s",
                        len(opinions_content),
                        opinions_to_download,
                        exc_info=True,
                    )
                raise exc

            if (
                site.court_id == ca7_editions.SOURCE
                and isinstance(content, bytes)
                and await sync_to_async(ca7_editions.already_indexed)(
                    metadata["download_urls"], content
                )
            ):
                logger.info(
                    "Seventh Circuit author-role alias already held: %s",
                    metadata["download_urls"],
                )
                raise SingleDuplicateError(logger=logger)

            # Not a duplicate, carry on
            logger.info(
                "Adding new document found at: %s",
                metadata["download_urls"].encode(),
            )
            dup_checker.reset()

        return opinions_content

    async def ingest_a_case(
        self,
        item,
        next_case_date: date | None,
        ocr_available: bool,
        site,
        dup_checker: DupChecker,
        court: Court,
        *,
        resolved_docket: Docket | None = None,
    ):
        opinions_content = await self.get_opinions_content(
            item, site, court, dup_checker, next_case_date
        )
        if getattr(site, "verify_ca4_editions", False):
            resolved_docket = await ca4_editions.resolve_public_docket(item)

        child_court = await sync_to_async(get_child_court)(
            item.get("child_courts", ""), court.id
        )
        publisher_text = item.get("verified_publisher_text")

        (
            docket,
            opinions,
            cluster,
            citations,
            originating_court_info,
        ) = await sync_to_async(make_objects)(
            item, child_court or court, opinions_content,
            resolved_docket=resolved_docket,
            qualified_archive_storage=(
                publisher_text is not None
                or site.court_id in CA9_SOURCES
                or getattr(site, "verify_ca4_editions", False)
                or callable(getattr(site, "qualify_publisher_original", None))
            ),
            qualified_archive_extension=".txt" if publisher_text is not None else ".pdf",
        )
        if publisher_text is not None:
            opinion, = opinions
            cluster.docket = docket
            opinion.cluster = cluster
            await sync_to_async(set_blocked_status)(opinion, publisher_text, "txt")

        await sync_to_async(save_everything)(
            items={
                "docket": docket,
                "opinions": opinions,
                "cluster": cluster,
                "citations": citations,
                "originating_court_information": originating_court_info,
            }
        )

        for opinion in opinions:
            if publisher_text is None:
                await self.queue_opinion_extraction(opinion.pk, site, ocr_available)
            else:
                await sync_to_async(find_citations_and_parentheticals_for_opinion_by_pks.apply_async)(
                    ([opinion.pk], False, False, True)
                )
            logger.info(
                "Successfully added opinion %s: %s",
                opinion.pk,
                item["case_names"].encode(),
            )

    @staticmethod
    async def queue_opinion_extraction(opinion_id, site, ocr_available):
        # Some registries provide authoritative docket, name, and filing date.
        # Still extract full text and citations without re-parsing that metadata.
        extraction_options = {}
        if getattr(site, "publisher_metadata_authoritative", False):
            extraction_options["extract_metadata"] = False
        if getattr(site, "assess_pdf_text_density", False):
            extraction_options["assess_pdf_text_density"] = True

        # The catalogue variants inherit the installed worker's native metadata
        # extraction methods; only their source-list discovery differs.
        extraction_module = CA9_CATALOGUE_EXTRACTION_MODULES.get(
            site.court_id, site.court_id
        )
        await sync_to_async(extract_opinion_content.delay)(
            opinion_id,
            ocr_available=ocr_available,
            juriscraper_module=extraction_module,
            percolate_opinion=True,
            **extraction_options,
        )

    @retry(
        TRANSIENT_SOURCE_ERRORS,
        tries=3,
        delay=5,
        backoff=2,
        logger=logger,
    )
    async def parse_and_scrape_site(self, mod, options: dict):
        try:
            if mod.__name__ == MICHIGAN_CATALOGUE:
                await self.scrape_michigan_catalogue(mod, options["full_crawl"])
                return
            if mod.__name__ == CA4_SOURCE and hasattr(mod, "OfficialRecentSite"):
                await self.scrape_fourth_circuit(mod)
                return
            try:
                site_options = {"save_response_fn": save_response}
                if mod.__name__ == CAVC_RECENT_SOURCE:
                    site_options["roster_path"] = (
                        Path(settings.MEDIA_ROOT) / "litigus" / "cavc-recent" / "pending.json"
                    )
                site = await mod.Site(**site_options).parse()
            except SocksProtocolError as exc:
                # HTTPX/httpcore lets this SOCKS handshake error escape outside
                # TransportError. Reuse the bounded retry on the same route.
                if exc.args != ("Malformed reply",):
                    raise
                raise TransientOpinionSourceError(
                    "SOCKS handshake did not return a valid reply"
                ) from exc
        except httpx.HTTPStatusError as exc:
            if 500 <= exc.response.status_code < 600:
                raise TransientOpinionSourceError(str(exc)) from exc
            raise
        await self.scrape_court(site, options["full_crawl"])
        held_originals = getattr(site, "publisher_original_hold_count", 0)
        if held_originals:
            raise CommandError(
                f"{site.court_id}: {held_originals} publisher row(s) "
                "held without a verified original"
            )

    async def scrape_fourth_circuit(self, mod):
        """Prefer court releases and also reconcile the bounded GovInfo roster."""
        incomplete = []
        for factory in (mod.OfficialRecentSite, mod.Site):
            async with factory(save_response_fn=save_response) as source:
                source.verify_ca4_editions = True
                await source.parse()
                try:
                    await self.scrape_court(source, full_crawl=True)
                except CommandError as exc:
                    logger.warning(
                        "Fourth Circuit publication review for %s: %s", source.url, exc
                    )
                    incomplete.append(source.url)
        if incomplete:
            raise CommandError(
                "Fourth Circuit publication review incomplete for "
                + ", ".join(incomplete)
            )

    async def scrape_michigan_catalogue(self, mod, full_crawl: bool):
        """Collect statewide once and use the native writer for each enabled circuit."""
        async with mod.Site(save_response_fn=save_response) as site:
            rows = await site.collect()
            circuits, holds = mod.partition_catalogue(rows)
            held_circuits = Counter(row["circuit"] for _, row in holds)
            logger.info("%s: Successfully found %s items.", mod.__name__, len(rows))

            court_ids = [f"micirct{circuit}" for circuit in site.catalogue_circuits]
            enabled = {
                court_id
                async for court_id in Court.objects.filter(
                    pk__in=court_ids, has_opinion_scraper=True
                ).values_list("pk", flat=True)
            }
            failed = []
            disabled = {}
            for circuit in site.catalogue_circuits:
                batch = circuits.get(circuit, [])
                if f"micirct{circuit}" not in enabled:
                    if batch:
                        disabled[circuit] = len(batch)
                    continue
                source_id = site.circuit_source_id(circuit)
                logger.info("Starting enabled scraper module: %s", source_id)
                try:
                    if batch:
                        await site.bind_circuit(circuit, batch)
                        await self.scrape_court(site, full_crawl)
                    elif held_circuits[None]:
                        raise CommandError("Cannot certify an empty circuit from an incomplete roster")
                    else:
                        logger.info("%s: Successfully found 0 items.", source_id)
                    if held_circuits[circuit]:
                        raise CommandError(
                            f"{held_circuits[circuit]} listed originals need identity review"
                        )
                except CommandError as exc:
                    failed.append(source_id)
                    logger.error("Enabled scraper module failed: %s", source_id)
                    logger.warning("%s: %s", source_id, exc)
                except Exception as exc:
                    logger.error("Enabled scraper module failed: %s", source_id)
                    raise CommandError(f"Michigan source stopped at {source_id}: {exc}") from exc

            if failed or holds or disabled:
                reasons = dict(Counter(reason for reason, _ in holds))
                raise CommandError(
                    "Michigan catalogue incomplete. "
                    f"Held listings by reason: {reasons}. "
                    f"Disabled circuit listing counts: {disabled}. "
                    f"Failed circuit sources: {', '.join(failed) or 'none'}."
                )

    def handle(self, *args, **options):
        super().handle(*args, **options)
        global die_now

        # this line is used for handling SIGTERM (CTRL+4), so things can die
        # safely
        signal.signal(signal.SIGTERM, signal_handler)

        module_strings = build_module_list(options["court_id"])
        if not len(module_strings):
            raise CommandError("Unable to import module or package. Aborting.")

        inventory_output = options.get("source_inventory_json")
        if options.get("source_inventory_only") and not inventory_output:
            raise CommandError(
                "--source-inventory-only requires --source-inventory-json"
            )
        if inventory_output:
            self.write_source_inventory(module_strings, inventory_output)
        if options.get("source_inventory_only"):
            return

        logger.info("Starting up the scraper.")
        num_courts = len(module_strings)
        wait = (options["rate"] * 60) / num_courts
        failed_modules: set[str] = set()
        transient_failures: list[tuple[str, ModuleType]] = []
        i = 0
        while i < num_courts:
            # this catches SIGTERM, so the code can be killed safely.
            if die_now:
                logger.info("The scraper has stopped.")
                sys.exit(1)

            package, module = module_strings[i].rsplit(".", 1)

            mod = __import__(
                f"{package}.{module}", globals(), locals(), [module]
            )
            module_string = module_strings[i]
            court_id = mod.Site().court_id.split(".")[-1].split("_")[0]
            if not Court.objects.get(id=court_id).has_opinion_scraper:
                logger.info(f"{court_id} is currently disabled.")
                i += 1
                continue
            logger.info("Starting enabled scraper module: %s", module_string)
            try:
                async_to_sync(self.parse_and_scrape_site)(mod, options)
            except TRANSIENT_SOURCE_ERRORS as e:
                if options["daemon"]:
                    failed_modules.add(module_string)
                    logger.error(
                        "Enabled scraper module failed: %s", module_string
                    )
                    capture_exception(
                        e, fingerprint=[module_string, "{{ default }}"]
                    )
                    logger.debug(traceback.format_exc())
                else:
                    transient_failures.append((module_string, mod))
                    logger.warning(
                        "Enabled scraper module queued for delayed retry: "
                        "%s: %s",
                        module_string,
                        e,
                    )
            except Exception as e:
                failed_modules.add(module_string)
                logger.error(
                    "Enabled scraper module failed: %s", module_string
                )
                capture_exception(
                    e, fingerprint=[module_string, "{{ default }}"]
                )
                logger.debug(traceback.format_exc())
            last_court_in_list = i == (num_courts - 1)
            daemon_mode = options["daemon"]
            if last_court_in_list:
                if not daemon_mode:
                    break
                else:
                    logger.info(
                        "All jurisdictions done. Looping back to "
                        "the beginning because daemon mode is enabled."
                    )
                    i = 0
            else:
                i += 1
            time.sleep(wait)

        if transient_failures and not options["daemon"]:
            logger.info(
                "Waiting %s seconds before retrying %s transient scraper "
                "module(s).",
                DELAYED_RETRY_SECONDS,
                len(transient_failures),
            )
            time.sleep(DELAYED_RETRY_SECONDS)
            for module_string, mod in transient_failures:
                logger.info(
                    "Retrying enabled scraper module after transient "
                    "failure: %s",
                    module_string,
                )
                try:
                    async_to_sync(self.parse_and_scrape_site)(mod, options)
                except Exception as e:
                    failed_modules.add(module_string)
                    logger.error(
                        "Enabled scraper module failed: %s", module_string
                    )
                    capture_exception(
                        e, fingerprint=[module_string, "{{ default }}"]
                    )
                    logger.debug(traceback.format_exc())
                else:
                    logger.info(
                        "Enabled scraper module recovered after delayed "
                        "retry: %s",
                        module_string,
                    )

        logger.info("The scraper has stopped.")
        if failed_modules:
            raise CommandError(
                f"{len(failed_modules)} enabled scraper module(s) failed: "
                f"{', '.join(sorted(failed_modules))}"
            )
