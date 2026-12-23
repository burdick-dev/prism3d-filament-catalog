import pytest

from catalog.datasheets.targets import (
    Found,
    Snapshot,
    SnapshotFilament,
    Target,
    _brand_scope,
    _in_title,
    _link_owner,
    _names_polyamide,
    _on_site,
    _rank_pages,
    _target,
    _within,
    _words,
    file_title,
    for_filament,
    on_own_site,
    other_product,
    same_product,
    settled,
    store_pages,
    targets,
)


def test_targets_are_the_brands_filaments_that_link_a_sheet_by_name() -> None:
    snapshot: Snapshot = {
        "brands": [{"id": "b", "name": "Bambu Lab"}, {"id": "o", "name": "Other"}],
        "filaments": [
            {"id": "2", "name": "PLA Basic", "brand_id": "b", "data_sheet_url": "https://example.com/pla.pdf"},
            {"id": "1", "name": "ABS", "brand_id": "b", "data_sheet_url": "https://example.com/abs.pdf"},
            {"id": "3", "name": "PLA Silk", "brand_id": "b", "data_sheet_url": None},
            {"id": "4", "name": "PLA", "brand_id": "o", "data_sheet_url": "https://example.com/other.pdf"},
        ],
    }
    assert [target.name for target in targets(snapshot, "Bambu Lab")] == ["ABS", "PLA Basic"]
    # A sheet we found fills in where the database links none, and wins over its link.
    found: list[Found] = [
        {"filament": "3", "url": "https://example.com/silk.pdf", "found_on": "https://example.com/silk"},
        {"filament": "1", "url": "https://example.com/ours.pdf", "found_on": "https://example.com/abs"},
        {"filament": "9", "url": "https://example.com/gone.pdf", "found_on": "https://example.com/gone"},
    ]
    assert [(target.name, target.url) for target in targets(snapshot, "Bambu Lab", found)] == [
        ("ABS", "https://example.com/ours.pdf"),
        ("PLA Basic", "https://example.com/pla.pdf"),
        ("PLA Silk", "https://example.com/silk.pdf"),
    ]


def test_a_sheet_we_found_is_settled_once_the_database_links_it_too() -> None:
    snapshot: Snapshot = {
        "brands": [{"id": "p", "name": "Polymaker"}],
        "filaments": [
            {"id": "1", "name": "PolySupport for PLA", "brand_id": "p", "data_sheet_url": "https://example.com/wiki"},
            {"id": "2", "name": "PLA", "brand_id": "p", "data_sheet_url": "https://example.com/pla.pdf"},
        ],
    }
    found: list[Found] = [
        {"filament": "1", "url": "https://example.com/support.pdf", "found_on": "https://example.com/wiki"},
        {"filament": "2", "url": "https://example.com/pla.pdf", "found_on": "https://example.com/pla"},
        {"filament": "9", "url": "https://example.com/gone.pdf", "found_on": "https://example.com/gone"},
    ]
    assert settled(snapshot, found) == [found[1]]
    # An entry that names the sheet stays: without it, the sheet's own title would not name its filament.
    named: Found = {**found[1], "named": "PLA"}
    assert settled(snapshot, [named]) == []


def store_snapshot(brand: str) -> Snapshot:
    """A brand selling in its own store and on Amazon: PLA with a sheet, PETG and ASA with pages of
    their own and a bundle they share, TPU with only the bundle, and PC with no link."""
    filaments = ["pla", "petg", "asa", "tpu", "pc"]
    links = [
        ("pla", "own", "https://shop.test/products/pla"),
        ("petg", "own", "https://shop.test/products/petg?variant=1"),
        ("petg", "own", "https://shop.test/products/petg?variant=2"),
        ("petg", "own", "https://shop.test/products/bundle"),
        ("petg", "amazon", "https://amazon.test/petg"),
        ("asa", "own", "https://shop.test/products/asa#reviews"),
        ("asa", "own", "https://shop.test/products/bundle"),
        ("asa", "own", "https://shop.test/products/bundle"),
        ("tpu", "own", "https://shop.test/products/bundle"),
    ]
    return {
        "brands": [{"id": "b", "name": brand, "website": "https://www.shop.test/"}],
        "filaments": [
            {
                "id": name,
                "name": name.upper(),
                "brand_id": "b",
                "data_sheet_url": "https://example.com/pla.pdf" if name == "pla" else None,
            }
            for name in filaments
        ],
        "variants": [{"id": f"v-{name}", "filament_id": name} for name in filaments],
        "sizes": [{"id": f"s-{name}", "variant_id": f"v-{name}"} for name in filaments],
        "stores": [{"id": "own", "name": brand.lower()}, {"id": "amazon", "name": "Amazon"}],
        "purchase_links": [{"store_id": store, "size_id": f"s-{name}", "url": url} for name, store, url in links],
    }


class TestAStorePage:
    def test_is_read_for_a_filament_with_no_sheet_of_a_brand_whose_store_pages_are_read(self) -> None:
        assert [(target.name, target.url) for target in targets(store_snapshot("ELEGOO"), "ELEGOO")] == [
            ("ASA", "https://shop.test/products/asa"),
            ("PETG", "https://shop.test/products/petg"),
            # The sheet ranks above the store page.
            ("PLA", "https://example.com/pla.pdf"),
            ("TPU", "https://shop.test/products/bundle"),
        ]

    def test_is_the_filaments_own_page_in_the_brands_own_store_without_its_query(self) -> None:
        # The bundle three filaments link is a filament's page only when it has no page of its own;
        # Amazon is not the brand's store.
        assert store_pages(store_snapshot("ELEGOO"), "ELEGOO") == {
            "pla": ("https://shop.test/products/pla",),
            "petg": ("https://shop.test/products/petg",),
            "asa": ("https://shop.test/products/asa",),
            "tpu": ("https://shop.test/products/bundle",),
        }

    def test_is_not_read_for_a_brand_whose_store_pages_are_not(self) -> None:
        assert [target.name for target in targets(store_snapshot("Other"), "Other")] == ["PLA"]

    def test_needs_the_snapshots_stores_and_links(self) -> None:
        snapshot: Snapshot = {"brands": [{"id": "b", "name": "ELEGOO"}], "filaments": []}
        assert store_pages(snapshot, "ELEGOO") == {}

    def test_passes_over_records_the_snapshot_leaves_unlinked(self) -> None:
        snapshot = store_snapshot("ELEGOO")
        snapshot["variants"] = [*snapshot.get("variants", []), {"id": "orphan"}]
        snapshot["sizes"] = [*snapshot.get("sizes", []), {"id": "s-orphan", "variant_id": "orphan"}, {"id": "s-none"}]
        snapshot["purchase_links"] = [
            *snapshot.get("purchase_links", []),
            {"store_id": "own", "size_id": "s-orphan", "url": "https://shop.test/products/orphan"},
            {"store_id": "own", "size_id": "s-none", "url": "https://shop.test/products/none"},
            {"size_id": "s-pc", "url": "https://shop.test/products/pc"},
        ]
        assert store_pages(snapshot, "ELEGOO") == store_pages(store_snapshot("ELEGOO"), "ELEGOO")

    def test_is_only_an_https_page_on_the_brands_own_website(self) -> None:
        snapshot = store_snapshot("ELEGOO")
        snapshot["purchase_links"] = [
            {"store_id": "own", "size_id": "s-pc", "url": url}
            for url in [
                "https://elsewhere.test/products/pc",
                "http://shop.test/products/pc",
                "https://notshop.test/products/pc",
                "https://[broken/products/pc",
            ]
        ]
        assert store_pages(snapshot, "ELEGOO") == {}
        snapshot["purchase_links"].append({"store_id": "own", "size_id": "s-pc", "url": "https://eu.shop.test/pc"})
        assert store_pages(snapshot, "ELEGOO") == {"pc": ("https://eu.shop.test/pc",)}
        snapshot["brands"] = [{"id": "b", "name": "ELEGOO"}]
        assert store_pages(snapshot, "ELEGOO") == {}
        snapshot["brands"] = [{"id": "b", "name": "ELEGOO", "website": "https://[broken/"}]
        assert store_pages(snapshot, "ELEGOO") == {}
        snapshot["brands"] = [{"id": "b", "name": "ELEGOO", "website": ["https://shop.test/"]}]  # type: ignore[typeddict-item]
        assert store_pages(snapshot, "ELEGOO") == {}

    def test_ranks_pages_by_the_colors_linking_them_not_the_links(self) -> None:
        # One color sold in three sizes links page A; two colors link page B once each.
        snapshot = store_snapshot("ELEGOO")
        snapshot["variants"] = [{"id": color, "filament_id": "pc"} for color in ("black", "white", "red")]
        snapshot["sizes"] = [
            {"id": "black-1", "variant_id": "black"},
            {"id": "black-2", "variant_id": "black"},
            {"id": "black-3", "variant_id": "black"},
            {"id": "white-1", "variant_id": "white"},
            {"id": "red-1", "variant_id": "red"},
        ]
        snapshot["purchase_links"] = [
            {"store_id": "own", "size_id": "black-1", "url": "https://shop.test/a"},
            {"store_id": "own", "size_id": "black-2", "url": "https://shop.test/a"},
            {"store_id": "own", "size_id": "black-3", "url": "https://shop.test/a"},
            {"store_id": "own", "size_id": "white-1", "url": "https://shop.test/b"},
            {"store_id": "own", "size_id": "red-1", "url": "https://shop.test/b"},
        ]
        assert store_pages(snapshot, "ELEGOO") == {"pc": ("https://shop.test/b", "https://shop.test/a")}

    def test_counts_a_page_once_whatever_the_case_of_its_host(self) -> None:
        # PETG's page and the bundle, its host written in capitals, are one page: the bundle is shared,
        # so it is never PETG's fallback.
        snapshot = store_snapshot("ELEGOO")
        snapshot["purchase_links"] = [
            *snapshot.get("purchase_links", []),
            {"store_id": "own", "size_id": "s-petg", "url": "https://SHOP.TEST/products/bundle"},
            {"store_id": "own", "size_id": "s-pc", "url": "https://Shop.Test/products/PC"},
        ]
        pages = store_pages(snapshot, "ELEGOO")
        assert pages["petg"] == ("https://shop.test/products/petg",)
        # The path keeps its case.
        assert pages["pc"] == ("https://shop.test/products/PC",)

    def test_falls_back_only_to_the_filaments_other_pages_of_its_own_in_rank_order(self) -> None:
        # PC's colors link its page on two hosts and a bundle PETG shares; PETG links only the bundle
        # besides its own page, and TPU only the bundle.
        snapshot = store_snapshot("ELEGOO")
        snapshot["variants"] = [*snapshot.get("variants", []), {"id": "v-pc-2", "filament_id": "pc"}]
        snapshot["sizes"] = [*snapshot.get("sizes", []), {"id": "s-pc-2", "variant_id": "v-pc-2"}]
        snapshot["purchase_links"] = [
            *snapshot.get("purchase_links", []),
            {"store_id": "own", "size_id": "s-pc", "url": "https://shop.test/products/pc"},
            {"store_id": "own", "size_id": "s-pc-2", "url": "https://shop.test/products/pc"},
            {"store_id": "own", "size_id": "s-pc", "url": "https://eu.shop.test/products/pc"},
            {"store_id": "own", "size_id": "s-pc", "url": "https://shop.test/products/bundle"},
        ]
        pages = store_pages(snapshot, "ELEGOO")
        assert pages["pc"] == ("https://shop.test/products/pc", "https://eu.shop.test/products/pc")
        assert pages["petg"] == ("https://shop.test/products/petg",)
        assert pages["tpu"] == ("https://shop.test/products/bundle",)
        pc = next(target for target in targets(snapshot, "ELEGOO") if target.filament == "pc")
        assert (pc.url, pc.fallbacks) == ("https://shop.test/products/pc", ("https://eu.shop.test/products/pc",))
        # A sheet has no fallbacks.
        pla = next(target for target in targets(snapshot, "ELEGOO") if target.filament == "pla")
        assert (pla.url, pla.fallbacks) == ("https://example.com/pla.pdf", ())


class TestASheetsProduct:
    def test_matches_when_the_title_has_every_word_of_the_filaments_name(self) -> None:
        assert same_product("PLA Silk+", "PLA Silk+", "Bambu Lab")
        assert same_product("Support for PLA/PETG", "Support for PLA/PETG", "Bambu Lab")

    def test_matches_a_carbon_fibre_filament_to_arianeplasts_carbone(self) -> None:
        assert same_product("PLA CF", "Filament 3D PLA Carbone", "Arianeplast", "PLA")
        assert not same_product("Silk PLA", "Filament PLA+", "Arianeplast", "PLA")

    def test_does_not_match_a_siblings_sheet(self) -> None:
        assert not same_product("PLA Matte", "PLA Basic", "Bambu Lab")
        assert not same_product("PETG HF V2", "PETG+", "Siddament", "PETG")
        assert not same_product("Glow PLA", "PLA", "Devil Design", "PLA")
        assert not same_product("Galaxy PETG", "PET-G", "Devil Design", "PETG")

    @pytest.mark.parametrize(
        ("name", "title", "brand"),
        [
            ("PLA Basic Gradient", "PLA Basic", "Bambu Lab"),
            ("PLA Silk Multi-Color", "PLA Silk", "Bambu Lab"),
            ("PLA Silk Dual-Tricolor", "Anycubic PLA Silk", "Anycubic"),
            ("PLA Matte High Speed Triple-Color", "Hyper Speed Matte PLA", "Eryone"),
            ("PLA Silk High-Speed Quadruple", "Hyper Speed Silk PLA", "Eryone"),
            ("PLA Burnt Titanium Rainbow", "Burnt Titanium PLA", "Eryone"),
            ("PLA Rainbow", "PLA 3D Printing Filament Technical Data Sheet", "SUNLU"),
        ],
    )
    def test_a_filament_that_differs_only_in_its_colors_is_its_lines(self, name: str, title: str, brand: str) -> None:
        assert same_product(name, title, brand, "PLA")

    @pytest.mark.parametrize("title", ["PLA Matte", "PLA+", "PLA CF", "Silk PLA", "PLA High Speed", "PETG"])
    def test_a_colored_filament_is_not_of_a_line_made_otherwise(self, title: str) -> None:
        assert not same_product("PLA Rainbow", title, "SUNLU", "PLA")

    def test_a_count_is_of_colors_only_beside_a_color(self) -> None:
        assert not same_product("PLA Dual", "PLA", "SUNLU", "PLA")

    def test_flexible_says_nothing_of_a_flexible_material(self) -> None:
        assert same_product("Mh Build Series Flexible TPU", "Build Series TPU", "MatterHackers", "TPU")
        assert not same_product("TPU Flexible", "TPU 90A", "NOVTAU", "TPU")
        assert not same_product("Flexible PLA", "PLA", "SUNLU", "PLA")

    def test_reads_a_trade_name_as_what_its_maker_says_it_is(self) -> None:
        assert same_product("PA12 CF", "NylonX", "MatterHackers", "PA12")
        assert same_product("PA12 GF", "NylonG", "MatterHackers", "PA12")
        assert not same_product("PA12 CF", "NylonG", "MatterHackers", "PA12")
        assert not same_product("PETG CF", "NylonX", "MatterHackers", "PETG")

    def test_allows_a_title_without_the_filaments_own_material_unless_it_names_another(self) -> None:
        assert same_product("PLA FiberSilk", "Fiberlogy FiberSilk", "Fiberlogy", "PLA")
        assert not same_product("PLA FiberSilk", "Fiberlogy FiberSilk", "Fiberlogy")
        assert not same_product("PETG HF", "PLA HF", "Bambu Lab", "PETG")

    def test_reads_a_title_whose_words_the_pdf_split_and_ignores_refills(self) -> None:
        assert same_product("PETG CF", "Fiberlogy PE T G+CF", "Fiberlogy", "PETG")
        assert same_product("Matt PET G Matte PETG", "Fiberlogy MATTE PET - G", "Fiberlogy", "PETG")
        assert same_product("Matt PET G Matte PETG", "Fiberlogy MATTE PETG", "Fiberlogy", "PETG")
        assert same_product("Refill ABS", "Fiberlogy ABS", "Fiberlogy", "ABS")

    def test_does_not_find_a_word_run_together_across_the_titles_words(self) -> None:
        assert not same_product("ABS GF", "3DXMAX® ABS 3D Printing Filament", "3DXTech", "ABS")
        assert not same_product("PEEK GF", "ThermaX™ PEEK 3D Printing Filament", "3DXTech", "PEEK")
        assert not same_product("PC", "Elegoo PAHT-CF High Temp Carbon Fiber Nylon 3D Filament", "ELEGOO", "PC")
        assert same_product("PETG", "Fiberlogy PE T G", "Fiberlogy", "PETG")
        assert same_product("ABS GF", "3DXMAX® ABS GF 3D Printing Filament", "3DXTech", "ABS")

    def test_reads_a_filler_the_title_spells_out_as_the_names_short_form(self) -> None:
        assert same_product("PP-CF", "Prusament PP Carbon Fiber", "Prusament", "PP")
        assert same_product("PP-GF", "Prusament PP Glass Fiber", "Prusament", "PP")
        assert not same_product("PP-GF", "Prusament PP Carbon Fiber", "Prusament", "PP")
        assert same_product("PLA CF", "SUNLU PLA Carbon Fiber", "SUNLU", "PLA")

    def test_reads_a_filler_however_its_words_are_apart(self) -> None:
        assert same_product("PP Glass Fiber", "Prusament PP Glass-Fiber", "Prusament", "PP")
        assert same_product("PP-GF", "Prusament PP Glass-Fiber", "Prusament", "PP")

    def test_does_not_find_a_material_inside_another_materials_name(self) -> None:
        assert not same_product("PP-CF", "PPA Carbon Fiber", "Prusament", "PP")
        assert not same_product("PP-CF", "Prusament PPA Carbon Fiber", "Prusament")

    def test_reads_plus_as_a_plus_sign(self) -> None:
        assert same_product("PLA Plus", "OVERTURE PLA +", "Overture", "PLA")
        assert not same_product("PLA Plus", "OVERTURE PLA", "Overture", "PLA")
        assert same_product("PLA Plus", "OVERTURE PLAPlus", "Overture", "PLA")
        assert same_product("PLA+", "OVERTURE PLA Plus", "Overture", "PLA")
        assert same_product("PLA+", "OVERTURE PLA Pl us", "Overture", "PLA")
        assert same_product("PLA Super", "OVERTURE SUPER PLA+", "Overture", "PLA")

    def test_a_material_with_a_plus_sign_is_still_another_material(self) -> None:
        assert not same_product("PLA Plus", "OVERTURE PETG+", "Overture", "PLA")

    def test_a_name_need_not_say_filament_in_a_title_that_does_not(self) -> None:
        assert same_product("PETG Glow In The Dark Filament", "PETG Glow In The Dark", "SUNLU", "PETG")
        assert not same_product("PLA Silk Filament", "PLA", "SUNLU", "PLA")

    def test_reads_luminous_as_glow(self) -> None:
        assert same_product("Luminous Glow In The Dark PETG", "PETG Glow In The Dark", "SUNLU", "PETG")
        assert same_product("Luminous PETG", "PETG Glow", "SUNLU", "PETG")
        assert not same_product("Luminous PETG", "PETG Silk", "SUNLU", "PETG")

    def test_reads_matte_as_matt(self) -> None:
        assert same_product("PET G Matt Matte PETG", "PET-G MATT", "Spectrum", "PETG")

    def test_reads_high_speed_as_hyper_speed(self) -> None:
        assert same_product("PLA Matte High Speed", "Hyper Speed Matte PLA", "Eryone", "PLA")
        assert same_product("ABS High-Speed", "Hyper -Speed ABS", "Eryone", "ABS")
        assert not same_product("ABS High-Speed", "ABS+", "Eryone", "ABS")
        assert same_product("HS Clear High Speed PLA", "Fiberlogy HS PLA CLEAR", "Fiberlogy", "PLA")
        # A sibling's sheet is still not its own.
        assert not same_product("PLA Matte Rainbow", "Hyper Speed Matte PLA", "Eryone", "PLA")

    def test_reads_pa_and_nylon_as_the_polyamide_the_filament_is(self) -> None:
        assert same_product("PA6 Easy PA", "Easy PA", "SUNLU", "PA6")
        assert same_product(
            "Wearx Wear Resistant Nylon Filament PA6",
            "WearX™ Wear Resistant PA6 Copolymer 3D Filament",
            "3DXTech",
            "PA6",
        )
        assert not same_product("PA6 Easy PA", "Easy PA12", "SUNLU", "PA6")
        assert not same_product("Nylon Easy", "Easy PETG", "SUNLU", "PA6")
        assert not same_product("Nylon Easy", "Easy PA12", "SUNLU", "PA6")
        assert not same_product("Nylon Easy", "Easy PA66", "SUNLU", "PA6")
        assert not same_product("PA6 Easy", "Easy PA66", "SUNLU", "PA6")
        assert same_product("Nylon Easy", "Easy PA", "SUNLU", "PA6")
        assert same_product("Nylon Easy", "Easy Nylon", "SUNLU", "PA6")
        assert not same_product("PLA Easy", "Easy PA", "SUNLU", "PLA")

    def test_a_material_the_product_is_for_is_not_its_own(self) -> None:
        assert same_product("PVA PolySupport for PA12", "PolySupport™ for PA12", "Polymaker", "PVA")
        assert same_product("PVA PolySupport for PA12", "PolySupport™️ for PA12", "Polymaker", "PVA")
        assert not same_product("PVA PolySupport for PLA", "PolySupport™ for PA12", "Polymaker", "PVA")
        assert not same_product("ASA", "Support for ABS", "Bambu Lab", "ASA")
        assert not same_product("PVA", "Support for PLA", "Bambu Lab", "PVA")
        assert not same_product("PC-ABS", "PC", "SUNLU", "ABS")


class TestASheetForAFilament:
    GRADIENT = "https://store.bblcdn.com/s7/Bambu_PLA_Basic_Gradient_Technical_Data_Sheet.pdf?v=1"
    DUAL = "https://store.bblcdn.com/s7/Bambu_PLA_Silk_Dual_Color_Technical_Data_Sheet.pdf"

    @staticmethod
    def target(name: str, url: str) -> Target:
        return Target("f", "Bambu Lab", name, "PLA", url)

    def test_is_the_makers_when_its_file_is_named_for_the_filament_whatever_its_title(self) -> None:
        assert file_title(self.GRADIENT) == "Bambu PLA Basic Gradient Technical Data Sheet"
        assert for_filament(self.target("PLA Basic Gradient", self.GRADIENT), "PLA Basic")
        assert for_filament(self.target("PLA Silk Dual Color", self.DUAL), "PLA Silk")

    def test_an_address_that_names_no_file_says_nothing_of_the_filament(self) -> None:
        # AURAPOL's ABS sheet is titled ASA; its Google Drive address ends in "view", which names
        # no other material, and must not vouch for it.
        drive = Target("f", "AURAPOL", "ABS", "ABS", "https://drive.google.com/file/d/1W7l/view")
        assert not for_filament(drive, "ASA")
        assert for_filament(drive, "ABS")
        assert not for_filament(Target("f", "Alzament", "ABS", "ABS", "https://dwn.alza.cz/manual/161246"), "ASA")

    def test_is_held_back_when_neither_its_title_nor_its_file_names_the_filament(self) -> None:
        assert not for_filament(self.target("PLA Matte", self.DUAL), "PLA Silk")

    def test_is_the_makers_when_the_page_we_found_it_on_names_it_for_the_filament(self) -> None:
        url = "https://cdn.shopify.com/s/files/PolySupport_TDS_EN_V5.4.pdf?v=1"
        found = Target("f", "Polymaker", "PolySupport for PLA", "PVA", url, named="PolySupport™ for PLA")
        assert for_filament(found, "PolySupport™")
        assert not for_filament(Target("f", "Polymaker", "PolySupport for PLA", "PVA", url), "PolySupport™")
        assert not for_filament(
            Target("f", "Polymaker", "PolySupport for PA12", "PVA", url, named="PolySupport™ for PLA"), "PolySupport™"
        )


def test_a_filaments_own_page_is_the_one_the_fewest_filaments_link_and_a_shared_page_is_no_fallback() -> None:
    links = {
        "a": {"https://x.com/shared": {"c1", "c2", "c3"}, "https://x.com/a": {"c1"}, "https://x.com/a2": {"c1"}},
        "b": {"https://x.com/shared": {"c4"}},
    }
    assert _rank_pages(links) == {
        "a": ("https://x.com/a", "https://x.com/a2"),
        "b": ("https://x.com/shared",),
    }


def test_of_equal_sharing_the_page_most_colors_link_comes_first_then_the_first_by_address() -> None:
    links = {"a": {"https://x.com/b": {"c1"}, "https://x.com/c": {"c1", "c2"}, "https://x.com/a": {"c1"}}}
    assert _rank_pages(links) == {"a": ("https://x.com/c", "https://x.com/a", "https://x.com/b")}


def test_a_name_s_word_is_in_a_title_as_a_word_run_together_by_its_own_material_or_by_a_synonym() -> None:
    assert _in_title("pla", ["pla", "basic"], "pla", False)
    assert _in_title("petg", ["pe", "t", "g", "cf"], "petg", True)
    assert _in_title("pla", ["basic"], "pla", False)
    assert not _in_title("pla", ["basic"], "pla", True)
    assert _in_title("luminous", ["glow"], None, False)
    assert _in_title("nylon", ["pa6"], "pa6", False)
    assert not _in_title("nylon", ["pa12"], "pa6", False)
    assert not _in_title("tough", ["basic"], None, False)


def test_a_filament_is_a_target_by_our_sheet_else_its_sheet_else_its_first_page_with_the_rest_as_fallbacks() -> None:
    pages = {"1": ("https://x.com/a", "https://x.com/b"), "2": ("https://x.com/c",)}
    ours: dict[str, Found] = {
        "3": {"filament": "3", "url": "https://x.com/ours.pdf", "found_on": "https://x.com/3"},
        "5": {"filament": "5", "url": "https://x.com/five.pdf", "found_on": "https://x.com/5", "named": "PLA Five"},
    }

    def target(id: str, name: str = "PLA", sheet: str | None = None) -> Target | None:
        filament: SnapshotFilament = {"id": id, "brand_id": "b", "name": name, "material": "PLA"}
        if sheet:
            filament["data_sheet_url"] = sheet
        return _target(filament, "X", ours, pages)

    assert target("1", sheet="https://x.com/s.pdf") == Target("1", "X", "PLA", "PLA", "https://x.com/s.pdf")
    assert target("1") == Target("1", "X", "PLA", "PLA", "https://x.com/a", ("https://x.com/b",), store_page=True)
    assert target("3") == Target("3", "X", "PLA", "PLA", "https://x.com/ours.pdf")
    assert target("3", sheet="https://x.com/s.pdf") == Target("3", "X", "PLA", "PLA", "https://x.com/ours.pdf")
    assert target("5") == Target("5", "X", "PLA", "PLA", "https://x.com/five.pdf", named="PLA Five")
    assert target("4") is None
    assert target("2", name="") is None


def test_a_purchase_link_belongs_to_a_color_and_a_filament_of_the_brand_in_one_of_its_stores() -> None:
    variants: dict[str, str | None] = {"v": "f", "w": None, "x": "other"}
    sizes: dict[str, str | None] = {"s": "v", "t": "w", "u": "x", "n": None}

    def owner(size_id: str, store_id: str | None = "st") -> tuple[str, str] | None:
        return _link_owner({"store_id": store_id, "size_id": size_id, "url": ""}, {"st"}, {"f"}, variants, sizes)

    assert owner("s") == ("v", "f")
    assert owner("s", "amazon") is None
    assert owner("s", None) is None
    assert owner("t") is None
    assert owner("u") is None
    assert owner("n") is None
    assert owner("missing") is None


def test_a_host_is_on_a_site_when_it_is_the_site_or_under_it() -> None:
    assert _on_site("elegoo.com", {"elegoo.com"})
    assert _on_site("eu.elegoo.com", {"elegoo.com"})
    assert not _on_site("notelegoo.com", {"elegoo.com"})
    assert not _on_site("elegoo.com", set())


def test_a_match_is_within_when_one_span_holds_it_from_its_start_to_its_end() -> None:
    spans = [(0, 2), (0, 4)]
    # The match is the first two arguments; the spans are the words it may lie inside.
    assert _within(1, 3, spans)  # inside (0, 4), though not inside (0, 2)
    assert not _within(1, 5, spans)  # ends past every span
    assert not _within(0, 1, [])


def test_a_title_names_a_polyamide_unless_it_is_another_material_than_the_filaments_own() -> None:
    assert _names_polyamide(["easy", "pa"], "pa6")
    assert _names_polyamide(["pa6"], "pa6")
    assert not _names_polyamide(["pa12"], "pa6")
    assert not _names_polyamide(["basic"], "pa6")


def test_words_drop_the_brands_own_and_repeats_and_add_the_filler_a_title_spells_out() -> None:
    assert _words("Elegoo PLA PLA Refill Basic", "Elegoo") == ["pla", "basic"]
    assert _words("PP Carbon Fiber", "X") == ["pp", "carbon", "fiber", "cf"]
    assert _words("PP CF Carbon Fiber", "X") == ["pp", "cf", "carbon", "fiber"]
    assert _words("Glass-Fiber PA", "X") == ["glass", "fiber", "pa", "gf"]


def test_a_brands_scope_is_its_sites_its_own_stores_and_its_filaments() -> None:
    snapshot: Snapshot = {
        "brands": [
            {"id": "b", "name": "ELEGOO", "website": "https://www.elegoo.com/"},
            {"id": "n", "name": "ELEGOO", "website": None},
            {"id": "o", "name": "Other", "website": "https://other.com"},
        ],
        "filaments": [
            {"id": "f1", "name": "PLA", "brand_id": "b"},
            {"id": "f2", "name": "PETG", "brand_id": "n"},
            {"id": "f3", "name": "ABS", "brand_id": "o"},
        ],
        "stores": [{"id": "s", "name": "Elegoo"}, {"id": "a", "name": "Amazon"}],
    }
    assert _brand_scope(snapshot, "ELEGOO") == ({"elegoo.com"}, {"s"}, {"f1", "f2"})
    assert _brand_scope(snapshot, "Missing") == (set(), set(), set())


@pytest.mark.parametrize(
    ("brand", "url", "own"),
    [
        ("Amolen", "https://amolen.com/products/petg-basic", True),
        ("Amolen", "https://www.amolen.com/products/petg-basic", True),
        ("Amolen", "https://AMOLEN.com./products/petg-basic", True),
        ("Amolen", "https://amolen.com.example.net/products/petg-basic", False),
        ("Amolen", "https://notamolen.com/products/petg-basic", False),
        ("ROSA3D Filaments", "https://www.rosa3d.pl/en/product/pdf/479", True),
        ("ROSA3D Filaments", "https://rosa3d.example.com/en/product/pdf/479", False),
        # A brand that names no website of its own is not held to one.
        ("Siraya Tech", "https://siraya.tech/pages/abs-gf-tds", True),
    ],
)
def test_a_brands_page_is_on_its_own_website_only_under_its_domain(brand: str, url: str, own: bool) -> None:
    assert on_own_site(brand, url) is own


@pytest.mark.parametrize(
    ("name", "brand", "material", "title", "other"),
    [
        ("PLA Burnt Titanium Triple Color", "Eryone", "PLA", "Eryone PLA Carbon Fiber 3D Printer Filament", True),
        ("Matte PETG", "Eryone", "PETG", "Matte PLA Filament", True),
        ("PETG CF", "MatterHackers", "PETG", "NylonX", True),
        ("PA12 CF", "MatterHackers", "PA12", "NylonX", False),
        # Its own material, written apart.
        ("PETG Premium", "Spectrum", "PETG", "Spectrum PET-G Filament", False),
        ("PETG Premium", "Spectrum", "PETG", "Spectrum PET-G Carbon Fiber Filament", True),
        # One page for both.
        ("ABS", "Eryone", "ABS", "ABS & ABS-CF 3D Printer Filament", False),
        # Titles worded another way than the filament's name, which name nothing it is not.
        ("PLA Basic", "Anycubic", "PLA", "Anycubic 1.75mm PLA 3D Printer Filamen: Reliable and Versatile", False),
        ("PETG Premium", "Spectrum", "PETG", "Filament Spectrum PET-G Premium 1.75mm GLASSY 1kg", False),
        ("PLA Basic", "Maker", "PLA", "", False),
    ],
)
def test_a_page_is_another_products_only_when_its_title_names_another_material_or_filler(
    name: str, brand: str, material: str, title: str, other: bool
) -> None:
    assert other_product(name, title, brand, material) is other
