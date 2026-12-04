"""Process-isolated document extraction. Paths here are not authorization."""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path


class OcrError(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


@dataclass(frozen=True)
class OcrLimits:
    max_bytes: int = 20 * 1024 * 1024
    max_pages: int = 25
    max_pixels: int = 20_000_000
    timeout_seconds: float = 60.0
    max_chars: int = 100_000

    def __post_init__(self):
        if any(not isinstance(v, int) or isinstance(v, bool) or v <= 0 for v in
               (self.max_bytes, self.max_pages, self.max_pixels, self.max_chars)):
            raise ValueError("limits must be positive integers")
        if not isinstance(self.timeout_seconds, (int, float)) or not 0 < self.timeout_seconds <= 3600:
            raise ValueError("invalid timeout")


@dataclass(frozen=True)
class OcrPage:
    number: int
    method: str
    text: str
    error: str | None = None


@dataclass(frozen=True)
class OcrResult:
    source_name: str
    media_type: str
    page_count: int
    pages: tuple[OcrPage, ...]
    partial: bool
    truncated: bool
    limitations: tuple[str, ...]


@dataclass(frozen=True)
class OcrStatus:
    tesseract_available: bool
    pdftoppm_available: bool
    languages: tuple[str, ...]


def _binary(value: str) -> str | None:
    found = shutil.which(value)
    return str(Path(found).resolve()) if found else None


def _windows_job(proc):
    """Apply a job-wide memory limit before allowing the worker to read input."""
    import ctypes
    from ctypes import wintypes

    class BasicLimits(ctypes.Structure):
        _fields_ = [("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64),
                    ("flags", wintypes.DWORD), ("minimum", ctypes.c_size_t),
                    ("maximum", ctypes.c_size_t), ("active", wintypes.DWORD),
                    ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD),
                    ("scheduling", wintypes.DWORD)]

    class IoCounters(ctypes.Structure):
        _fields_ = [(name, ctypes.c_uint64) for name in
                    ("read_ops", "write_ops", "other_ops", "read_bytes", "write_bytes", "other_bytes")]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [("basic", BasicLimits), ("io", IoCounters),
                    ("process_memory", ctypes.c_size_t), ("job_memory", ctypes.c_size_t),
                    ("peak_process", ctypes.c_size_t), ("peak_job", ctypes.c_size_t)]

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    kernel.SetInformationJobObject.restype = wintypes.BOOL
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.restype = wintypes.BOOL
    job = kernel.CreateJobObjectW(None, None)
    if not job:
        raise OcrError("resource_limit_unavailable")
    info = ExtendedLimits()
    info.basic.flags = 0x2000 | 0x200  # KILL_ON_JOB_CLOSE | JOB_MEMORY
    info.job_memory = 1024 * 1024 * 1024
    if not kernel.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)) or not kernel.AssignProcessToJobObject(job, int(proc._handle)):
        kernel.CloseHandle(job)
        raise OcrError("resource_limit_unavailable")
    return lambda: kernel.CloseHandle(job)


class OcrEngine:
    def __init__(self, *, tesseract: str = "tesseract", pdftoppm: str = "pdftoppm",
                 tessdata_dir: str | Path | None = None, limits: OcrLimits | None = None,
                 allow_text: bool = False):
        self.tesseract = tesseract
        self.pdftoppm = pdftoppm
        self.tessdata_dir = str(Path(tessdata_dir).resolve()) if tessdata_dir is not None else None
        self.limits = limits or OcrLimits()
        self.allow_text = allow_text

    def status(self) -> OcrStatus:
        tess, pdf = _binary(self.tesseract), _binary(self.pdftoppm)
        languages: tuple[str, ...] = ()
        if tess:
            try:
                args = [tess, "--list-langs"]
                if self.tessdata_dir is not None:
                    args += ["--tessdata-dir", self.tessdata_dir]
                # Some builds default to the current directory and recursively
                # scan it for traineddata. Never scan the user's workspace.
                with tempfile.TemporaryDirectory(prefix="ai-ocr-status-") as work:
                    p = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                       cwd=work, timeout=5, check=True)
                lines = p.stdout.decode("utf-8", "replace").splitlines()[1:]
                languages = tuple(sorted(x.strip() for x in lines if x.strip().isalnum()))
            except (OSError, subprocess.SubprocessError):
                tess = None
        return OcrStatus(bool(tess), bool(pdf), languages)

    def extract(self, staged_path: Path, *, source_name: str, languages: tuple[str, ...] | None = None,
                cancel: Callable[[], bool] | None = None) -> OcrResult:
        if not isinstance(source_name, str) or not source_name or len(source_name) > 255:
            raise OcrError("invalid_source")
        if languages is not None and (not isinstance(languages, tuple) or not languages or
                                      any(x not in ("eng", "rus") for x in languages)):
            raise OcrError("invalid_language")
        path = Path(staged_path)
        try:
            if path.is_symlink() or not path.is_file():
                raise OcrError("invalid_source")
            if path.stat().st_size > self.limits.max_bytes:
                raise OcrError("too_large")
            path = path.resolve(strict=True)
        except OSError:
            raise OcrError("unreadable") from None
        with tempfile.TemporaryDirectory(prefix="ai-ocr-") as work:
            folder = Path(work)
            config = {"path": str(path), "source_name": source_name, "languages": languages,
                      "tesseract": _binary(self.tesseract), "pdftoppm": _binary(self.pdftoppm),
                      "tessdata_dir": self.tessdata_dir,
                      "limits": asdict(self.limits), "work": work, "allow_text": self.allow_text}
            (folder / "input.json").write_text(json.dumps(config), encoding="utf-8")
            env = os.environ.copy()
            package_root = str(Path(__file__).resolve().parent.parent)
            env["PYTHONPATH"] = package_root + os.pathsep + env.get("PYTHONPATH", "")
            kwargs = {"start_new_session": True} if os.name != "nt" else {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
            try:
                proc = subprocess.Popen([sys.executable, "-m", "ai_native_ocr.worker", str(folder / "input.json")],
                                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                        env=env, cwd=work, **kwargs)
            except OSError:
                raise OcrError("worker_unavailable") from None
            deadline = time.monotonic() + self.limits.timeout_seconds
            close_job = None
            try:
                if os.name == "nt":
                    close_job = _windows_job(proc)
                (folder / "start").touch()
                while proc.poll() is None:
                    if cancel and cancel():
                        raise OcrError("cancelled")
                    if time.monotonic() >= deadline:
                        raise OcrError("timeout")
                    time.sleep(0.05)
            finally:
                if proc.poll() is None:
                    if os.name == "nt":
                        if close_job:
                            close_job()
                            close_job = None
                        else:
                            proc.kill()
                    else:
                        try:
                            os.killpg(proc.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                    proc.wait()
                if close_job:
                    close_job()
            try:
                payload = json.loads((folder / "output.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                raise OcrError("worker_failed") from None
            if "error" in payload:
                raise OcrError(payload["error"])
            payload["pages"] = tuple(OcrPage(**x) for x in payload["pages"])
            payload["limitations"] = tuple(payload["limitations"])
            return OcrResult(**payload)
