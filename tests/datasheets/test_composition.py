"""What a data sheet's Composition row says a filament is made of (catalog.datasheets.composition)."""

import pytest

from catalog.datasheets.composition import composition, row_of


@pytest.mark.parametrize(
    ("text", "material"),
    [
        ("HIPS", "HIPS"),
        ("Polylactic acid", "PLA"),
        ("Polylactic Acid (PLA), Wood Powder", "PLA"),
        ("Nylon", "PA"),
        ("Nylon 6, glass fiber", "PA6"),
        ("PA 12 and other long-chain PA, carbon fiber", "PA12"),
        ("Semi-aromatic Nylon, carbon fiber", "PPA"),
        ("acrylonitrile - styrene - acrylate", "ASA"),
        ("Acrylonitrile - butadiene - styrene, glass fiber", "ABS"),
        ("Polyethylene terephthalate,carbon fiber", "PET"),
        ("Polyphenylene sulfide (PPS), carbon fiber", "PPS"),
        ("Thermoplastic polyurethane", "TPU"),
        ("Polyvinyl alcohol", "PVA"),
        ("PETG", "PETG"),
        # Prusament's: a filler "filled with", and names of its own.
        ("Polypropylene filled with Glass Fiber", "PP"),
        ("Polypropylen filled with Carbon Fiber", "PP"),
        ("Polyamide 11 filled with carbon fibers", "PA11"),
        ("Flame retardant polyethylene terephthalate glycol copolymer", "PETG"),
        ("Polycarbonate Blend", "Polycarbonate Blend"),
        # A name it does not know is kept as the sheet writes it, not guessed at.
        ("Thermoplastic Polyester", "Thermoplastic Polyester"),
        (", carbon fiber", None),
    ],
)
def test_names_the_material_its_first_component_is(text: str, material: str | None) -> None:
    assert composition(text) == material


def test_reads_the_first_row_with_its_label() -> None:
    lines = ["Odor Odorless", "Composition Polylactic acid", "Skin Hazards No hazard", "Composition HIPS"]
    assert row_of(lines, "Composition") == "PLA"
    assert row_of(lines, "Chemical Name") is None


@pytest.mark.parametrize(("wrapped", "material"), [(True, "PETG"), (False, None)])
def test_reads_the_next_line_after_a_label_alone_only_when_wrapped(wrapped: bool, material: str | None) -> None:
    lines = ["Trade Name Prusament PETG", "Chemical Name", "Polyethylene Terephthalate Glycol Copolymer"]
    assert row_of(lines, "Chemical Name", wrapped=wrapped) == material
    # A label last of all has no next line to read.
    assert row_of(lines[:2], "Chemical Name", wrapped=wrapped) is None
    # Nor is the next row its value.
    assert row_of([*lines[:2], "Usage FDM/FFF 3D printing"], "Chemical Name", wrapped=wrapped) is None
