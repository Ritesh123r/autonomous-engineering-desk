import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from desk.app.demos import ACTORS as A
from desk.app.service import ROOT, Desk


class DeskCase(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(os.environ, {"DESK_LLM": "off"})
        env.start()
        self.addCleanup(env.stop)
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        target = self.tmp / "target"
        shutil.copytree(ROOT / "target_app", target, ignore=shutil.ignore_patterns("__pycache__", "*.db"))
        self.target = target
        self.desk = Desk(self.tmp / "desk.db", target)

    def ready(self, text, answers=("x", "y")):
        rid = self.desk.create(text, A["requester"])["id"]
        for a in answers:
            if self.desk.view(rid)["next_question"]:
                self.desk.answer(rid, a, A["requester"])
        return rid

    def bug_awaiting_approval(self):
        rid = self.ready("The collection dashboard is showing incorrect numbers.")
        self.desk.investigate(rid, A["engineer"])
        return rid
