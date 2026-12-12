"""The reference dataset, catalog.db: a DoltLite file with its tables, migrations, transactions and
committed snapshots.

Importing catalog.storage.dolt makes DoltLite the engine behind Python's ``sqlite3`` for the whole
process. This package's own import loads nothing, so ``python -m catalog.storage.plain`` writes a
plain SQLite file in a process that never loads DoltLite.
"""
