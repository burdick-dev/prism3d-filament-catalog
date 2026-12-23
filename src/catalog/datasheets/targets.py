"""Which sheets to read, and whether a sheet is the filament it is linked from. Nothing here touches the network."""

import itertools
import json
import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import NotRequired, TypedDict
from urllib.parse import unquote, urlparse, urlsplit, urlunsplit

from catalog.collation import collation_key
from catalog.datasheets.checks import OfdbResult
from catalog.datasheets.decisions import DECISIONS, Decision, decisions_in


class SnapshotBrand(TypedDict):
    id: str
    name: str
    website: NotRequired[str | None]


class SnapshotFilament(TypedDict):
    id: str
    name: str
    brand_id: str
    material: NotRequired[str | None]
    data_sheet_url: NotRequired[str | None]
    mechanical: NotRequired[list[OfdbResult] | None]


class SnapshotVariant(TypedDict):
    id: str
    filament_id: NotRequired[str | None]


class SnapshotSize(TypedDict):
    id: str
    variant_id: NotRequired[str | None]


class SnapshotStore(TypedDict):
    id: str
    name: str


class SnapshotLink(TypedDict):
    store_id: NotRequired[str | None]
    size_id: str
    url: str


class Snapshot(TypedDict):
    """The parts of an Open Filament Database snapshot (``all.json``) the scraper reads."""

    brands: list[SnapshotBrand]
    filaments: list[SnapshotFilament]
    variants: NotRequired[list[SnapshotVariant]]
    sizes: NotRequired[list[SnapshotSize]]
    stores: NotRequired[list[SnapshotStore]]
    purchase_links: NotRequired[list[SnapshotLink]]


@dataclass(frozen=True)
class Target:
    filament: str
    brand: str
    name: str
    #: The filament's material in the database, such as ``PLA``, when it says.
    material: str | None
    url: str
    #: A store page's fallbacks: the filament's other pages in its brand's store, in rank order, each
    #: tried in turn when the page before it lists no specifications (catalog.datasheets.refresh).
    fallbacks: tuple[str, ...] = ()
    #: Whether ``url`` is a page in the brand's store (``STORE_PAGES``) rather than a sheet.
    store_page: bool = False
    #: For a sheet we found, the name the maker's page gives it, when the sheet's own title and file
    #: name do not name the filament (``Found``).
    named: str | None = None
    #: What was decided of the filament's sheets, each by its fingerprint (catalog.datasheets.decisions).
    decisions: tuple[Decision, ...] = ()


class Found(TypedDict):
    """A sheet we found for a filament, and the maker's page it is linked from, so the link can be
    sent upstream. Kept in targets/<brand>.json. It wins over the Open Filament Database's link, for
    a filament the database links no sheet for or a page that is not one."""

    filament: str
    url: str
    found_on: str
    #: The name ``found_on`` gives the sheet, such as "PolySupport™ for PLA", when the sheet's own
    #: title and file name do not name the filament: the maker saying which filament it is for.
    named: NotRequired[str]


#: Where the sheets we found are kept, one file per brand.
FOUND = Path("targets")

#: Brands whose own store's product pages are read, for a filament with no sheet: the store pages
#: list the same specifications a sheet would (catalog.datasheets.page). Each needs a reader that
#: knows its pages.
STORE_PAGES = frozenset({"ELEGOO"})

#: Brands that publish their data sheets themselves as web pages, which are read as a PDF would be
#: (catalog.datasheets.page), Amolen, whose store pages, listed in targets/amolen.json, are its sheets,
#: and ROSA3D, whose pages give each sheet as data, listed in targets/rosa3d-filaments.json.
SHEET_PAGES = frozenset({"Siraya Tech", "Amolen", "ROSA3D Filaments"})

#: The website a brand's sheets must be on, for a brand whose sheets are its store's pages: a sheet of
#: Amolen's or ROSA3D's anywhere else, a page or a PDF, linked by the database or otherwise, is not
#: read as its sheet, nor checked as one, and neither is a sheet that is not a web page, as theirs all
#: are (catalog.datasheets.recheck).
OWN_SITES = {"Amolen": "amolen.com", "ROSA3D Filaments": "rosa3d.pl"}


def on_own_site(brand: str, url: str) -> bool:
    """Whether ``url`` is on ``brand``'s own website (``OWN_SITES``), or the brand names none."""
    site = OWN_SITES.get(brand)
    return site is None or _on_site((urlsplit(url).hostname or "").rstrip(".").lower(), {site})


def slug(brand: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", brand.lower())


def found_for(brand: str) -> list[Found]:
    """The sheets we found for ``brand``'s filaments, from targets/<brand>.json; none when it has no file."""
    path = FOUND / f"{slug(brand)}.json"
    found: list[Found] = json.loads(path.read_text(encoding="utf-8")) if path.exists() else []
    return found


def decisions_for(brand: str) -> list[Decision]:
    """What was decided of ``brand``'s sheets, from decisions/<brand>.json; none when it has no file."""
    return decisions_in(DECISIONS / f"{slug(brand)}.json")


def targets(
    snapshot: Snapshot, brand: str, found: list[Found] | None = None, decisions: list[Decision] | None = None
) -> list[Target]:
    """Every filament of ``brand`` with a sheet, by name.

    The sheet is the one in ``found``, which wins, or else the one the Open Filament Database
    links (``settled`` names ours the database has since caught up with). A filament with neither,
    of a brand in ``STORE_PAGES``, is read from its page in the brand's own store, which ranks below
    a sheet; its other pages of its own are its fallbacks. Each target carries the ``decisions``
    on its filament's sheets.
    """
    brand_ids = {known["id"] for known in snapshot.get("brands") or [] if known.get("name") == brand}
    ours = {entry["filament"]: entry for entry in found or []}
    pages = store_pages(snapshot, brand) if brand in STORE_PAGES else {}
    chosen = (
        _target(filament, brand, ours, pages)
        for filament in snapshot.get("filaments") or []
        if filament.get("brand_id") in brand_ids
    )
    ruled: dict[str, tuple[Decision, ...]] = {}
    for decision in decisions or []:
        ruled[decision["filament"]] = (*ruled.get(decision["filament"], ()), decision)
    each = (replace(target, decisions=ruled.get(target.filament, ())) for target in chosen if target)
    return sorted(each, key=lambda target: collation_key(target.name))


def brand_targets(snapshot: Snapshot, brand: str) -> list[Target]:
    """``brand``'s targets, with the sheets we found and what was decided of them."""
    return targets(snapshot, brand, found_for(brand), decisions_for(brand))


def _target(
    filament: SnapshotFilament, brand: str, ours: dict[str, Found], pages: dict[str, tuple[str, ...]]
) -> Target | None:
    """One filament's target: the sheet we found, else the database's, else its first store page
    with the rest as fallbacks; none when it has no name or none of them."""
    name = filament.get("name")
    if not name:
        return None
    material = filament.get("material")
    mine = ours.get(filament["id"])
    if mine:
        return Target(filament["id"], brand, name, material, mine["url"], named=mine.get("named"))
    sheet = filament.get("data_sheet_url")
    if sheet:
        return Target(filament["id"], brand, name, material, sheet)
    ranked = pages.get(filament["id"])
    return Target(filament["id"], brand, name, material, ranked[0], ranked[1:], store_page=True) if ranked else None


def settled(snapshot: Snapshot, found: list[Found]) -> list[Found]:
    """The sheets in ``found`` the Open Filament Database now links too, so ours can be dropped.

    An entry that gives the sheet's ``named`` is never one: without it, the sheet's title and file
    name would not name the filament, and the sheet would be held back."""
    linked = {filament["id"]: filament.get("data_sheet_url") for filament in snapshot.get("filaments") or []}
    return [entry for entry in found if "named" not in entry and linked.get(entry["filament"]) == entry["url"]]


def store_pages(snapshot: Snapshot, brand: str) -> dict[str, tuple[str, ...]]:
    """Each of ``brand``'s filaments' pages in the brand's own store, by the filament's id: the store
    whose name is the brand's, from the snapshot's purchase links, without a query or fragment.

    Only a page on the brand's own website, its address or one under it (``eu.elegoo.com`` for
    ``elegoo.com``), over HTTPS, is taken: a link elsewhere is not the maker's. A record the snapshot
    leaves unlinked, or an address that cannot be taken apart, is passed over.

    A filament's colors may link several pages, such as a bundle of colors or a large spool shared
    with other filaments. Its own page is the one the fewest of the brand's filaments link, then the
    one most of its colors link, then the first by address. It comes first; after it come the
    filament's other pages that none of the brand's other filaments link, in the same order, to be
    tried when the one before lists no specifications. A page another filament links is never a
    fallback: a sibling's page may pass for the filament's by its title, as "PLA Basic" does for "PLA".
    """
    sites, stores, ours = _brand_scope(snapshot, brand)
    variants = {variant["id"]: variant.get("filament_id") for variant in snapshot.get("variants") or []}
    sizes = {size["id"]: size.get("variant_id") for size in snapshot.get("sizes") or []}
    #: The colors linking each page, by filament.
    links: dict[str, dict[str, set[str]]] = {}
    for link in snapshot.get("purchase_links") or []:
        owner = _link_owner(link, stores, ours, variants, sizes)
        url = _page(link.get("url") or "", sites)
        if owner is not None and url is not None:
            variant, filament = owner
            links.setdefault(filament, {}).setdefault(url, set()).add(variant)
    return _rank_pages(links)


def _brand_scope(snapshot: Snapshot, brand: str) -> tuple[set[str], set[str], set[str]]:
    """The hosts of ``brand``'s websites, the ids of its own stores, and the ids of its filaments."""
    known = [known for known in snapshot.get("brands") or [] if known.get("name") == brand]
    sites = {site for known in known if (site := _site(known.get("website"))) is not None}
    stores = {store["id"] for store in snapshot.get("stores") or [] if _squash(store["name"]) == _squash(brand)}
    brand_ids = {known["id"] for known in known}
    ours = {filament["id"] for filament in snapshot.get("filaments") or [] if filament.get("brand_id") in brand_ids}
    return sites, stores, ours


def _link_owner(
    link: SnapshotLink,
    stores: set[str],
    ours: set[str],
    variants: dict[str, str | None],
    sizes: dict[str, str | None],
) -> tuple[str, str] | None:
    """The color (variant) and the brand's filament a purchase link in one of ``stores`` is for; none
    when the snapshot leaves the link unlinked or its filament is not the brand's."""
    variant = sizes.get(link.get("size_id") or "")
    filament = None if variant is None else variants.get(variant)
    if link.get("store_id") not in stores or variant is None or filament not in ours:
        return None
    return variant, filament


def _rank_pages(links: dict[str, dict[str, set[str]]]) -> dict[str, tuple[str, ...]]:
    """Each filament's pages, its own first, from the colors linking each page, by filament: see
    :func:`store_pages` for the order, and for which pages are fallbacks."""
    sharing: dict[str, int] = {}
    for colors in links.values():
        for url in colors:
            sharing[url] = sharing.get(url, 0) + 1
    ranked: dict[str, tuple[str, ...]] = {}
    for filament, colors in links.items():
        first, *rest = sorted(colors, key=lambda url: (sharing[url], -len(colors[url]), url))
        ranked[filament] = (first, *(url for url in rest if sharing[url] == 1))
    return ranked


def _site(website: object) -> str | None:
    """A brand's website as the host its store must be on: "https://www.elegoo.com/" is "elegoo.com".
    The snapshot's field is not checked against a type, so anything but an address is none."""
    if not isinstance(website, str):
        return None
    try:
        host = urlsplit(website).hostname
    except ValueError:
        return None
    return None if not host else host.removeprefix("www.")


def _page(address: str, sites: set[str]) -> str | None:
    """A store link without its query or fragment, its host in lower case, when it is an HTTPS page on
    one of ``sites``."""
    try:
        parts = urlsplit(address)
        host = parts.hostname
    except ValueError:
        return None
    if parts.scheme != "https" or not host or not _on_site(host, sites):
        return None
    # A host is the same whatever its case, so two links to one page count as one; a path's case may matter.
    return urlunsplit((parts.scheme, parts.netloc.lower(), parts.path, "", ""))


#: Materials a sheet's title may name. A title naming another one is a different filament.
_materials = frozenset(
    {"pla", "petg", "pet", "abs", "asa", "hips", "pc", "pa", "pa6", "pa12", "pa66", "paht", "ppa", "nylon"}
    | {"pps", "tpu", "tpe", "pctg", "cpe", "pvb", "pva", "pp", "pei", "peek", "bvoh"}
)


def _on_site(host: str, sites: set[str]) -> bool:
    """Whether ``host`` is one of ``sites`` or under one."""
    return any(host == site or host.endswith(f".{site}") for site in sites)


def _squash(text: str) -> str:
    return re.sub(r"[^a-z0-9+]+", "", text.lower())


#: Fillers a title may spell out where a filament's name shortens them, as "PP Carbon Fiber" for "PP-CF".
#: Each is matched on the words, so "Glass-Fiber" and "Glass Fiber" are one filler.
_fillers = {("carbon", "fiber"): "cf", ("glass", "fiber"): "gf"}


#: The polyamides, which makers also call "Nylon". A title naming the family, "PA" or "Nylon", names
#: each of them: SUNLU's "Easy PA" is the PA6 "PA6 Easy PA".
_polyamides = frozenset({"pa", "pa6", "pa12", "pa66", "paht", "nylon"})

#: A name's word, and the title's word that says the same: "Luminous" is "Glow", and Eryone's
#: "High-Speed" filaments are "Hyper Speed" in its sheets' titles. "Matte" is Spectrum's "MATT", and
#: "CF" Arianeplast's French "Carbone".
#: "HS" is Fiberlogy's "High Speed".
_same_as = {
    "luminous": {"glow"},
    "high": {"hyper", "hs"},
    "speed": {"hs"},
    "matte": {"matt"},
    "cf": {"carbone"},
}

#: A product's trade name in a title, and what its maker's sheet says it is: MatterHackers' NylonX is
#: a "Carbon fiber reinforced polyamide". Which polyamide it does not say.
_trade_names = {"nylonx": ("nylon", "cf"), "nylong": ("nylon", "gf")}

#: What says how many colors a filament has, or how they change along it, and nothing of what it is
#: made of: a maker's sheet for the line is each such filament's too. "Matte", "Glow", "Metallic" and
#: "High Speed" change the material, and "Translucent" may, so those are not here.
_colorings = frozenset({"color", "colour", "dualcolor", "tricolor", "multicolor", "gradient", "rainbow", "quadruple"})
#: How many colors, said beside one of ``_colorings``; alone, "Dual" may be of anything.
_color_counts = frozenset({"dual", "tri", "triple", "multi"})

#: What a title or a sheet's file name says of any product.
_title_words = frozenset({"3d", "printing", "printer", "filament", "technical", "data", "sheet", "tds"})

#: What a name says of a brand that is not in the brand's own name.
_brand_marks = {"matterhackers": "mh"}
#: The materials whose every filament is flexible, so a title need not say so.
_flexible = frozenset({"tpu", "tpe"})


def _words(text: str, brand: str) -> list[str]:
    own = {*re.split(r"[^a-z0-9+]+", brand.lower()), "refill"}
    split = [word for word in re.split(r"[^a-z0-9+]+", text.lower()) if word != ""]
    seen = dict.fromkeys(word for word in split if word not in own)
    pairs = set(itertools.pairwise(split))
    for spelled, short in _fillers.items():
        if spelled in pairs:
            seen.setdefault(short)
    return list(seen)


def _title_says(title: str, brand: str) -> list[str]:
    """The words of a title, and what the trade names among them stand for."""
    titled = _words(title, brand)
    return titled + [each for word in titled for each in _trade_names.get(word, ())]


def _unsaid(named: list[str], own: str | None) -> set[str]:
    """The words of a filament's name that say nothing of what it is made of, so its line's sheet may
    leave them out: how it is colored (``_colorings``), and "Flexible" of a flexible material."""
    unsaid = {"flexible"} if own in _flexible else set()
    return unsaid if _colorings.isdisjoint(named) else unsaid | _colorings | _color_counts


def _adds_nothing(titled: list[str], named: list[str], own: str | None) -> bool:
    """Whether a title says nothing of a product that the filament's name and material do not: the
    sheet of "PLA Matte" or "PLA+" is not "PLA Rainbow"'s, which is made of plain PLA."""
    known = {*named, own, *_title_words, *_colorings, *_color_counts}
    known |= {each for word in named for each in _same_as.get(word, ())}
    return all(word in known for word in titled)


def same_product(name: str, title: str, brand: str, material: str | None = None) -> bool:
    """Whether a sheet titled ``title`` is for the filament named ``name``.

    Every word of the name must be in the title, as a word or, where the PDF split it
    ("PE T G+CF"), with spaces and punctuation left out. The filament's own ``material`` may be
    missing from the title, as in Fiberlogy's "FiberSilk" for "PLA FiberSilk", unless the title
    names another material; a material both say the product is "for", as PA12 in "PolySupport for
    PA12", is not its own. "Plus" is "+". "Refill" is packaging, not a product, and "Filament" is
    what every product is. "Nylon" is a polyamide the title names that is the filament's own, and
    "PA" names the PA6 or PA12 the filament is. "Luminous" is "Glow", "High" speed is
    "Hyper", and "Matte" is "Matt". The Open Filament Database sometimes links a sibling's sheet, such
    as PLA Basic's for PLA Matte; those are held back. A filament that differs only in how it is
    colored, as PLA Basic Gradient, is its line's, and so is its sheet, unless the sheet's title adds
    a word of its own (:func:`_unsaid`, :func:`_adds_nothing`). A filler
    the title spells out, "Carbon Fiber", is the name's "CF".
    """
    titled = _title_says(title, brand)
    own = None if material is None else _squash(material)
    named = _words(name, brand)
    # A material with a plus sign, as in "PETG+", is still that material.
    other_material = any(_another_material(word.rstrip("+"), own) for word in _made_of(titled, named))
    # Every filament is a filament: a title need not say so, nor its brand's mark.
    said = {"filament", _brand_marks.get(brand.lower())}
    missing = {word for word in named if word not in said and not _in_title(word, titled, own, other_material)}
    return not missing or (missing <= _unsaid(named, own) and _adds_nothing(titled, named, own))


def other_product(name: str, title: str, brand: str, material: str | None = None) -> bool:
    """Whether a store page titled ``title`` is clearly for another product than the filament ``name``:
    the title is not the filament's, and names a material or a filler the filament does not have.

    A page's title is often worded another way than its filament's name, as Anycubic's "PLA 3D Printer
    Filament" is for "PLA Basic", so one that only fails to match says nothing.
    """
    if same_product(name, title, brand, material):
        return False
    own, named, titled = None if material is None else _squash(material), _words(name, brand), _title_says(title, brand)
    # A title that writes the filament's material apart, as "PET-G", names no other by its pieces.
    pieces = own if own is not None and _joined(own, titled) else ""
    others = [word for word in titled if word not in named and word not in pieces]
    return any(word in _fillers.values() or _another_material(word.rstrip("+"), own) for word in others)


def _in_title(word: str, titled: list[str], own: str | None, other_material: bool) -> bool:
    """Whether one word of a name is in the title: each way a title may say it is a line here.
    ``own`` is the filament's material, and ``other_material`` whether the title names another."""
    return (
        word in titled
        or (_joined(word, titled) and not _inside_another_material(word, titled, own))
        or (_squash(word) == own and not other_material)
        or not _same_as.get(word, set()).isdisjoint(titled)
        or (word == "nylon" and _names_polyamide(titled, own))
    )


def _names_polyamide(titled: list[str], own: str | None) -> bool:
    """Whether the title names a polyamide that is not another material than the filament's ``own``."""
    return any(each in _polyamides and not _another_material(each, own) for each in titled)


def _joined(word: str, titled: list[str]) -> bool:
    """Whether a name's word is in the title with the spaces and punctuation between the title's
    words left out, where the PDF split it: "PETG" in "PE T G+CF".

    It lies inside one of the title's words, as "Matt" in "Matte" or "G" in "PETG", or runs across
    words from where one starts to where one ends; a "+" or "Plus" is a word of its own here, as in
    "PLAPlus". A "+" is "Plus" however the PDF split it, as in "PLA Pl us". So "GF" is not in
    "printing filament", where it would start inside "printing" and end inside "filament".
    """
    # Never empty: a name's words are runs of letters, digits and "+".
    wanted = "(?:\\+|plus)".join(re.escape(part) for part in _plus(_squash(word)).split("+"))
    squashed = [_squash(each) for each in titled]
    flat = "".join(squashed)
    pieces = [piece for each in squashed for piece in re.split(r"(\+|plus)", each) if piece]
    bounds = set(itertools.accumulate((len(piece) for piece in pieces), initial=0))
    spans = list(itertools.pairwise(itertools.accumulate((len(each) for each in squashed), initial=0)))
    for found in re.finditer(f"(?=({wanted}))", flat):
        at, end = found.start(), found.end(1)
        if (at in bounds and end in bounds) or _within(at, end, spans):
            return True
    return False


def _within(at: int, end: int, spans: list[tuple[int, int]]) -> bool:
    """Whether ``at`` to ``end`` lies inside one of ``spans``."""
    return any(begin <= at and end <= after for begin, after in spans)


def _made_of(titled: list[str], named: list[str]) -> list[str]:
    """A title's words but those after "for" that the name has after "for" too: a support "for PA12"
    is made to go with PA12, not of it."""
    if "for" not in titled or "for" not in named:
        return titled
    after = titled.index("for")
    return titled[:after] + [word for word in titled[after:] if word not in named[named.index("for") :]]


def _another_material(word: str, own: str | None) -> bool:
    """Whether a title's word names a material other than the filament's own ``own``. The families
    "PA" and "Nylon" name any polyamide."""
    return word in _materials and word != own and not (word in ("pa", "nylon") and own in _polyamides)


def _inside_another_material(word: str, titled: list[str], own: str | None) -> bool:
    """Whether a material is found in the title only inside another material's name, as "pp" in "ppa".
    Inside the filament's own material it is a piece of it, as "pet" of "PET G" in "PETG"."""
    return word in _materials and any(
        word in other and other != word and other in _materials and other != own for other in titled
    )


def _plus(text: str) -> str:
    """ "PLA Plus" as "PLA +": makers write it either way."""
    return text.replace("plus", "+")


def file_title(url: str) -> str:
    """A sheet's file name as words.

    ".../Bambu_PLA_Basic_Gradient_Technical_Data_Sheet.pdf?v=1" is
    "Bambu PLA Basic Gradient Technical Data Sheet".
    """
    file = unquote(urlparse(url).path.split("/")[-1])
    return re.sub(r"[_-]+", " ", re.sub(r"\.pdf$", "", file, flags=re.IGNORECASE))


def _names_a_file(url: str) -> bool:
    """Whether ``url``'s path ends in a PDF's file name, one its maker chose."""
    return urlparse(url).path.lower().endswith(".pdf")


def for_filament(target: Target, title: str) -> bool:
    """Whether the sheet a target links, titled ``title``, is for that target's filament.

    Its title names it, or the maker's own file name does. A maker sometimes serves one sheet for
    several products under each one's name, as Bambu serves PLA Basic's sheet as
    "Bambu_PLA_Basic_Gradient_Technical_Data_Sheet.pdf"; the file's name is the maker saying so.
    An address that names no file, as Google Drive's ".../view" or a download number, says nothing:
    a name that is only its material would otherwise match it, as AURAPOL's ABS did a sheet titled
    ASA. For a sheet we found, the name the maker's page gives it does too (``Found``).
    """
    named_file = [file_title(target.url)] if _names_a_file(target.url) else []
    names = [title, *named_file, *([target.named] if target.named else [])]
    return any(same_product(target.name, each, target.brand, target.material) for each in names)
