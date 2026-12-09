"""Recognize identical Seventh Circuit PDFs listed under separate author roles."""

import re
from urllib.parse import unquote

from cl.lib.crypto import sha1
from cl.search.models import Opinion

SOURCE = "juriscraper.opinions.united_states.federal_appellate.ca7"
DECISION = re.compile(
    r"(?P<case_url>https://media\.ca7\.uscourts\.gov/cgi-bin/OpinionsWeb/"
    r"processWebInputExternal\.pl\?Submit=Display&Path=Y(?P<year>[0-9]{4})/"
    r"D(?P<month>[0-9]{2})-(?P<day>[0-9]{2})/C:(?P<docket>[0-9]{2}-[0-9]{4}):J:)"
    r"(?P<judge>[^:\s]+):(?:aut|con|dis|condis):T:fnOp:"
    r"N:(?P<number>[0-9]+):S:(?P<sequence>[0-9]+)"
)
ENVELOPE = re.compile(
    rb"Cas:(?P<docket>[0-9]{2}-[0-9]{4}):Typ:[a-z]+"
    rb":Dat:(?P<date>[0-9]{2}/[0-9]{2}/[0-9]{4})"
    rb":Jud:(?P<judge>[^:\r\n]+):Doc:FinalOpinion:Now:[^\r\n]+:Cap:[^\r\n]+\r?\n"
)


def opinion_pdf(document, content):
    if content.startswith(b"%PDF-"):
        return content

    envelope, separator, pdf = content.partition(b"\n")
    if not separator or not pdf.startswith(b"%PDF-"):
        return None
    if not (match := ENVELOPE.fullmatch(envelope + separator)):
        return None

    filed = f"{document['month']}/{document['day']}/{document['year']}"
    if (
        match["date"] == filed.encode("ascii")
        and match["docket"] == document["docket"].encode("ascii")
        and match["judge"] == document["judge"].encode()
    ):
        return pdf
    return None


def already_indexed(url, content):
    if not (document := DECISION.fullmatch(unquote(url))):
        return False
    if not (pdf := opinion_pdf(document, content)):
        return False

    candidates = Opinion.objects.filter(
        download_url__startswith=document["case_url"],
        cluster__docket__court_id="ca7",
        main_version__isnull=True,
    ).only("download_url", "local_path", "sha1")
    for opinion in candidates:
        stored = DECISION.fullmatch(unquote(opinion.download_url))
        if not stored or any(
            stored[field] != document[field]
            for field in ("case_url", "number", "sequence")
        ):
            continue
        if not opinion.local_path:
            continue
        with opinion.local_path.open("rb") as stream:
            original = stream.read()
        if sha1(original) == opinion.sha1 and opinion_pdf(stored, original) == pdf:
            return True
    return False
