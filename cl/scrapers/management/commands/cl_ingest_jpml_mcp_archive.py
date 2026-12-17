"""Pass exact qualified public originals to the native archive scraper."""
from datetime import date, datetime
from hashlib import sha1, sha256
import json
from pathlib import Path
import re

from asgiref.sync import async_to_sync
from django.core.management.base import BaseCommand, CommandError
from django.db.models import Q
from juriscraper.lib.exceptions import InvalidDocumentError

from cl.scrapers.management.commands.cl_scrape_opinions import Command as ArchiveController
from cl.search.cluster_sources import ClusterSources
from cl.search.models import Docket, Opinion

SOURCE = "https://www.jpml.uscourts.gov/multicircuit-petitions"
PDF_URL = re.compile(
    r"https://www\.jpml\.uscourts\.gov/sites/jpml/files/MCP-(?P<docket>[1-9][0-9]*)-"
    r"Consolidation_Order-(?P<date>[0-9]{1,2}-[0-9]{1,2}-20[0-9]{2})\.pdf"
)
PDF_NAME = re.compile(r"[A-Za-z0-9_-]+\.pdf")
DOCKET_LABEL = re.compile(r"MCP No\. ([1-9][0-9]*)")
MAX_BATCH = 250
MAX_PDF_BYTES = 40_000_000
MAX_BATCH_BYTES = 100_000_000


class FrozenPanelSite(list):
    court_id = "jpml_verified_mcp_archive"
    url = SOURCE
    cookies = {}
    checkpoint_published_originals = True
    audit_checkpoint_originals = True
    publisher_match_raw_docket = True
    publisher_metadata_authoritative = True
    assess_pdf_text_density = True
    # Court consolidation orders do not need attribution of opinion type
    # beyond the native direction used for public court documents.
    status = "Unknown"

    def __init__(self, manifest):
        if manifest.is_symlink() or not manifest.is_file() or manifest.stat().st_size > 500_000:
            raise ValueError("Multicircuit batch is not a bounded regular manifest")
        raw = manifest.read_bytes()
        rows = json.loads(raw)
        if not isinstance(rows, list) or not 1 <= len(rows) <= MAX_BATCH:
            raise ValueError("Invalid size for a multicircuit batch")
        self.hash = sha256(raw).hexdigest()
        self.originals = {}
        total = 0
        for row in rows:
            receipt = row["receipt"]
            label = receipt["docket_number"]
            docket = DOCKET_LABEL.fullmatch(label)
            filed = date.fromisoformat(receipt["date_filed"])
            doc = receipt["document_number"]
            address = receipt["published_pdf_url"]
            title = receipt["case_name"].strip()
            expected = PDF_URL.fullmatch(address)
            if (
                receipt["court_id"] != "jpml" or docket is None or expected is None
                or expected["docket"] != docket[1] or datetime.strptime(expected["date"], "%m-%d-%Y").date() != filed
                or type(doc) is not int or doc < 1 or row["granule"] != f"JPML-MCP-{docket[1]}-{doc}"
                or not 1 <= len(title) <= 1000 or address in self.originals
            ):
                raise ValueError("Multicircuit receipt has inconsistent or reused identity")
            basename = row["pdf_file"]
            if not PDF_NAME.fullmatch(basename):
                raise ValueError("Invalid multicircuit archive filename")
            pdf = manifest.parent / basename
            if pdf.is_symlink() or not pdf.is_file() or not 0 < pdf.stat().st_size <= MAX_PDF_BYTES:
                raise ValueError("The original PDF is not a bounded regular file")
            total += pdf.stat().st_size
            if total > MAX_BATCH_BYTES:
                raise ValueError("Multicircuit batch exceeds its original-file budget")
            self.originals[address] = pdf, receipt["sha1"], row["sha256"]
            self.append(dict(case_names=title, docket_numbers=label, case_dates=filed,
                             date_filed_is_approximate=False, download_urls=address, blocked_statuses=False,
                             precedential_statuses=self.status, cluster_source=ClusterSources.DIRECT_COURT_INPUT,
                             types=Opinion.TRIAL_COURT))
        # Validate every original before invoking the native writer.
        for address in self.originals:
            self.read_original(address)

    def read_original(self, address):
        path, one, two = self.originals[address]
        if path.is_symlink():
            raise InvalidDocumentError("Multicircuit original became a link")
        with path.open("rb") as source:
            data = source.read(MAX_PDF_BYTES + 1)
        if len(data) > MAX_PDF_BYTES or not data.startswith(b"%PDF-") or (sha1(data).hexdigest(), sha256(data).hexdigest()) != (one, two):
            raise InvalidDocumentError("Multicircuit original no longer matches its receipt")
        return data

    async def download_content(self, url, *, media_root):
        return self.read_original(url)

    @staticmethod
    def publisher_original_aliases(url):
        return ()

    @staticmethod
    def publisher_docket_family(label):
        docket = DOCKET_LABEL.fullmatch(label)[1]
        return rf"^MCP(?: No\.[ ]*|[ -]){docket}$"

    async def qualify_publisher_original(self, item, _data):
        pattern = self.publisher_docket_family(item["docket_numbers"])
        if await Docket.objects.filter(
            Q(docket_number__iregex=pattern) | Q(docket_number_raw__iregex=pattern), court_id="jpml",
        ).aexists():
            raise InvalidDocumentError("Multicircuit docket already exists without this verified filing")


class Command(BaseCommand):
    def add_arguments(self, parser):
        parser.add_argument("--batch", type=Path, required=True)

    def handle(self, *args, **options):
        try:
            archive = FrozenPanelSite(options["batch"])
        except (OSError, ValueError, KeyError, TypeError, AttributeError, InvalidDocumentError) as error:
            raise CommandError("Invalid verified multicircuit batch") from error
        status = "submitted"
        try:
            async_to_sync(ArchiveController().scrape_court)(archive, full_crawl=True)
        except CommandError as error:
            if not re.fullmatch(r"Requeued [1-9][0-9]* publisher originals pending text extraction", str(error)):
                raise
            status = "extraction_requeued"
        self.stdout.write(json.dumps({"status": status, "receipts": len(archive)}))
