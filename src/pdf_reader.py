"""PDF text extraction using pdfplumber.

Handles both file paths (used by scripts and tests) and uploaded bytes
(used by Streamlit's file uploader), with friendly error messages.
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Union

import pdfplumber


class PDFReadError(Exception):
    """Raised when a PDF cannot be opened or contains no readable text."""


def extract_text_from_pdf(source: Union[str, Path, bytes]) -> str:
    """Extract plain text from every page of a typed PDF invoice.

    Args:
        source: Path to a PDF file, or raw PDF bytes.

    Returns:
        Combined text from all pages, separated by blank lines.

    Raises:
        PDFReadError: If the PDF is missing, unreadable, or has no text layer.
    """
    try:
        if isinstance(source, bytes):
            if not source:
                raise PDFReadError("The uploaded file is empty.")
            pdf_context = pdfplumber.open(io.BytesIO(source))
        else:
            path = Path(source)
            if not path.exists():
                raise PDFReadError(f"PDF file not found: {path}")
            pdf_context = pdfplumber.open(path)

        with pdf_context as pdf:
            pages_text: list[str] = []
            for page in pdf.pages:
                text = (page.extract_text() or "").strip()
                if text:
                    pages_text.append(text)
    except PDFReadError:
        raise
    except Exception as exc:
        raise PDFReadError(
            "Could not read this PDF. Please upload a valid, unencrypted, typed PDF invoice."
        ) from exc

    full_text = "\n\n".join(pages_text).strip()
    if not full_text:
        raise PDFReadError(
            "No readable text was found in this PDF. "
            "If it is a scanned image, please upload a typed (text-based) PDF invoice."
        )
    return full_text
