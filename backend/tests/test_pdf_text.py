"""Digital pages are read with pdftotext, falling back to PyMuPDF."""
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import pymupdf

import config
from processing import pdf_extractor

# Long enough to pass the "is this page really digital text" check.
LINE = "Sahitya Setu reads the book page by page and keeps every word it finds here."


def make_pdf(path: Path, pages) -> Path:
    doc = pymupdf.open()
    for text in pages:
        doc.new_page().insert_text((72, 72), text)
    doc.save(str(path))
    return path


class PopplerText(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pdf = make_pdf(Path(tmp.name) / "book.pdf", [f"One. {LINE}", f"Two. {LINE}"])

    def test_poppler_text_is_used_when_available(self):
        pages = [f"Poppler one. {LINE}", f"Poppler two. {LINE}"]
        with mock.patch.object(pdf_extractor, "_poppler_text", return_value=pages):
            out = pdf_extractor.extract_pages(self.pdf, use_ocr=False)
        self.assertEqual([p.text[:12] for p in out], ["Poppler one.", "Poppler two."])
        self.assertEqual([p.source for p in out], ["digital", "digital"])

    def test_pymupdf_is_used_when_poppler_is_not(self):
        with mock.patch.object(pdf_extractor, "_poppler_text", return_value=None):
            out = pdf_extractor.extract_pages(self.pdf, use_ocr=False)
        self.assertEqual([p.text[:4] for p in out], ["One.", "Two."])

    def test_missing_pdftotext_returns_none(self):
        with mock.patch.object(config, "POPPLER_PATH", ""), \
             mock.patch.object(pdf_extractor.shutil, "which", return_value=None):
            self.assertIsNone(pdf_extractor._poppler_text(self.pdf, 2))

    def test_failing_pdftotext_returns_none(self):
        with mock.patch.object(pdf_extractor.subprocess, "run",
                               side_effect=subprocess.CalledProcessError(1, "pdftotext")):
            self.assertIsNone(pdf_extractor._poppler_text(self.pdf, 2))

    def test_wrong_page_count_returns_none(self):
        one_page = subprocess.CompletedProcess([], 0, stdout="only one page\f", stderr="")
        with mock.patch.object(pdf_extractor.subprocess, "run", return_value=one_page):
            self.assertIsNone(pdf_extractor._poppler_text(self.pdf, 2))

    @unittest.skipUnless(shutil.which("pdftotext"), "pdftotext is not installed")
    def test_real_pdftotext_splits_pages(self):
        with mock.patch.object(config, "POPPLER_PATH", ""):
            pages = pdf_extractor._poppler_text(self.pdf, 2)
        self.assertEqual(len(pages), 2)
        self.assertTrue(pages[0].startswith("One."))
        self.assertTrue(pages[1].startswith("Two."))


if __name__ == "__main__":
    unittest.main()
