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
PAGE_ONE_STAMP = re.compile(
    rf"\A[ \t\r\n]*Case:[ \t]+(?P<docket>{DOCKET.pattern})[ \t]+"
    r"Document:[ \t]+[1-9]\d*(?:-[1-9]\d*)?[ \t]+Page:[ \t]+1[ \t]+"
    r"Date Filed:[ \t]+(?P<date>\d{2}/\d{2}/\d{4})[ \t]*\r?\n"
)
OTHER_EDITION_SIGNAL = re.compile(
    r"(?im)^[ \t]*Case:|\b(?:REVISED|AMENDED|FILED|CORRECTED)\b|"
    r"\b(?:[a-z]{3,9}\.?\s+\d{1,2},?\s+\d{4}|\d{1,2}/\d{1,2}/\d{2,4})\b"
)


def matches_case_cover(text, docket, filed):
    if not DOCKET.fullmatch(docket):
        return False
    pages = text[:7200].split("\f", 3)[:3]
    cover = CAPTION_END.split("\n".join(pages), maxsplit=1)[0]
    first_page = pages[0][:len(cover)]
    stamp = PAGE_ONE_STAMP.match(first_page)
    if stamp and stamp["date"] != filed.strftime("%m/%d/%Y"):
        return False

    day = rf"\b{filed:%B}\s+0?{filed.day}\s*,\s*{filed.year}\b"
    if not re.search(day, cover, re.IGNORECASE):
        # A stamp alone cannot prove the caption. Require the independent
        # court and docket on page one and hold competing edition dates.
        if not stamp or stamp["docket"] != docket:
            return False
        cover = first_page[stamp.end():]
        if OTHER_EDITION_SIGNAL.search(cover):
            return False
    words = " ".join(cover.split())
    dockets = {
        number
        for line in DOCKET_LINE.findall(cover)
        for number in DOCKET.findall(line)
    }
    return (
        "united states court of appeals for the fifth circuit" in words.casefold()
        and docket in dockets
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
