# Mechanical type references: evidence and proposal (#232)

Keep hardness and strength out of `type_values`. Plain PLA printed XY tensile strength is the
strongest pilot candidate; plain PETG printed XY is next. The audit did not establish a comparable
range for publication for either, or a comparable hardness range for any type. This work does not
block [Prism3D #739](https://github.com/burdick-dev/prism3d/issues/739).

## Evidence

Screened `catalog.db` from `6bbcb6d` (unchanged at `e786e51`): currently listed, non-discontinued
products, and maker-backed rows for strength. Grouped by catalog type, property, printed direction, specimen label,
test standard and unit. Counts below find candidates; they do not establish comparable cohorts.
Several product rows can share one sheet, and one manufacturer can appear under several brands.

| Candidate | What the screen found | What the sources establish |
|---|---|---|
| PLA tensile strength | 27 product rows across 6 catalog brands for printed XY in MPa with `ISO 527, GB/T 1040`; 16 across 4 for printed Z with that label. | The [PolyLite PLA sheet][polylite] gives 52.3 ± 0.3 MPa XY and 40.5 ± 0.5 MPa Z; specimen settings include 100% infill, 230 °C nozzle, 50 °C bed, ambient environment. [Overture PLA][overture-pla] gives 47.1 ± 1.2 MPa XY and 38.9 ± 0.5 MPa Z; 100% infill, 205 °C nozzle, 40 °C bed, 60 mm/s and 24 h room-temperature conditioning. These make a useful coupon-level pilot shortlist, not a type range. [Bambu PLA Basic][bambu-pla] explicitly anneals and dries its specimens at 55 °C for 8 h and cannot count in an as-printed cohort. |
| PETG tensile strength | 10 product rows across 6 catalog brands in the same XY bucket; 7 across 4 in the Z bucket. | [Overture PETG][overture-petg] reports 47.9 ± 4.8 MPa XY and 45.7 ± 1.7 MPa Z with 100% infill, 240 °C nozzle, 80 °C bed, 45 mm/s, and 24 h room-temperature conditioning. [Bambu PETG Translucent][bambu-petg] reports 33 ± 4 MPa XY and 29 ± 3 MPa Z, with 255 °C nozzle, 70 °C bed, 150 mm/s, and **annealing and drying at 65 °C for 8 h**. The raw bucket also includes a reinforced product (Fiberon PETG-rCF08) and a refill that shares Overture's sheet. Do not present its extrema as a type reference. |
| Shore hardness | `filaments` has Shore A on 104 plain TPU products and Shore D on 15. It stores scale and value, not the procedure used to get the value. TPU-HF, TPE and PEBA also have multiple entries, but counts alone are not tests. | [Francofil TPU 95A][franco] reports 95 Shore A by ISO 868, calls it indicative and warns that part hardness varies by infill. [Inslogic TPU 90A][inslogic] reports Shore A 90 by ISO 868 but does not identify the hardness specimen or conditions; recommended print settings do not supply those details. [Prusament TPU 95A][prusa] reports Shore A 92 ± 0.4 and Shore D 39 ± 0.7 under its own method, outside its explicitly printed-specimen section. The grade name and the durometer result are not interchangeable. Do not combine these as a hardness range. |
| Flexural/impact strength and other types | PLA/PETG printed XY flexural rows are leads, but PETG's most populated flexural group (12 rows, 8 brands, ISO 178) does not identify the specimen process or orientation. PC, Silk PLA and PLA-CF have smaller printed XY tensile groups. | No defensible group was verified in this audit. Keep them unknown. Charpy and Izod, notched and unnotched, tension at yield and at break, molded coupons, raw filament, and unspecified specimens are not substitutes. |

The reader change in [#230](https://github.com/burdick-dev/prism3d-filament-catalog/pull/230) keeps
Izod results in J/m when there is no value per area, and recognizes Fillamentum's tensile
yield/break distinction. Those improve discovery after collect; they do not make those results
interchangeable. Do not convert J/m to kJ/m² without the specimen width needed for the conversion.

The published `made` column currently labels both checked Bambu tensile series `printed`; their
sheets explicitly describe annealing. Recheck the sheet text instead of treating a matching database
label as proof. Correcting the reader is separate work. The review spot-checked the cited sheets,
not every product in each candidate group.

## Publication design, for review

1. Start with a hand-reviewed evidence file for **one type × result × test cohort**: plain PLA,
   printed XY, tensile strength. Confirm the meaning of the endpoint and the actual test standard
   and specimen geometry in each original source. Capture print process and orientation, infill,
   build parameters, post-treatment, conditioning and measurement conditions (for Shore, include
   scale, dwell and specimen thickness). A missing condition that prevents a comparability
   decision excludes the row. Keep a separate cohort for each direction, Shore scale, test
   method and specimen class; never borrow from a base or trait type.
2. Deduplicate repeated sheets, refill sizes and relabels. Require several independent sources; as
   an initial review rule, at least three independent manufacturers or test labs with comparable
   observations, not merely three product rows. Record each product ID, maker, source URL, sheet
   revision or digest, page/quote, exact observation (including bounds or uncertainty) and
   conditions. Review endpoints across independent products; publish a documented observed range
   rather than an average, limit, spec, or precise default. Do not use the Figma values.
3. Only after that review, consider separate `type_references` and `type_reference_evidence`
   relations: one reference row per exact type, property and named cohort (with process, direction,
   method, unit/scale, conditions, low/high and independent-source count), and one evidence row per
   observation above. Leave unsupported cohorts absent; do not add fields to `type_values` or
   `measurements` for these aggregates. Coordinate an exact-schema release separately from v10.
   In the consumer, show a range only when the comparable product result is missing, labeled
   “Not measured on this filament,” with the cohort and sources. Do not use type ranges to
   overwrite, grade, or reject a measured product result.

The product decision before any release is whether to show a **descriptive observed range from
fully documented manufacturer coupon protocols that differ in print settings**, or only ranges
from a shared protocol. Start with the latter unless a reviewer explicitly accepts and defines a
more permissive comparability rule. The former is not a mechanically interchangeable result, and
the current evidence does not justify silently combining those protocols.

[polylite]: https://cdn.shopify.com/s/files/1/0548/7299/7945/files/PolyLite_PLA_TDS_EN_V5.4.pdf
[overture-pla]: https://overture3d.com/cdn/shop/files/OVERTURE_PLA_TDS_EN_V5.1_a4102671-a3b0-416f-9191-7e6feb681e3e.pdf
[bambu-pla]: https://cdn.shopify.com/s/files/1/0584/7236/6216/files/Bambu_PLA_Basic_Technical_Data_Sheet_bf3411ce-be39-4db7-9669-1b4671d2196b.pdf?v=1734060943
[overture-petg]: https://overture3d.com/cdn/shop/files/OVERTURE_PETG_TDS_EN_V5.2_2.pdf
[bambu-petg]: https://cdn.shopify.com/s/files/1/0574/3116/2995/files/Bambu_PETG_Translucent_Technical_Data_Sheet.pdf?v=1704680051
[franco]: https://francofil.fr/wp-content/uploads/2025/10/Fiche-technique-TPU-95A.pdf
[inslogic]: https://cdn.shopify.com/s/files/1/0822/8611/7163/files/Inslogic_TPU90A_Filament_Technical_Data_Sheet_TDS.pdf
[prusa]: https://storage.googleapis.com/prusa3d-content-prod-14e8-wordpress-prusament-prod/2025/05/80316f6d-tds-prusament_tpu_95a_en-1.pdf
