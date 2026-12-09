"""Validate the issuing docket and date before admitting a Fifth Circuit PDF."""

from io import BytesIO
import re
from urllib.parse import urlsplit

from juriscraper.lib.exceptions import InvalidDocumentError
from juriscraper.opinions.united_states.federal_appellate import ca5

from cl.lib.microservice_utils import microservice
from cl.search.models import Opinion

SOURCE = ca5.Site.__module__
DOCKET = re.compile(r"\d{2}-\d{5}")
DOCKET_LINE = re.compile(
    r"(?m)^[ \t]*Nos?\.[ \t]+(\d{2}-\d{5}\b"
    r"(?:[ \t]*(?:[,;&]|and)[ \t]*\d{2}-\d{5}\b)*)"
)
CAPTION_END = re.compile(
    r"(?mi)^[ \t]*(?:Before\b|Per Curiam\b|ORDER\s*:)"
)


def matches_case_cover(text, docket, filed):
    if not DOCKET.fullmatch(docket):
        return False
    cover = "\n".join(text.split("\f", 3)[:3])[:7200]
    end = CAPTION_END.search(cover)
    if end is not None:
        cover = cover[:end.start()]
    words = " ".join(cover.split())
    dockets = {
        number
        for line in DOCKET_LINE.findall(cover)
        for number in DOCKET.findall(line)
    }
    day = rf"\b{filed:%B}\s+0?{filed.day}\s*,\s*{filed.year}\b"
    return (
        "united states court of appeals for the fifth circuit" in words.casefold()
        and docket in dockets
        and re.search(day, words, re.IGNORECASE) is not None
    )


async def verify_original(item, content, digest):
    url = item["download_urls"]
    parts = urlsplit(url)
    section = {"Published": "pub", "Unpublished": "unpub"}.get(item["precedential_statuses"])
    if (
        (parts.scheme, parts.netloc, parts.query, parts.fragment)
        != ("https", "www.ca5.uscourts.gov", "", "")
        or section is None
        or not re.fullmatch(rf"/opinions/{section}/\d{{2}}/[^/]+\.pdf", parts.path)
        or not isinstance(content, bytes)
        or not content.startswith(b"%PDF-")
    ):
        raise InvalidDocumentError("Unverified Fifth Circuit publication URL or PDF")

    current_at_url = Opinion.objects.filter(
        download_url__in=(url, "http://" + url.removeprefix("https://")),
        cluster__docket__court_id="ca5",
        main_version__isnull=True,
    )
    exact_current = current_at_url.filter(sha1=digest)
    stored = await exact_current.order_by("pk").values_list("plain_text").afirst()
    if stored is None and await current_at_url.aexists():
        raise InvalidDocumentError(
            "Fifth Circuit publisher changed the bytes at a current opinion URL"
        )
    docket, filed = item["docket_numbers"], item["case_dates"]
    if stored and stored[0] and matches_case_cover(stored[0], docket, filed):
        return

    with BytesIO(content) as original:
        extraction = await microservice("document-extract", file=original, file_type="pdf")
    extraction.raise_for_status()
    text = extraction.json().get("content")
    if not isinstance(text, str) or not matches_case_cover(text, docket, filed):
        raise InvalidDocumentError("Fifth Circuit PDF conflicts with the listed docket or filing date")
