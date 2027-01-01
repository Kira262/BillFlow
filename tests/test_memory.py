import json
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from backend import memory
import test_local


class Memory(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=Path(tmp.name)/'test.sqlite3'
        mock=patch.object(memory,'db_path',return_value=self.path)
        mock.start()
        self.addCleanup(mock.stop)
        self.source=dict(name='Product CV 10',pack='10 TAB',manufacturer='Test Co',item_code='0001',hsn='')
        self.edits=dict(company='Example',rows=[dict(source=self.source,changes={'pack':'15ML','hsn':'001234'})])
        self.query=dict(company=' example ',rows=[self.source])

    def test_restart(self):
        def post(server,action,data):
            status,body=server.call('POST','/memory/'+action,json.dumps(data),server.h)
            self.assertEqual(status,200)
            return json.loads(body)
        server=test_local.LocalServer()
        server.setUp()
        try:
            self.assertEqual(server.call('POST','/memory/list')[0],403)
            self.assertEqual(post(server,'save',self.edits)['saved'],2)
        finally:
            server.doCleanups()
        server=test_local.LocalServer()
        server.setUp()
        self.addCleanup(server.doCleanups)
        self.assertEqual(post(server,'match',self.query)['matches'],[{'pack':'15ML','hsn':'001234'}])
        rules=post(server,'list',{})['rules']
        post(server,'forget',{'id':rules[0]['id']})
        self.assertEqual(len(post(server,'list',{})['rules']),1)

    def test_isolation(self):
        memory.handle('save',self.edits)
        for k in ('name','pack','manufacturer','item_code'):
            other=dict(self.source,**{k:'other'})
            self.assertEqual(memory.handle('match',dict(company='Example',rows=[other]))['matches'],[{}])
        self.assertEqual(memory.handle('match',dict(self.query,company='Other'))['matches'],[{}])
        self.assertEqual(memory.handle('match',dict(company='Example',rows=[dict(self.source,hsn='999999')]))['matches'],[{'pack':'15ML'}])

    def test_no_transaction_data(self):
        for field in ('batch','qty','rate','discount','scheme','exp','printed','free_qty','bill_date'):
            with self.assertRaises(ValueError):
                memory.handle('save',dict(company='Example',rows=[dict(source=self.source,changes={field:'123'})]))
        self.assertFalse(memory.handle('list',{})['rules'])

    def test_conflict_rollback(self):
        memory.handle('save',self.edits)
        with self.assertRaises(ValueError):
            memory.handle('save',dict(company='Example',rows=[dict(source=self.source,changes={'name':'Product corrected','pack':'25ML'})]))
        self.assertEqual(memory.handle('match',self.query)['matches'],[{'pack':'15ML','hsn':'001234'}])
