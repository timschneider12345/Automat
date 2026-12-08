import datetime as dt
import sqlite3
import unittest
import v252
class V252(unittest.TestCase):
    def light(self,**kwargs):return dict(v252.DEFAULT,enabled=True,pin=2,**kwargs)
    def wall(self,hour,minute=0):return dt.datetime(2026,12,8,hour,minute,tzinfo=v252.TZ)
    def test_midnight_timer(self):
        m=self.light(mode='timer')
        for h,expected in [(16,False),(17,True),(23,True),(0,True),(6,True),(7,False)]:
            self.assertEqual(v252.desired(m,self.wall(h),10,None),expected)
    def test_day_timer(self):
        m=self.light(mode='timer',start='08:00',end='17:00')
        self.assertTrue(v252.desired(m,self.wall(10),10,None))
        self.assertFalse(v252.desired(m,self.wall(17),10,None))
    def test_auto(self):
        m=self.light(mode='auto')
        self.assertFalse(v252.desired(m,self.wall(10),10,None))
        self.assertTrue(v252.desired(m,self.wall(10),100,1))
        self.assertFalse(v252.desired(m,self.wall(10),121,1))
        self.assertTrue(v252.desired(m,self.wall(10),200,1,True))
    def test_pin(self):
        m=v252.normalize_light(self.light(mode='on'))
        with self.assertRaises(ValueError):v252.check_pin(m,{2,17})
        v252.check_pin(m,{17,27})
        with self.assertRaises(ValueError):v252.normalize_light(dict(m,pin=None))
        with self.assertRaises(ValueError):v252.normalize_light(dict(m,mode='timer',start='07:00'))
    def test_categories(self):
        with sqlite3.connect(':memory:') as c:
            c.executescript("CREATE TABLE products(id INTEGER,category TEXT NOT NULL); INSERT INTO products VALUES(1,'Weißwein'),(2,''); CREATE TABLE sales(category TEXT); INSERT INTO sales VALUES('Weißwein');")
            v252.migrate_categories(c);self.assertEqual(set(v252.categories(c)),{'Weißwein','Ohne Kategorie'})
            v252.category_create(c,'Sekt')
            with self.assertRaises(ValueError):v252.category_create(c,'sekt')
            v252.category_rename(c,'Weißwein','Weiss')
            self.assertEqual(c.execute('SELECT category FROM products WHERE id=1').fetchone()[0],'Weiss')
            self.assertEqual(c.execute('SELECT category FROM sales').fetchone()[0],'Weißwein')
            with self.assertRaises(ValueError):v252.category_delete(c,'Weiss')
            v252.category_delete(c,'Sekt');v252.migrate_categories(c);self.assertNotIn('Sekt',v252.categories(c))
if __name__=='__main__':unittest.main()
