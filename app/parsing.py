"""Document text extraction (.pdf / .docx) — no OCR, per SRS 1.2."""

from io import BytesIO

from docx import Document as DocxDocument
from fastapi import HTTPException, UploadFile
from pypdf import PdfReader

ALLOWED_EXTENSIONS = {".pdf", ".docx"}
DOC_ROLES = {"Running Order", "VIP / Salutasi List", "Draft Script"}


def validate_upload(file: UploadFile, doc_role: str) -> str:
    name = file.filename or ""
    ext = name.rsplit(".", 1)[-1].lower() if "." in name else ""
    if f".{ext}" not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail="Only .pdf and .docx files are supported.")
    if doc_role not in DOC_ROLES:
        raise HTTPException(
            status_code=400,
            detail=f"doc_role must be one of: {', '.join(sorted(DOC_ROLES))}",
        )
    return ext


def extract_text(file: UploadFile, ext: str) -> str:
    data = file.file.read()
    try:
        if ext == "pdf":
            reader = PdfReader(BytesIO(data))
            parts = [page.extract_text() or "" for page in reader.pages]
            text = "\n".join(parts)
        else:
            doc = DocxDocument(BytesIO(data))
            text = "\n".join(p.text for p in doc.paragraphs)
    except Exception as exc:  # malformed file
        raise HTTPException(status_code=400, detail=f"Failed to parse document: {exc}") from exc
    if not text.strip():
        raise HTTPException(status_code=400, detail="Extracted text is empty (scanned/image PDFs are not supported).")
    return text
