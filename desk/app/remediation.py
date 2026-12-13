"""Known, reviewable remediations. Each returns a proposal or None when it cannot apply safely."""

import difflib
import hashlib
import json
import uuid
from pathlib import Path

REPRO = '''"""Reproduction for {rid}: the dashboard total must exclude non-active accounts."""
import unittest

import {module}


class Reproduction(unittest.TestCase):
    def test_total_counts_only_active_accounts(self):
        self.assertEqual({module}.collection_total("data/ledger.db"), {expected})


if __name__ == "__main__":
    unittest.main()
'''


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def fingerprint(files):
    return sha(json.dumps(files, sort_keys=True))


def missing_status_filter(target, rel, expected_total, rid):
    src = (Path(target) / rel).read_text()
    a, b = 'FROM accounts"', '" WHERE portfolio = ?"'
    if src.count(a) != 1 or src.count(b) != 1:
        return None
    new = src.replace(a, "FROM accounts WHERE status = 'active'\"").replace(b, '" AND portfolio = ?"')
    module = Path(rel).stem
    test_rel = f"test_repro_{rid.lower().replace('-', '_')}.py"
    test_src = REPRO.format(rid=rid, module=module, expected=expected_total)
    files = {rel: new, test_rel: test_src}
    diff = "".join(difflib.unified_diff(src.splitlines(True), new.splitlines(True), f"a/{rel}", f"b/{rel}"))
    diff += "".join(difflib.unified_diff([], test_src.splitlines(True), "/dev/null", f"b/{test_rel}"))
    return {
        "proposal_id": "CHG-" + uuid.uuid4().hex[:8].upper(),
        "remediation": "missing_status_filter",
        "summary": f"Restrict {rel} aggregation to active accounts and add a reproduction test.",
        "files": files,
        "diff": diff,
        "fingerprint": fingerprint(files),
        "base": {rel: sha(src)},
        "test_module": test_rel[:-3],
    }


def broken_variant(files, rel):
    """Fault injection: a deliberately wrong version of the patch, to prove failures are reported."""
    return {**files, rel: files[rel].replace("status = 'active'", "status = 'cancelled'")}
