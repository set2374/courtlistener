from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from pypdf import PdfWriter
from pypdf.errors import PdfReadError

from doctor.tasks import get_page_count


class PageCountFallbackTest(TestCase):
    def test_successful_pdf_does_not_start_qpdf(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "ordinary.pdf"
            pdf = PdfWriter()
            for _ in range(2):
                pdf.add_blank_page(width=200, height=200)
            pdf.write(path)
            with patch("doctor.tasks.subprocess.run") as fallback:
                self.assertEqual(get_page_count(path, "pdf"), 2)
            fallback.assert_not_called()

    def test_non_pdf_never_starts_either_reader(self):
        with (
            patch("doctor.tasks.PdfReader") as reader,
            patch("doctor.tasks.subprocess.run") as fallback,
        ):
            self.assertIsNone(get_page_count("/tmp/document.txt", "txt"))
        reader.assert_not_called()
        fallback.assert_not_called()

    def test_native_fallback_handles_a_positive_count(self):
        path = Path("/tmp/source.pdf")
        with (
            patch("doctor.tasks.PdfReader", side_effect=PdfReadError),
            patch("doctor.tasks.subprocess.run", return_value=SimpleNamespace(stdout="10\n")) as fallback,
        ):
            self.assertEqual(get_page_count(path, "pdf"), 10)
        fallback.assert_called_once_with(
            ["qpdf", "--show-npages", str(path)],
            capture_output=True, check=True, text=True, timeout=8,
        )

    def test_timeout_warning_and_malformed_output_keep_unknown_count(self):
        responses = (
            subprocess.TimeoutExpired("qpdf", 8),
            subprocess.CalledProcessError(3, "qpdf", output="10"),
            FileNotFoundError("qpdf"),
            SimpleNamespace(stdout="invalid"),
            SimpleNamespace(stdout="-1"),
            SimpleNamespace(stdout="0"),
        )
        with patch("doctor.tasks.PdfReader", side_effect=PdfReadError):
            for response in responses:
                with self.subTest(response=response), patch(
                    "doctor.tasks.subprocess.run", side_effect=[response]
                ):
                    self.assertEqual(get_page_count("/tmp/source.pdf", "pdf"), 0)
