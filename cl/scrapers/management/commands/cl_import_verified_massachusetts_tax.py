"""Apply verified Massachusetts Appellate Tax Board reports through native intake."""

import re
from urllib.parse import urlsplit

from cl.scrapers.management.commands.cl_import_verified_maryland_tax import (
    Command as VerifiedTaxDecisionCommand,
    TaxDecisionSource,
)

HOST = "www.mass.gov"
CATALOGUE = f"https://{HOST}/lists/atb-findings-of-fact-and-reports"
COURT = "masstaxbd"
PDF_PATH = re.compile(r"/doc/[a-z0-9-]+/download")


def official_url(url):
    parts = urlsplit(url)
    return (
        parts.scheme == "https"
        and parts.netloc == HOST
        and not parts.query
        and not parts.fragment
        and PDF_PATH.fullmatch(parts.path) is not None
    )


class Command(VerifiedTaxDecisionCommand):
    help = __doc__
    source = TaxDecisionSource(
        "Massachusetts", CATALOGUE, COURT, (COURT,), official_url,
        max_docket_length=640, original_formats=("pdf", "doc", "docx"),
    )
