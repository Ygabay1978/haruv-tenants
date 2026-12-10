import unittest,json
from test_payment_recording import DB,receipts,docs
class ElectricVehiclePayments(unittest.TestCase):
 def setUp(self):
  self.db=DB();self.ev={'active':True,'months':[None]*10+[25,None],'monthUnpaid':[False]*10+[True,False],'monthNotes':[None]*10+['40 kWh',None],'monthPaymentStatus':[None]*10+['unpaid',None],'peerAverage':{'cost':30}}
  self.snapshot={'year':2026,'monthlyPayments':[100]*12,'paid':1200,'due':0,'electricVehicle':self.ev,'ownerContacts':[{'name':'Example owner'}]}
  self.db.execute('INSERT INTO apartments VALUES(?,?)',(1,json.dumps(self.snapshot)));self.db.c.commit()
  self.body={'apt':1,'year':2026,'months':[11],'kind':'ev','payer':'Example tenant','amount':'25.00','paymentDate':'2020-01-03','method':'העברה בנקאית','reference':'TEST-EV','recordPayment':True}
 def data(self):return json.loads(self.db.execute('SELECT payload FROM apartments WHERE apt=1').fetchone()['payload'])
 def test_paid_status_preserves_charge_and_management(self):
  out=receipts.issue(self.db,self.body,'admin');d=self.data();self.assertTrue(out['created']);self.assertFalse(d['electricVehicle']['monthUnpaid'][10]);self.assertEqual(d['electricVehicle']['monthPaymentStatus'][10],'paid');self.assertIn('40 kWh',d['electricVehicle']['monthNotes'][10]);self.assertEqual(d['electricVehicle']['months'],self.ev['months']);self.assertEqual(d['paid'],1200);self.assertEqual(d['due'],0);self.assertEqual(d['ownerContacts'],self.snapshot['ownerContacts'])
 def test_duplicate_keeps_same_receipt(self):
  a=receipts.issue(self.db,self.body,'admin');b=receipts.issue(self.db,self.body,'admin');self.assertFalse(b['created']);self.assertEqual(a['number'],b['number']);self.assertEqual(self.db.execute('SELECT COUNT(*) n FROM receipts').fetchone()['n'],1)
 def test_mismatched_amount_fails_without_mutation(self):
  self.body['amount']='26.00'
  with self.assertRaises(ValueError):receipts.issue(self.db,self.body,'admin')
  self.assertEqual(self.data(),self.snapshot)
 def test_pdf_failure_rolls_back_status_and_receipt(self):
  before=docs.render
  def fail(_):raise RuntimeError('PDF unavailable')
  docs.render=fail
  try:
   with self.assertRaises(RuntimeError):receipts.issue(self.db,self.body,'admin')
  finally:docs.render=before
  self.assertEqual(self.data(),self.snapshot)
if __name__=='__main__':unittest.main()
