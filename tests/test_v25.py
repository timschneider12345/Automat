import tempfile, unittest, sqlite3, json, zipfile, io
from pathlib import Path
import server, accounts, extras
class V25(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.old=server.DB
        server.DB=Path(self.temp.name)/'test.sqlite3'
        server.init()
        with server.db() as c:
            c.execute("CREATE TABLE accounts(name TEXT PRIMARY KEY,hash TEXT NOT NULL,role TEXT NOT NULL)")
            c.execute("INSERT INTO accounts VALUES('staff','dummy','staff')")
            extras.migrate(c)
        server.MODE='simulate';server.configure()
    def tearDown(self):
        server.close_hardware();server.DB=self.old;self.temp.cleanup()
    def test_migration(self):
        with server.db() as c:
            self.assertTrue(server.settings(c)['test_enabled'])
            self.assertFalse(server.settings(c)['tech']['enabled'])
            self.assertIn('refill',extras.rights(c,'staff'))
            self.assertNotIn('tech',extras.rights(c,'staff'))
            extras.migrate(c)
    def test_reports(self):
        with server.db() as c:
            c.execute("INSERT INTO sales(token,slot,cents,name,status,created,cost,test) VALUES('t',1,799,'Wein','Testverkauf abgeschlossen','2026-12-01 10:00:00',300,1)")
            d={'from':'2026-12-01','to':'2026-12-01','test':False}
            self.assertEqual(extras.report(c,d)['count'],0)
            d['test']=True;r=extras.report(c,d)
            self.assertEqual(r['gross'],499)
            self.assertEqual(r['count'],1)
            self.assertNotIn('cost',extras.report(c,d,False)['rows'][0])
            self.assertIn(b'Wein',extras.export(r,'csv')[2])
            with zipfile.ZipFile(io.BytesIO(extras.export(r,'xlsx')[2])) as z:
                self.assertIn('xl/worksheets/sheet1.xml',z.namelist())
            self.assertTrue(extras.export(r,'pdf')[2].startswith(b'%PDF-'))
    def test_permissions(self):
        with server.db() as c:
            staff={'role':'staff','rights':['edit']}
            p=c.execute('SELECT * FROM products LIMIT 1').fetchone()
            with self.assertRaises(server.Problem):
                server.product_save(c,{'id':p['id'],'name':p['name'],'category':p['category'],'cents':p['cents']+1},staff)
            self.assertFalse(extras.can(staff,'tech'))
            self.assertTrue(extras.can({'role':'admin'},'tech'))
    def test_mode_persistence(self):
        with server.db() as c:extras.put(c,'test_enabled',False)
        server.init()
        with server.db() as c:self.assertFalse(server.settings(c)['test_enabled'])
if __name__=='__main__':unittest.main()
