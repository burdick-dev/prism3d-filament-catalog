"""What the tests share: the fixtures, and a reading as the record the scraper would make of it."""

from pathlib import Path

from catalog.datasheets.record import DatasheetRecord, Made, Measurement, Reading, as_record
from catalog.datasheets.vocabulary import needs_printed_specimen

FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def record_of(reading: Reading | None, brand: str, filament: str = "f", name: str | None = None) -> DatasheetRecord:
    assert reading is not None
    return as_record(
        reading,
        filament,
        brand,
        reading["title"] if name is None else name,
        "https://example.com/a.pdf",
        "ab" * 32,
        "2026-12-11",
    )


def values(reading: Reading | None) -> dict[str, float | None]:
    """Each result's value by its property: those from printed pieces, and the plastic's own."""
    assert reading is not None
    return {result["property"]: result["value"] for result in reading["measurements"] if as_printed(result)}


def as_printed(result: Measurement) -> bool:
    """Whether a result is from printed pieces, or does not depend on them."""
    return result.get("made", "printed") == "printed" or not needs_printed_specimen(result["property"])


def made(reading: Reading | None) -> dict[str, Made | None]:
    """How the pieces of each result not from printed ones were made, by its quote: moulded,
    annealed, or not said (``None``)."""
    assert reading is not None
    return {result["source_quote"]: result.get("made") for result in reading["measurements"] if not as_printed(result)}


def pdf(content: str) -> bytes:
    """A one-page PDF drawing ``content``, a content stream, in Helvetica as /F1."""
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 400 200] /Contents 4 0 R "
        "/Resources << /Font << /F1 5 0 R >> >> >>",
        f"<< /Length {len(content)} >>\nstream\n{content}\nendstream",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    body = "%PDF-1.4\n"
    offsets: list[int] = []
    for at, obj in enumerate(objects):
        offsets.append(len(body))
        body += f"{at + 1} 0 obj\n{obj}\nendobj\n"
    xref = len(body)
    body += f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n"
    for offset in offsets:
        body += f"{offset:010d} 00000 n \n"
    return f"{body}trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode("latin-1")


def unprinted(reading: Reading | None, by: str = "property") -> dict[str, tuple[float | None, Made | None]]:
    """Each result not from printed pieces, by its property (or its quote, ``by="source_quote"``):
    its value and how its pieces were made."""
    assert reading is not None
    return {
        str(result[by]): (result["value"], result.get("made"))  # type: ignore[literal-required]
        for result in reading["measurements"]
        if not as_printed(result)
    }
