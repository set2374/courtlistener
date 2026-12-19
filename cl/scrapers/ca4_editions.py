"""Bind the Fourth Circuit's court originals to verified GovInfo editions."""

import re
from datetime import datetime
from io import BytesIO
from urllib.parse import urlsplit

from juriscraper.lib.exceptions import InvalidDocumentError
from juriscraper.opinions.united_states.federal_appellate import ca4

from cl.lib.microservice_utils import microservice
from cl.recap.mergers import find_docket_object
from cl.search.models import Docket, Opinion

GOVINFO_ORIGINAL = re.compile(
    r"https://www\.govinfo\.gov/content/pkg/USCOURTS-ca4-"
    r"(?P<docket>\d{2}-\d{5})/pdf/USCOURTS-ca4-(?P=docket)-\d+\.pdf"
)
DOCKET = re.compile(r"(\d{2})-(\d{1,5})")
CAPTION_DOCKETS = re.compile(
    r"(?m)^[ \t]*Nos?\.[ \t]+(\d{2}-\d{1,5}(?:\(L\))?"
    r"(?:[ \t]*(?:[,;&]|and)[ \t]*(?:Nos?\.[ \t]+)?"
    r"\d{2}-\d{1,5}(?:\(L\))?)*)[ \t]*$"
)
CAPTION_END = re.compile(
    r"(?mi)^[ \t]*(?:Appeals? from|On (?:Appeal|Petition|Remand)|"
    r"Argued:|Submitted:|Decided:|Before\b)"
)
WITNESS_FIELDS = (
    "download_url",
    "plain_text",
    "cluster__precedential_status",
    "cluster__blocked",
    "cluster__date_blocked",
    "cluster__docket__blocked",
    "cluster__docket__date_blocked",
)


def docket_identity(value):
    match = DOCKET.fullmatch(value)
    if match is None:
        raise InvalidDocumentError("Unrecognized Fourth Circuit docket format")
    return match[1], int(match[2])


def official_url(url):
    parts = urlsplit(url)
    return (
        (parts.scheme, parts.netloc, parts.query, parts.fragment)
        == ("https", "www.ca4.uscourts.gov", "", "")
        and ca4.OfficialRecentSite.pdf_path.fullmatch(parts.path.lstrip("/"))
        is not None
    )


def original_cover(text):
    return "\n".join(text.split("\f", 3)[:3])[:9000]


def caption_dockets(text, item, *, direct):
    cover = original_cover(text)
    compact = " ".join(cover.split())
    if (
        "UNITED STATES COURT OF APPEALS FOR THE FOURTH CIRCUIT"
        not in compact[:600]
    ):
        raise InvalidDocumentError(
            "Fourth Circuit original lacks its court heading"
        )
    end = CAPTION_END.search(cover)
    if end is None:
        raise InvalidDocumentError("Fourth Circuit original lacks a caption boundary")
    dockets = {
        (year, int(number))
        for match in CAPTION_DOCKETS.finditer(cover[: end.start()])
        for year, number in DOCKET.findall(match[1])
    }
    if docket_identity(item["docket_numbers"]) not in dockets:
        raise InvalidDocumentError("Fourth Circuit original lacks its listed docket")
    if direct:
        day = item["case_dates"]
        decision_date = rf"\bDecided:\s+{day:%B}\s+0?{day.day},\s+{day.year}\b"
        if not re.search(decision_date, compact):
            raise InvalidDocumentError(
                "Fourth Circuit original conflicts with its listed date"
            )
        status = re.escape(item["precedential_statuses"].upper())
        if not re.search(rf"(?m)^[ \t]*{status}[ \t]*$", cover[:600]):
            raise InvalidDocumentError(
                "Fourth Circuit original conflicts with its listed status"
            )
    return dockets


def searchable_witness(row, status):
    _, _, stored_status, cluster_blocked, cluster_date, docket_blocked, docket_date = row
    if stored_status != status:
        return False
    return not docket_blocked and docket_date is None and (
        (not cluster_blocked and cluster_date is None)
        or (status == "Unpublished" and cluster_blocked and cluster_date is not None)
    )


async def verify_current_amendment(item, digest):
    """Resolve an amendment notice only to its verified current public edition."""
    year, number = docket_identity(item["docket_numbers"])
    matches = Opinion.objects.filter(
        cluster__docket__court_id="ca4",
        cluster__docket__docket_number__regex=rf"^{year}-0*{number}$",
        cluster__date_filed__lte=item["case_dates"],
        main_version__isnull=True,
        download_url=item["download_urls"],
        sha1=digest,
    ).values_list(*WITNESS_FIELDS)[:2]
    witnesses = [witness async for witness in matches]
    if not witnesses:
        return False
    if (
        len(witnesses) != 1
        or not (witnesses[0][1] or "").strip()
        or not searchable_witness(witnesses[0], item["precedential_statuses"])
    ):
        raise InvalidDocumentError("Fourth Circuit amended edition requires verification")
    return True


def printed_editions(text):
    cover = original_cover(text)
    amendment = re.findall(
        r"(?m)^[ \t]*Amended:[ \t]+([A-Z][a-z]+[ \t]+\d{1,2},[ \t]+\d{4})[ \t]*$",
        cover,
    )
    if not amendment:
        return None
    original = re.findall(r"\bDecided:[ \t]+([A-Z][a-z]+[ \t]+\d{1,2},[ \t]+\d{4})", cover)
    try:
        decided, = {datetime.strptime(value, "%B %d, %Y").date() for value in original}
        amended, = {datetime.strptime(value, "%B %d, %Y").date() for value in amendment}
    except ValueError as exc:
        raise InvalidDocumentError("Fourth Circuit edition has ambiguous printed dates") from exc
    if decided >= amended:
        raise InvalidDocumentError("Fourth Circuit amendment does not follow its decision")
    return decided, amended


async def review_published_amendment(item, text, digest, *, announced, editions):
    """Admit distinct public amendments and protect prior date aliases."""
    if editions is None:
        raise InvalidDocumentError("Fourth Circuit amended edition lacks a printed amendment date")
    decided, amended = editions
    if item["precedential_statuses"] != "Published" or item["case_dates"] != (amended if announced else decided):
        raise InvalidDocumentError("Fourth Circuit amendment disagrees with its release listing")
    original_item = dict(item, case_dates=decided)
    dockets = caption_dockets(text, original_item, direct=True)
    year, number = docket_identity(item["docket_numbers"])
    copies = Opinion.objects.filter(
        cluster__docket__court_id="ca4",
        cluster__docket__docket_number__regex=rf"^{year}-0*{number}$",
        main_version__isnull=True,
        download_url__iexact=item["download_urls"],
    ).exclude(local_path="")
    witnesses = [
        row async for row in copies.filter(cluster__date_filed=decided)
        .exclude(sha1=digest).exclude(sha1="")
        .values_list(*WITNESS_FIELDS)[:2]
    ]
    if (
        len(witnesses) != 1
        or not searchable_witness(witnesses[0], "Published")
        or caption_dockets(witnesses[0][1] or "", original_item, direct=True) != dockets
    ):
        raise InvalidDocumentError("Fourth Circuit amendment lacks a unique public prior edition")

    docket_pattern = "|".join(
        f"{year}-0*{number}" for year, number in sorted(dockets)
    )
    successors = []
    distributor_candidates = False
    async for row in Opinion.objects.filter(
        cluster__docket__court_id="ca4",
        cluster__docket__docket_number__regex=(
            rf"(^|[,;][[:space:]]*)({docket_pattern})([[:space:]]*[,;]|$)"
        ),
        cluster__date_filed=amended,
        main_version__isnull=True,
    ).values_list(*WITNESS_FIELDS, "sha1", "local_path"):
        govinfo = GOVINFO_ORIGINAL.fullmatch(row[0] or "")
        if govinfo and docket_identity(govinfo["docket"]) in dockets:
            # Independent distributor copies cannot establish the court's
            # successor identity or authorize admission of a new edition.
            distributor_candidates = True
            continue
        successors.append(row)
        if len(successors) > 1:
            break
    if not successors and not distributor_candidates and announced:
        return False  # The native writer will store the amendment at its listed date.
    if len(successors) == 1:
        *witness, stored_digest, local_path = successors[0]
        if (
            stored_digest == digest
            and local_path
            and searchable_witness(witness, "Published")
            and (witness[0] or "").casefold() == item["download_urls"].casefold()
        ):
            return True  # The current bytes belong to the stored amendment, not the older listing.
    raise InvalidDocumentError("Fourth Circuit amendment lacks a unique stored successor")


async def already_indexed(item, content, digest):
    """Use verified copies as duplicate evidence before the existing writer runs."""
    url = item["download_urls"]
    direct = official_url(url)
    govinfo = GOVINFO_ORIGINAL.fullmatch(url)
    if not direct and govinfo is None:
        raise InvalidDocumentError("Unverified Fourth Circuit publication URL")
    if govinfo and docket_identity(govinfo["docket"]) != docket_identity(
        item["docket_numbers"]
    ):
        raise InvalidDocumentError(
            "GovInfo package conflicts with the listed docket"
        )
    status, filed = item["precedential_statuses"], item["case_dates"]
    announced = direct and item.get("other_dates") == ca4.amended_release_date(filed)
    if announced and await verify_current_amendment(item, digest):
        return True
    current = Opinion.objects.filter(
        cluster__docket__court_id="ca4",
        cluster__date_filed=filed,
        main_version__isnull=True,
    )
    exact = await current.filter(sha1=digest).values_list(*WITNESS_FIELDS).afirst()
    if exact is not None:
        if not searchable_witness(exact, status):
            raise InvalidDocumentError("Fourth Circuit original needs access or status review")
        return False  # Leave byte-identical copies to the native duplicate check.
    if not isinstance(content, bytes) or not content.startswith(b"%PDF-"):
        raise InvalidDocumentError("Fourth Circuit original is not a PDF")
    with BytesIO(content) as original:
        extraction = await microservice("document-extract", file=original, file_type="pdf")
    extraction.raise_for_status()
    text = extraction.json().get("content")
    if not isinstance(text, str) or not text.strip():
        raise InvalidDocumentError("Fourth Circuit original has no extracted text")
    editions = printed_editions(text) if direct else None
    if announced or editions is not None:
        return await review_published_amendment(
            item, text, digest, announced=announced, editions=editions
        )
    dockets = caption_dockets(text, item, direct=direct)
    docket_pattern = "|".join(f"{year}-0*{number}" for year, number in sorted(dockets))
    candidates = current.filter(
        cluster__docket__docket_number__regex=(
            rf"(^|[,;][[:space:]]*)({docket_pattern})([[:space:]]*[,;]|$)"
        )
    ).values_list(*WITNESS_FIELDS)
    found_candidate = False
    async for candidate in candidates:
        found_candidate = True
        stored_url, stored_text, *_ = candidate
        if not stored_text or not searchable_witness(candidate, status):
            continue
        stored_govinfo = GOVINFO_ORIGINAL.fullmatch(stored_url or "")
        if (
            direct
            and stored_govinfo
            and docket_identity(stored_govinfo["docket"]) in dockets
            and ca4.matches_govinfo_edition(
                text, stored_text, stored_govinfo["docket"], filed
            )
        ):
            return True
        if (
            govinfo
            and stored_url
            and official_url(stored_url)
            and ca4.matches_govinfo_edition(
                stored_text, text, govinfo["docket"], filed
            )
        ):
            return True
        if (
            govinfo
            and stored_govinfo
            and docket_identity(stored_govinfo["docket"]) in dockets
            and ca4.matches_govinfo_mirrors(
                text, govinfo["docket"], stored_text, stored_govinfo["docket"], filed
            )
        ):
            return True
    if found_candidate:
        raise InvalidDocumentError("Fourth Circuit same-day edition requires verification")
    return False


async def resolve_public_docket(item):
    """Reuse a unique public docket without letting the writer change its flags."""
    year, number = docket_identity(item["docket_numbers"])
    variants = {f"{year}-{number:0{width}}" for width in range(1, 6)}
    matches = Docket.objects.filter(court_id="ca4", docket_number__in=variants)[:2]
    dockets = [docket async for docket in matches]
    if len(dockets) > 1 or any(
        docket.blocked or docket.date_blocked for docket in dockets
    ):
        raise InvalidDocumentError("Fourth Circuit docket needs identity or access review")
    if dockets:
        return dockets[0]
    native_match = await find_docket_object(
        "ca4", None, item["docket_numbers"], None, None, None, allow_create=False
    )
    if native_match is not None:
        if (
            native_match.blocked
            or native_match.date_blocked
            or native_match.docket_number not in variants
        ):
            raise InvalidDocumentError("Fourth Circuit docket needs identity or access review")
        return native_match
