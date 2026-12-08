import tempfile, unittest, time
from pathlib import Path
from unittest.mock import patch
import server, extras, sumup_api
class V251(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.old=server.DB
        server.DB=Path(self.temp.name)/'test.sqlite3'
        server.orders.clear();server.MODE='simulate';server.init()
        with server.db() as c:
            c.execute("CREATE TABLE accounts(name TEXT PRIMARY KEY,hash TEXT NOT NULL,role TEXT NOT NULL)")
            extras.migrate(c)
        server.configure()
    def tearDown(self):
        server.close_hardware();server.orders.clear();server.DB=self.old;self.temp.cleanup()
    def test_global_pulse(self):
        with server.db() as c:extras.put(c,'pulse',6);extras.put(c,'tech_slot',7)
        server.configure()
        self.assertEqual(server.pulse(1),6)
        self.assertEqual(server.pulse(7),6)
    def test_payment_verification(self):
        m={'merchant':'MTEST'}
        t={'status':'SUCCESSFUL','merchant_code':'MTEST','currency':'EUR','amount':7.9,'id':'abc','payment_type':'POS'}
        self.assertTrue(sumup_api.verified(m,t,790))
        self.assertFalse(sumup_api.verified(m,t,791))
        self.assertFalse(sumup_api.verified(m,dict(t,status='PENDING'),790))
        self.assertFalse(sumup_api.verified(m,dict(t,merchant_code='OTHER'),790))
    def test_paid_review_no_open(self):
        with server.db() as c:
            extras.put(c,'sumup',dict(sumup_api.DEFAULT,merchant='MTEST'))
            p=dict(token='test',id=1,product=1,cents=790,name='Riesling',category='Weißwein',cost=350,sandbox=True,client='client',cancelled=True)
            sumup_api.set_pending(c,p)
            t={'status':'SUCCESSFUL','merchant_code':'MTEST','currency':'EUR','amount':7.9,'id':'abc','payment_type':'POS'}
            with patch('sumup_api.transaction',return_value=t),patch('server.start_open') as op:
                result=server.payment_result(c,'test',False)
                self.assertEqual(result['state'],'review');op.assert_not_called()
            self.assertIsNone(sumup_api.pending(c))
            row=c.execute("SELECT * FROM sales WHERE token='test'").fetchone()
            self.assertEqual(row['paid'],1);self.assertEqual(row['category'],'Weißwein');self.assertEqual(row['test'],1)
    def test_pending_no_open(self):
        with server.db() as c:
            sumup_api.set_pending(c,dict(token='test',client='client'))
            with patch('sumup_api.transaction',return_value=None),patch('server.start_open') as op:
                self.assertEqual(server.payment_result(c,'test',True)['state'],'pending');op.assert_not_called()
            self.assertIsNotNone(sumup_api.pending(c))
if __name__=='__main__':unittest.main()
