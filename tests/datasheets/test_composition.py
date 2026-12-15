"""What a data sheet's Composition row says a filament is made of (catalog.datasheets.composition)."""

import pytest

from catalog.datasheets.composition import composition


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
        # A name it does not know is kept as the sheet writes it, not guessed at.
        ("Thermoplastic Polyester", "Thermoplastic Polyester"),
        (", carbon fiber", None),
    ],
)
def test_names_the_material_its_first_component_is(text: str, material: str | None) -> None:
    assert composition(text) == material
