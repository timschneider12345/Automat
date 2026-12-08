import datetime as dt
import sqlite3
import unittest
import extras
import report_pdf

class V256(unittest.TestCase):
    def setUp(self):
        self.c=sqlite3.connect(':memory:')
        self.c.row_factory=sqlite3.Row
        self.c.execute('CREATE TABLE sales(token TEXT, created TEXT, cents INTEGER, cost INTEGER, fee INTEGER, test INTEGER, status TEXT, paid INTEGER, name TEXT, category TEXT, slot INTEGER, payment_ref TEXT)')
    def tearDown(self):
        self.c.close()
    def sale(self,token,day,cents,cost,test=0,status='Verkauf abgeschlossen',paid=0):
        self.c.execute('INSERT INTO sales VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(token,'2026-12-'+day+' 12:00:00',cents,cost,None,test,status,paid,'Wein','Rotwein',1,None))
    def test_dashboard(self):
        self.sale('a','07',900,400)
        self.sale('b','08',800,300)
        self.sale('t','08',999,100,1)
        self.sale('failed','08',500,100,status='Vorbereitung')
        d=extras.dashboard_report(self.c,dt.date(2026,12,8),False,True)
        self.assertEqual((d['today_gross'],d['gross'],d['today_count'],d['total']),(500,1000,1,1700))
        self.assertNotIn('rows',d)
        restricted=extras.dashboard_report(self.c,dt.date(2026,12,8),False,False)
        for k in ('today_gross','gross','cost'):self.assertNotIn(k,restricted)
        test=extras.dashboard_report(self.c,dt.date(2026,12,8),True,True)
        self.assertEqual(test['today_gross'],899)
        self.sale('unknown','08',1000,None)
        unknown=extras.dashboard_report(self.c,dt.date(2026,12,8),False,True)
        self.assertIsNone(unknown['today_gross'])
        self.assertIsNone(unknown['gross'])
    def test_pdf(self):
        self.sale('a','08',900,400)
        self.sale('b','07',800,300)
        self.sale('failed','08',500,100,status='Vorbereitung')
        r=extras.report(self.c,{'from':'2026-12-01','to':'2026-12-08','test':False})
        pdf=extras.export(r,'pdf')[2]
        self.assertTrue(pdf.startswith(b'%PDF-'))
        self.assertLess(pdf.index(b'07.12.2026'),pdf.index(b'08.12.2026',pdf.index(b'07.12.2026')))
        self.assertIn(b'17,00',pdf)
        self.assertIn(b'Anzahl der Verk\xe4ufe: 2',pdf)
        for term in (b'Einkauf',b'Geb\xfchren',b'Kategorie',b'Vorbereitung',b'Rohertrag'):self.assertNotIn(term,pdf)
        csv=extras.export(r,'csv')[2].decode('utf-8-sig')
        self.assertIn('Gebühr EUR',csv)
        self.assertIn('Einkauf EUR',csv)
        self.assertIn('Vorbereitung',csv)
if __name__=='__main__':unittest.main()
