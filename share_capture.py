"""Extract a bounded, caller-selected item locally. Links are kept as text."""
import base64
import binascii
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

MAX_FILE = 4 * 1024 * 1024
MAX_TEXT = 12000
FILTERS = {"PDF": ("pdftotext", "-f", "1", "-l", "8", "-layout", "-", "-"),
           "Image": ("tesseract", "stdin", "stdout", "--psm", "6")}


def _extract(kind, data):
    if not shutil.which(FILTERS[kind][0]):
        raise ValueError("Install " + ("poppler" if kind == "PDF" else "tesseract") + " on the Daybook Mac, or share selected text.")
    with tempfile.TemporaryFile() as output:
        try:
            run = subprocess.run([sys.executable, str(Path(__file__).resolve()), kind], input=data,
                                 stdout=output, stderr=subprocess.DEVNULL, timeout=20, check=False,
                                 env={"PATH": os.environ.get("PATH", os.defpath), "OMP_THREAD_LIMIT": "1"})
        except subprocess.TimeoutExpired as exc:
            raise ValueError("Text extraction timed out. Share a smaller selection.") from exc
        if run.returncode:
            raise ValueError("Could not read this item. Share selected text or a smaller screenshot.")
        output.seek(0)
        text = output.read(MAX_TEXT * 4 + 4).decode("utf-8", "replace").strip()
    if not text:
        raise ValueError("No readable text was found. For a scanned PDF, share a screenshot of the page.")
    return text


def normalize(body):
    if ("text" in body) == ("file_base64" in body):
        raise ValueError("Share one text selection, link, screenshot or PDF.")
    if "text" in body:
        value = body["text"]
        if not isinstance(value, str) or not value.strip() or len(value) > MAX_TEXT:
            raise ValueError("Share between 1 and 12,000 characters.")
        return {"kind": "Text or link", "text": value.strip(), "limited": False}
    encoded = body["file_base64"]
    if not isinstance(encoded, str) or len(encoded) > 6 * 1024 * 1024:
        raise ValueError("Choose one file of up to 4 MiB.")
    try:
        data = base64.b64decode("".join(encoded.split()), validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ValueError("Invalid file encoding.") from exc
    if not 0 < len(data) <= MAX_FILE:
        raise ValueError("Choose one file of up to 4 MiB.")
    if data.startswith(b"%PDF-"):
        kind = "PDF"
    elif data.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")):
        kind = "Image"
    else:
        raise ValueError("Choose a PNG, JPEG or PDF, or share the text directly.")
    text = _extract(kind, data)
    return {"kind": kind, "text": text[:MAX_TEXT], "limited": len(text) > MAX_TEXT or kind == "PDF"}


if __name__ == "__main__":
    # Set child-only limits before replacing this single-threaded process with the converter.
    import resource
    command = FILTERS[sys.argv[1]]
    resource.setrlimit(resource.RLIMIT_CPU, (15, 16))
    resource.setrlimit(resource.RLIMIT_FSIZE, (2 * 1024 * 1024, 2 * 1024 * 1024))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (1024**3, 1024**3))
    os.execvp(command[0], command)
