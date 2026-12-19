"""Each maker's reader, and which brand each one reads.

A reader knows its own maker's templates and nothing of another's: it finds the sheet's tables and
says how to read them, and hands each row to the shared row reader (catalog.datasheets.rows) and each
result to catalog.datasheets.results. A new maker is a module here, an entry in ``READERS``, and its
fixtures.
"""

from collections.abc import Callable

from catalog.datasheets.checks import Doubts
from catalog.datasheets.layout import Item
from catalog.datasheets.readers.add_north import read_add_north
from catalog.datasheets.readers.americanfilament import read_american_filament
from catalog.datasheets.readers.amolen import read_amolen
from catalog.datasheets.readers.anycubic import read_anycubic
from catalog.datasheets.readers.arianeplast import read_arianeplast
from catalog.datasheets.readers.aurapol import read_aurapol
from catalog.datasheets.readers.bambu import read_bambu
from catalog.datasheets.readers.bambu_tds import read_bambu_tds
from catalog.datasheets.readers.devil_design import read_devil_design
from catalog.datasheets.readers.elegoo import read_elegoo
from catalog.datasheets.readers.eryone import read_eryone
from catalog.datasheets.readers.esun import read_esun
from catalog.datasheets.readers.extrudr import read_extrudr
from catalog.datasheets.readers.fiberlogy import read_fiberlogy
from catalog.datasheets.readers.fiberthree import read_fiberthree
from catalog.datasheets.readers.filamentive import read_filamentive
from catalog.datasheets.readers.filamentworld import read_filamentworld
from catalog.datasheets.readers.fillamentum import read_fillamentum
from catalog.datasheets.readers.formfutura import read_formfutura
from catalog.datasheets.readers.francofil import read_francofil
from catalog.datasheets.readers.inslogic import read_inslogic
from catalog.datasheets.readers.kexcelled import read_kexcelled
from catalog.datasheets.readers.matterhackers import read_matterhackers
from catalog.datasheets.readers.mosaic import read_mosaic
from catalog.datasheets.readers.nebula import read_nebula
from catalog.datasheets.readers.ninjatek import read_ninjatek
from catalog.datasheets.readers.nobufil import read_nobufil
from catalog.datasheets.readers.novtau import read_novtau
from catalog.datasheets.readers.overture import doubts as overture_doubts
from catalog.datasheets.readers.overture import read_overture
from catalog.datasheets.readers.polymaker import read_cospla, read_polymaker
from catalog.datasheets.readers.polymaker_layout import read_polymaker_layout
from catalog.datasheets.readers.polymaker_panchroma import read_panchroma
from catalog.datasheets.readers.prima import read_prima
from catalog.datasheets.readers.proteor import read_proteor
from catalog.datasheets.readers.protopasta import read_protopasta
from catalog.datasheets.readers.prusament import read_prusament
from catalog.datasheets.readers.rosa3d import read_rosa3d
from catalog.datasheets.readers.siddament import read_siddament
from catalog.datasheets.readers.siraya import read_siraya
from catalog.datasheets.readers.snapmaker import read_snapmaker
from catalog.datasheets.readers.spectrum import read_spectrum, read_the_filament
from catalog.datasheets.readers.sunlu import read_sunlu
from catalog.datasheets.readers.threedfuel import read_3d_fuel
from catalog.datasheets.readers.threedjake import read_3djake
from catalog.datasheets.readers.threedpc import read_3d_printing_canada
from catalog.datasheets.readers.threedxtech import read_threedxtech
from catalog.datasheets.readers.voxel import read_voxel
from catalog.datasheets.record import Columns, Reading

#: Reads a sheet from its text and its pieces of text with where they sit, or ``None`` when the sheet
#: is not a template the reader knows. A sheet for a product line gives a reading per column.
Reader = Callable[[str, list[Item]], Reading | Columns | None]


def _read_polymaker(text: str, items: list[Item]) -> Reading | Columns | None:
    """Any of Polymaker's sheets, its own brand's or that of one of the brands it sells under."""
    return (
        read_cospla(text) or read_polymaker(text) or read_polymaker_layout(text, items) or read_panchroma(text, items)
    )


#: The reader for each brand's sheets, by the brand's name in the Open Filament Database. A brand in
#: catalog.datasheets.targets.STORE_PAGES has its store pages read too, as its sheets.
READERS: dict[str, Reader] = {
    "Bambu Lab": lambda text, items: read_bambu(text) or read_bambu_tds(text, items),
    "Fiberlogy": lambda text, _: read_fiberlogy(text),
    "3DXTech": lambda text, _: read_threedxtech(text),
    "Prusament": lambda text, _: read_prusament(text),
    "eSUN 3D": read_esun,
    "Overture": lambda text, _: read_overture(text),
    "extrudr": lambda text, _: read_extrudr(text),
    "Eryone": lambda text, _: read_eryone(text),
    "FiberThree": lambda text, _: read_fiberthree(text),
    "AURAPOL": lambda text, _: read_aurapol(text),
    "FormFutura": read_formfutura,
    "3DJAKE": lambda text, _: read_3djake(text),
    "Add-North": read_add_north,
    "Anycubic": lambda text, _: read_anycubic(text),
    "Devil Design": lambda text, _: read_devil_design(text),
    "Inslogic": lambda text, _: read_inslogic(text),
    "Nebula": lambda text, _: read_nebula(text),
    "Nobufil": read_nobufil,
    "Protopasta": lambda text, _: read_protopasta(text),
    "Siddament": lambda text, _: read_siddament(text),
    "3D Fuel": lambda text, _: read_3d_fuel(text),
    "Fillamentum": lambda text, _: read_fillamentum(text),
    "Francofil": lambda text, _: read_francofil(text),
    "NinjaTek": lambda text, _: read_ninjatek(text),
    "NOVTAU": lambda text, _: read_novtau(text),
    "3D Printing Canada": lambda text, _: read_3d_printing_canada(text),
    "MatterHackers": lambda text, _: read_matterhackers(text),
    "Mosaic": lambda text, _: read_mosaic(text),
    "Proteor Print": lambda text, _: read_proteor(text),
    "Filamentive": lambda text, _: read_filamentive(text),
    "kexcelled": lambda text, _: read_kexcelled(text),
    "Voxel PLA": lambda text, _: read_voxel(text),
    "Filamentworld": lambda text, _: read_filamentworld(text),
    "Arianeplast": lambda text, _: read_arianeplast(text),
    "American Filament": lambda text, _: read_american_filament(text),
    "Polymaker": _read_polymaker,
    # The brands Polymaker sells under, which the database lists apart from it.
    "Fiberon": _read_polymaker,
    "Panchroma": _read_polymaker,
    "PolyFlex": _read_polymaker,
    "PolyLite": _read_polymaker,
    "PolyMide": _read_polymaker,
    "PolySonic": _read_polymaker,
    "Siraya Tech": lambda text, _: read_siraya(text),
    "Snapmaker": lambda text, _: read_snapmaker(text),
    "Spectrum": read_spectrum,
    # Spectrum's second brand, in its own layout of the same template.
    "The Filament": read_the_filament,
    "SUNLU": lambda text, _: read_sunlu(text),
    # SUNLU's second brand, on its sheets.
    "JAYO": lambda text, _: read_sunlu(text),
    # Prima's three brands share one sheet template.
    "PrimaCreator": lambda text, _: read_prima(text),
    "PrimaSelect": lambda text, _: read_prima(text),
    "PrimaValue": lambda text, _: read_prima(text),
    # Its store pages (catalog.datasheets.page), for ELEGOO has no data sheets.
    "ELEGOO": lambda text, _: read_elegoo(text),
    # Its store pages, read as its sheets (catalog.datasheets.targets.SHEET_PAGES), for Amolen has none.
    "Amolen": lambda text, _: read_amolen(text),
    "ROSA3D Filaments": lambda text, _: read_rosa3d(text),
}

#: Each brand whose reader may doubt how a sheet says its pieces were printed, and so hold back results
#: whose rows name a direction: the checks ask it too, so catalog-verify holds the same back.
DOUBTS: dict[str, Doubts] = {"Overture": overture_doubts}
