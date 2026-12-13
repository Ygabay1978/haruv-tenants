import unittest,json
from test_payment_recording import DB,receipts
class MultipleMonths(unittest.TestCase):
 def setUp(self):
  self.db=DB();self.original={'year':2026,'monthly':100.1,'monthlyPayments':[100]*9+[0,0,0],'paid':900,'due':300.2,'paymentNotes':{'9':'Earlier transfer'}}
  self.db.execute('INSERT INTO apartments VALUES(1,?)',(json.dumps(self.original),));self.db.c.commit();self.body={'apt':1,'year':2026,'months':[10,11,12],'kind':'dues','payer':'Example tenant','amount':'300.00','paymentDate':'2020-01-03','method':'העברה בנקאית','reference':'MULTI-TEST','recordPayment':True,'remainingBalance':'0'}
 def data(self):return json.loads(self.db.execute('SELECT payload FROM apartments WHERE apt=1').fetchone()['payload'])
 def test_one_receipt_one_note_and_no_double_count(self):
  a=receipts.issue(self.db,self.body,'admin');d=self.data();self.assertEqual(d['monthlyPayments'],[100]*12);self.assertEqual(d['paid'],1200);self.assertNotIn('10',d['paymentNotes']);self.assertNotIn('11',d['paymentNotes']);self.assertIn('10, 11, 12',d['paymentNotes']['12']);self.assertEqual(d['paymentNotes']['9'],'Earlier transfer');b=receipts.issue(self.db,self.body,'admin');self.assertEqual(a['number'],b['number']);self.assertFalse(b['created'])
 def test_rejects_ambiguous_allocation(self):
  self.body['amount']='301.00'
  with self.assertRaises(ValueError):receipts.issue(self.db,self.body,'admin')
  self.assertEqual(self.data(),self.original)
 def test_paid_total_is_reconciled_to_months(self):
  self.original['paid']=800;self.db.execute('UPDATE apartments SET payload=?',(json.dumps(self.original),));self.db.c.commit();receipts.issue(self.db,self.body,'admin');self.assertEqual(self.data()['paid'],1200)
if __name__=='__main__':unittest.main()
