"""Generate tiny PDFs for tests without any extra dependency.

A page is a list of lines. A line is either a plain string or a list of
segments; a segment is a string or a (text, url) tuple. A (text, url) segment
gets a real /Link annotation with a /URI action whose /Rect covers the text,
the same structure Word, Google Docs and LaTeX (hyperref) write. Use an empty
text to make a link that has no visible label.

Text uses Helvetica with WinAnsi encoding (cp1252) so bullets, dashes and "¶"
survive. An empty page list produces a page with only a filled rectangle,
which mimics a scanned/image-only page: it has content but no text.
"""

from __future__ import annotations

from itertools import count

Segment = str | tuple[str, str]
Line = str | list[Segment]

CHAR_WIDTH = 6.0  # generous Helvetica 10pt advance, keeps segments from overlapping
LINE_HEIGHT = 13
TOP = 800


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")


def make_pdf(pages: list[list[Line]]) -> bytes:
    objects: dict[int, bytes] = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        3: b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    }
    ids = count(4)
    kids: list[int] = []

    for lines in pages:
        ops: list[str] = []
        annots: list[tuple[float, float, float, float, str]] = []
        for i, line in enumerate(lines):
            y = TOP - LINE_HEIGHT * i
            x = 50.0
            for seg in [line] if isinstance(line, str) else line:
                text, url = (seg, None) if isinstance(seg, str) else seg
                if text:
                    ops += ["BT", "/F1 10 Tf", f"1 0 0 1 {x:.1f} {y} Tm", f"({_escape(text)}) Tj", "ET"]
                width = max(len(text) * CHAR_WIDTH, 30.0 if url else 0.0)
                if url:
                    annots.append((x - 1, y - 3, x + width, y + 10, url))
                x += width
        stream = "\n".join(ops).encode("cp1252") if lines else b"0.5 g 50 300 400 400 re f"

        content_id = next(ids)
        objects[content_id] = b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream"
        annot_ids = []
        for x0, y0, x1, y1, url in annots:
            annot_id = next(ids)
            objects[annot_id] = (
                f"<< /Type /Annot /Subtype /Link /Rect [{x0:.1f} {y0:.1f} {x1:.1f} {y1:.1f}] "
                f"/Border [0 0 0] /A << /S /URI /URI ({_escape(url)}) >> >>"
            ).encode("cp1252")
            annot_ids.append(annot_id)
        page_id = next(ids)
        annots_entry = f" /Annots [{' '.join(f'{a} 0 R' for a in annot_ids)}]" if annot_ids else ""
        objects[page_id] = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R{annots_entry} >>"
        ).encode()
        kids.append(page_id)

    objects[2] = f"<< /Type /Pages /Kids [{' '.join(f'{k} 0 R' for k in kids)}] /Count {len(kids)} >>".encode()

    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets: dict[int, int] = {}
    for obj_id in sorted(objects):
        offsets[obj_id] = len(out)
        out += f"{obj_id} 0 obj\n".encode() + objects[obj_id] + b"\nendobj\n"
    xref_at = len(out)
    size = max(objects) + 1
    out += f"xref\n0 {size}\n0000000000 65535 f \n".encode()
    for obj_id in range(1, size):
        out += f"{offsets[obj_id]:010d} 00000 n \n".encode()
    out += f"trailer\n<< /Size {size} /Root 1 0 R >>\nstartxref\n{xref_at}\n%%EOF\n".encode()
    return bytes(out)
