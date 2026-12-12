"""The open sources' snapshots: downloading them (``download``) and checking each one's shape at the
edge (``ofdb``, ``openprinttag``, ``filamentcolors``), so a malformed record stops the run with an error
naming its source instead of reaching the merge.

The per-source modules are typed records and their checks only; they import no HTTP client.
"""
