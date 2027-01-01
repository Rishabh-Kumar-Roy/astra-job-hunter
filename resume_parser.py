
from pathlib import Path

from pypdf import PdfReader


def extract_text_from_pdf(file_path, max_pages=100):
    """Extract readable text from a PDF path or file-like object."""
    reader = PdfReader(file_path if hasattr(file_path, "read") else Path(file_path))
    if len(reader.pages) > max_pages:
        raise ValueError(f"PDF exceeds the supported limit of {max_pages} pages.")

    extracted_text = []

    for page in reader.pages:

        page_text = page.extract_text()

        if page_text:
            extracted_text.append(page_text)

    full_text = "\n".join(extracted_text)

    if not full_text.strip():
        raise ValueError(
            "No readable text found in PDF. "
            "The file may require OCR."
        )

    return full_text


if __name__ == "__main__":

    resume_path = "resume.pdf"

    print("Reading resume...")

    resume_text = extract_text_from_pdf(resume_path)

    print("\n========== EXTRACTED RESUME TEXT ==========")
    print(resume_text)

    print("\n========== EXTRACTION SUMMARY ==========")
    print("Characters extracted:", len(resume_text))
