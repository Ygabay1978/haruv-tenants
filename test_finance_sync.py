import json,unittest,tempfile
from pathlib import Path
import storage,finance_sync
class SyncTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.c=storage.connect(str(Path(self.temp.name)/'test.db'));self.c.execute('INSERT INTO summary VALUES(1,?)',('old',));self.original={'paid':100.0,'due':.5,'monthlyPayments':[100]+[0]*11,'name':'Example resident','ownerContacts':[{'email':'private@example.invalid'}]};self.c.execute('INSERT INTO apartments VALUES(1,?)',(json.dumps(self.original),));self.c.commit()
  s={k:100.0 for k in finance_sync.SUMMARY_KEYS};s.update(fixedCosts=[{'name':'Maintenance','amount':10}],months=[str(x) for x in range(12)],monthlyIncome=[100]*12,monthlyExpenses=[50]*12,collectionPct=.5)
  self.body={'sourceVersion':'2026-12-08T09:08:38.892Z','summary':s,'balances':[{'apt':1,'expectedPaid':100,'due':0}]}
 def tearDown(self):self.c.close();self.temp.cleanup()
 def preview(self):return finance_sync.apply(self.c,dict(self.body,preview=True),'admin@example.invalid')
 def test_preview_no_mutation_and_atomic_commit(self):
  r=self.preview();self.assertEqual(json.loads(self.c.execute('SELECT payload FROM apartments').fetchone()['payload']),self.original)
  out=finance_sync.apply(self.c,dict(self.body,expectedRevision=r['revision']),'admin@example.invalid');self.assertTrue(out['saved']);p=json.loads(self.c.execute('SELECT payload FROM apartments').fetchone()['payload']);self.assertEqual(p,dict(self.original,due=0));self.assertEqual(self.c.execute('SELECT COUNT(*) AS n FROM finance_imports').fetchone()['n'],1)
  self.assertTrue(finance_sync.apply(self.c,self.body,'admin@example.invalid')['unchanged'])
 def test_stale_preview_is_rejected(self):
  r=self.preview();self.c.execute('UPDATE summary SET html=?',('newer',));self.c.commit()
  with self.assertRaises(ValueError):finance_sync.apply(self.c,dict(self.body,expectedRevision=r['revision']),'admin')
  self.assertEqual(json.loads(self.c.execute('SELECT payload FROM apartments').fetchone()['payload'])['due'],.5)
 def test_paid_conflict_no_summary_update(self):
  self.body['balances'][0]['expectedPaid']=99
  with self.assertRaises(ValueError):self.preview()
  self.assertEqual(self.c.execute('SELECT html FROM summary').fetchone()['html'],'old')
 def test_private_fields_invalid_money_and_duplicate_rejected(self):
  self.body['summary']['bankBalance']=500
  with self.assertRaises(ValueError):self.preview()
  del self.body['summary']['bankBalance'];self.body['summary']['totalPaid']=float('nan')
  with self.assertRaises(ValueError):self.preview()
  self.body['summary']['totalPaid']=100;self.body['balances']*=2
  with self.assertRaises(ValueError):self.preview()
 def test_missing_preview_and_missing_apartment_rejected(self):
  with self.assertRaises(ValueError):finance_sync.apply(self.c,self.body,'admin')
  self.body['balances'][0]['apt']=2
  with self.assertRaises(ValueError):self.preview()
if __name__=='__main__':unittest.main()
