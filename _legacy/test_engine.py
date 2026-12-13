import tempfile, unittest
from pathlib import Path
from desk import engine
from desk.db import connect
class WorkflowTests(unittest.TestCase):
    def setUp(self): self.db=connect(Path(tempfile.mkdtemp())/'desk.db')
    def ready_bug(self):
        r=engine.create_request('The collection dashboard is showing incorrect numbers.',self.db)
        while r['next_question']: r=engine.answer(r['id'],'fixture',self.db)
        return r
    def test_bug_requires_exact_approval_and_tests(self):
        r=engine.investigate(self.ready_bug()['id'],self.db); self.assertEqual(r['status'],'awaiting_approval')
        with self.assertRaises(PermissionError): engine.apply_patch(r['id'],'bad',db=self.db)
        r=engine.approve(r['id'],self.db); r=engine.apply_patch(r['id'],r['approvals'][0]['id'],db=self.db)
        self.assertEqual(r['status'],'resolved_pending_validation'); self.assertTrue(any(x['kind']=='test_report' for x in r['evidence']))
    def test_policy_is_not_bypassed(self):
        r=engine.create_request('Calls are blocked after 7 PM',self.db)
        while r['next_question']: r=engine.answer(r['id'],'India',self.db)
        self.assertEqual(engine.investigate(r['id'],self.db)['status'],'resolved_policy')
    def test_conflict_is_preserved(self):
        r=engine.create_request('We need AI to improve agent productivity',self.db); r=engine.add_conflict(r['id'],'X','Y',self.db)
        self.assertEqual(r['status'],'blocked_on_decision'); self.assertEqual(len(r['conflicts']),1)
        r=engine.resolve_conflict(r['id'],'Policy owner selected constrained history access.',self.db)
        self.assertEqual(r['status'],'product_discovery'); self.assertEqual(r['conflicts'][0]['status'],'resolved')
    def test_approval_cannot_be_reused(self):
        r=engine.investigate(self.ready_bug()['id'],self.db); r=engine.approve(r['id'],self.db)
        approval=r['approvals'][0]['id']; r=engine.apply_patch(r['id'],approval,db=self.db)
        with self.assertRaises(ValueError): engine.apply_patch(r['id'],approval,db=self.db)
if __name__=='__main__': unittest.main()
