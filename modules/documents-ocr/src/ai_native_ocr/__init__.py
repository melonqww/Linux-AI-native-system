"""Local OCR for already-authorized, immutable staged files."""
from .engine import OcrEngine, OcrError, OcrLimits, OcrPage, OcrResult, OcrStatus

__all__ = ["OcrEngine", "OcrError", "OcrLimits", "OcrPage", "OcrResult", "OcrStatus"]
