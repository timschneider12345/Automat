import sqlite3
import unittest
from contextlib import contextmanager
from unittest.mock import patch
import extras

class V257(unittest.TestCase):
    def setUp(self):
        self.c=sqlite3.connect(':memory:')
        self.c.row_factory=sqlite3.Row
        self.c.executescript("""
        CREATE TABLE settings(key TEXT PRIMARY KEY,value TEXT);
        CREATE TABLE sales(token TEXT PRIMARY KEY,slot INTEGER,cents INTEGER,name TEXT,status TEXT,created TEXT,cost INTEGER,test INTEGER,fee INTEGER,payment_ref TEXT,category TEXT,paid INTEGER);
        CREATE TABLE events(slot INTEGER,message TEXT);
        CREATE TABLE accounts(permissions TEXT);
        CREATE TABLE products(cost INTEGER);
        """)
        extras.migrate(self.c)
        self.m=dict(extras.MAIL,host='smtp.example.com',sender='sender@example.com',recipient='default@example.com',sale_recipient='sales@example.com',sale_notify=True)
        extras.put(self.c,'mail',self.m);self.c.commit()
    def tearDown(self):
        self.c.close()
    @contextmanager
    def db(self):
        with self.c:yield self.c
    def sale(self,token,test=0,paid=1,status='Verkauf abgeschlossen'):
        self.c.execute('INSERT INTO sales VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(token,1,790,'Riesling',status,'2026-12-08 19:00:00',350,test,None,None,'Weißwein',paid))
        extras.queue_sale_mail(self.c,token);self.c.commit()
    def state(self,token):
        row=self.c.execute('SELECT state FROM sale_mail_queue WHERE token=?',(token,)).fetchone()
        return row[0] if row else None
    def test_delivery_and_dedup(self):
        self.sale('a')
        extras.queue_sale_mail(self.c,'a');self.c.commit()
        with patch('extras.send') as send:
            self.assertTrue(extras.sale_mail_once(self.db))
            self.assertFalse(extras.sale_mail_once(self.db))
            send.assert_called_once()
            self.assertEqual(send.call_args.args[1],'sales@example.com')
            self.assertIn('7,90',send.call_args.kwargs['subject'])
            body=send.call_args.kwargs['body']
            for text in ('Riesling','4,40','20:00 Uhr','Tagesübersicht (Echtverkäufe)'):self.assertIn(text,body)
        self.assertEqual(self.state('a'),'sent')
    def test_test_opt_in(self):
        self.sale('test',1,0,'Testverkauf abgeschlossen')
        self.assertIsNone(self.state('test'))
        extras.save_mail_settings(self.c,{'sale_test':True});self.c.commit()
        self.sale('test2',1,0,'Testverkauf abgeschlossen')
        with patch('extras.send') as send:
            self.assertTrue(extras.sale_mail_once(self.db))
            self.assertIn('TESTVERKAUF',send.call_args.kwargs['subject'])
        self.assertEqual(self.state('test2'),'sent')
    def test_retry_and_disable(self):
        self.sale('a')
        with patch('extras.send',side_effect=OSError('offline')):
            self.assertTrue(extras.sale_mail_once(self.db))
            self.assertFalse(extras.sale_mail_once(self.db))
        self.assertEqual(self.state('a'),'pending')
        extras.save_mail_settings(self.c,{'sale_notify':False});self.c.commit()
        self.assertEqual(self.state('a'),'cancelled')
        self.sale('b')
        self.assertIsNone(self.state('b'))
    def test_paid_review_and_failed_test(self):
        self.sale('review',0,1,'Bezahlt – Ausgabe prüfen')
        self.sale('failed',1,0,'Keine Türöffnung erkannt – Bestand prüfen')
        self.assertIsNone(self.state('failed'))
        with patch('extras.send') as send:
            self.assertTrue(extras.sale_mail_once(self.db))
            self.assertIn('Ausgabe prüfen',send.call_args.kwargs['body'])
        self.assertEqual(self.state('review'),'sent')
    def test_wait_for_door_job(self):
        self.sale('running',0,1,'Entriegelung läuft')
        with patch('extras.send') as send:
            self.assertFalse(extras.sale_mail_once(self.db));send.assert_not_called()
        self.c.execute("UPDATE sales SET status='Verkauf abgeschlossen' WHERE token='running'");self.c.commit()
        with patch('extras.send') as send:
            self.assertTrue(extras.sale_mail_once(self.db));send.assert_called_once()
if __name__=='__main__':unittest.main()
