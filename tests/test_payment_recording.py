import unittest,sys,types,sqlite3,json
from pathlib import Path
import importlib.util
root=Path(__file__).resolve().parent
if not (root/'receipts.py').exists():root=root.parent
docs=types.ModuleType('receipt_docs');docs.months=[str(i) for i in range(1,13)];docs.render=lambda payload:b'%PDF-test';original_docs=sys.modules.get('receipt_docs');sys.modules['receipt_docs']=docs
try:
 spec=importlib.util.spec_from_file_location('payment_receipts_under_test',root/'receipts.py');receipts=importlib.util.module_from_spec(spec);spec.loader.exec_module(receipts)
finally:
 if original_docs is None:sys.modules.pop('receipt_docs',None)
 else:sys.modules['receipt_docs']=original_docs
from contextlib import contextmanager
class DB:
 def __init__(self):
  self.c=sqlite3.connect(':memory:');self.c.row_factory=sqlite3.Row
  self.c.executescript('CREATE TABLE apartments(apt INTEGER PRIMARY KEY,payload TEXT);CREATE TABLE receipts(id TEXT PRIMARY KEY,number TEXT,apt INTEGER,kind TEXT,source_key TEXT,payload TEXT,pdf TEXT,sha256 TEXT,issued INTEGER);CREATE TABLE receipt_sequences(year INTEGER PRIMARY KEY,last_number INTEGER);CREATE TABLE receipt_revisions(receipt_id TEXT,old_source_key TEXT);')
 def execute(self,*args):return self.c.execute(*args)
 @contextmanager
 def transaction(self,lock=None):
  self.c.execute('BEGIN')
  try:yield self;self.c.commit()
  except BaseException:self.c.rollback();raise
class Payments(unittest.TestCase):
 def setUp(self):
  self.db=DB();self.snapshot={'year':2026,'monthlyPayments':[100]*11+[0],'paid':1100,'due':100.25,'owners':['Owner'],'tenants':['Tenant'],'paymentNotes':{}}
  self.db.execute('INSERT INTO apartments VALUES(?,?)',(1,json.dumps(self.snapshot)));self.db.c.commit()
  self.body={'apt':1,'year':2026,'months':[12],'kind':'dues','payer':'Tenant','amount':'100.00','paymentDate':'2020-01-03','method':'העברה בנקאית','reference':'TESTREF123','recordPayment':True,'remainingBalance':'0.00'}
 def data(self):return json.loads(self.db.execute('SELECT payload FROM apartments WHERE apt=1').fetchone()['payload'])
 def test_atomic_update_and_numbered_receipt(self):
  out=receipts.issue(self.db,self.body,'admin');self.assertTrue(out['created']);d=self.data();self.assertEqual(d['monthlyPayments'][11],100);self.assertEqual(d['paid'],1200);self.assertEqual(d['due'],0);self.assertEqual(d['owners'],self.snapshot['owners']);self.assertIn('TESTREF123',d['paymentNotes']['12']);self.assertEqual(self.db.execute('SELECT count(*) n FROM receipts').fetchone()['n'],1)
 def test_duplicate_does_not_add_payment_or_receipt(self):
  a=receipts.issue(self.db,self.body,'admin');b=receipts.issue(self.db,self.body,'admin');self.assertFalse(b['created']);self.assertEqual(a['number'],b['number']);self.assertEqual(self.data()['paid'],1200)
 def test_render_error_rolls_back(self):
  original=docs.render
  def fail(_):raise RuntimeError('PDF failure')
  docs.render=fail
  try:
   with self.assertRaises(RuntimeError):receipts.issue(self.db,self.body,'admin')
  finally:docs.render=original
  self.assertEqual(self.data(),self.snapshot)
 def test_conflicting_month_rejected(self):
  d=self.data();d['monthlyPayments'][11]=50;self.db.execute('UPDATE apartments SET payload=?',(json.dumps(d),));self.db.c.commit()
  with self.assertRaises(ValueError):receipts.issue(self.db,self.body,'admin')
  self.assertEqual(self.data()['monthlyPayments'][11],50)
 def test_negative_balance_rejected(self):
  with self.assertRaises(ValueError):receipts.issue(self.db,dict(self.body,remainingBalance='-1'),'admin')
  self.assertEqual(self.data(),self.snapshot)
if __name__=='__main__':unittest.main()
