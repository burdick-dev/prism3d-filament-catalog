"""The merged catalog (ADR 0016): the Open Filament Database's filaments, with OpenPrintTag and
FilamentColors.xyz merged in and makers' data sheets over them, each value naming its source.

Matching (``matching``, ``combine``), precedence (``precedence``, ``maker``), and stable ids and
aliases (``ids``) work on the in-memory model (``model``). Nothing here fetches or stores: the merge
imports neither an HTTP client nor SQLite, which tests/test_boundaries.py holds it to.
"""
