"""Print the state of the books as JSON. Exits 1 if any money is missing or duplicated."""

import json
import sys

from . import store

if __name__ == "__main__":
    with store.open_pool(max_size=2) as db:
        result = store.audit(db) | {"pending": store.pending_summary(db)[0]}
        with db.connection() as conn:
            result["payments"] = conn.execute("SELECT count(*) FROM payments").fetchone()[0]
    print(json.dumps(result))
    sys.exit(1 if result["mismatched_accounts"] or result["unaccounted_paise"] else 0)
