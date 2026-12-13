from catalog.datasheets.targets import Found, Snapshot, Target, file_title, for_filament, same_product, targets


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
    # A sheet we found fills in where the database links none, and never replaces its link.
    found: list[Found] = [
        {"filament": "3", "url": "https://example.com/silk.pdf", "found_on": "https://example.com/silk"},
        {"filament": "1", "url": "https://example.com/ours.pdf", "found_on": "https://example.com/abs"},
        {"filament": "9", "url": "https://example.com/gone.pdf", "found_on": "https://example.com/gone"},
    ]
    assert [(target.name, target.url) for target in targets(snapshot, "Bambu Lab", found)] == [
        ("ABS", "https://example.com/abs.pdf"),
        ("PLA Basic", "https://example.com/pla.pdf"),
        ("PLA Silk", "https://example.com/silk.pdf"),
    ]


class TestASheetsProduct:
    def test_matches_when_the_title_has_every_word_of_the_filaments_name(self) -> None:
        assert same_product("PLA Silk+", "PLA Silk+", "Bambu Lab")
        assert same_product("Support for PLA/PETG", "Support for PLA/PETG", "Bambu Lab")

    def test_does_not_match_a_siblings_sheet(self) -> None:
        assert not same_product("PLA Basic Gradient", "PLA Basic", "Bambu Lab")
        assert not same_product("PLA Silk Multi-Color", "PLA Silk", "Bambu Lab")

    def test_allows_a_title_without_the_filaments_own_material_unless_it_names_another(self) -> None:
        assert same_product("PLA FiberSilk", "Fiberlogy FiberSilk", "Fiberlogy", "PLA")
        assert not same_product("PLA FiberSilk", "Fiberlogy FiberSilk", "Fiberlogy")
        assert not same_product("PETG HF", "PLA HF", "Bambu Lab", "PETG")

    def test_reads_a_title_whose_words_the_pdf_split_and_ignores_refills(self) -> None:
        assert same_product("PETG CF", "Fiberlogy PE T G+CF", "Fiberlogy", "PETG")
        assert same_product("Matt PET G Matte PETG", "Fiberlogy MATTE PET - G", "Fiberlogy", "PETG")
        assert same_product("Matt PET G Matte PETG", "Fiberlogy MATTE PETG", "Fiberlogy", "PETG")
        assert same_product("Refill ABS", "Fiberlogy ABS", "Fiberlogy", "ABS")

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
        assert same_product("PLA Super", "OVERTURE SUPER PLA+", "Overture", "PLA")

    def test_a_material_with_a_plus_sign_is_still_another_material(self) -> None:
        assert not same_product("PLA Plus", "OVERTURE PETG+", "Overture", "PLA")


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

    def test_is_held_back_when_neither_its_title_nor_its_file_names_the_filament(self) -> None:
        assert not for_filament(self.target("PLA Silk Multi-Color", self.DUAL), "PLA Silk")
