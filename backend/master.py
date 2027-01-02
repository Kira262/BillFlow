"""Local only, read-only product master and conservative code suggestions."""
from contextlib import closing
from io import BytesIO, StringIO
import csv
import json
import os
from pathlib import Path
import re
import sqlite3
from collections import defaultdict
from zipfile import ZipFile
import unicodedata

COLUMNS = ['name', 'code', 'pack', 'hsn', 'batch']
ALIASES = {
    'name': ('productname','itemname','product','item','brandname','medicine','description','name','productdescription','stockitemname','prodname'),
    'code': ('productcode','itemcode','pcode','productid','itemid','prodcode','icode','code','sku','stockcode'),
    'pack': ('packing','pack','packsize','packs','packaging','packunit'),
    'hsn': ('hsn','hsncode','hsnno','hsnsac','hsnnumber'),
    'batch': ('batch','batchno','batchnumber','batchid','lot','lotno','lotnumber')
}
def norm(x):
    return ' '.join(unicodedata.normalize('NFC',x).upper().split())


def db_path():
    folder=Path(os.getenv('LOCALAPPDATA') or Path.home()/'.local'/'share')
    return folder/'BillFlow'/'master.sqlite3'


def celltext(val, fmt=''):
    if val is None:
        return ''
    if isinstance(val, (int,float)) and not isinstance(val,bool) and int(val)==val:
        v=str(int(val))
        return v.zfill(len(fmt)) if re.fullmatch('0+',fmt) else v
    return str(val).strip()

def guess(row):
    colnames = [re.sub('[^a-z0-9]','',v.lower()) for v in row]
    return {k:next((colnames.index(a) for a in names if a in colnames),-1) for k,names in ALIASES.items()}

class Master:
    def __init__(self):
        self.raw=None
        self.sheets=[]
        self.index=None
        self.count=0
        self.sheet=0
        self.has_batch=False

    def load(self, data, suffix):
        if suffix not in ('.xlsx','.xls','.csv'):
            raise ValueError('Choose .xlsx, .xls or UTF-8 .csv.')
        if suffix=='.csv':
            self.raw=data.decode('utf-8-sig')
            try:self.dialect=csv.Sniffer().sniff(self.raw[:32768],delimiters=',;\t')
            except csv.Error:self.dialect=csv.excel
            self.sheets=['CSV']
        elif suffix=='.xlsx':
            with ZipFile(BytesIO(data)) as arc:
                if sum(p.file_size for p in arc.infolist())>512*1024**2:
                    raise ValueError('Workbook expands past 512 MB. Use a smaller export.')
            from openpyxl import load_workbook
            self.raw=load_workbook(BytesIO(data),read_only=True,data_only=True,keep_links=False)
            self.sheets=[s.title for s in self.raw.worksheets]
        else:
            import xlrd
            self.raw=xlrd.open_workbook(file_contents=data,on_demand=True,formatting_info=True)
            self.sheets=self.raw.sheet_names()
        self.suffix=suffix
        if not self.sheets: raise ValueError('No sheets found.')
        return self.preview(0)

    @classmethod
    def restore(cls):
        master=cls()
        path=db_path()
        if not path.exists():return master
        try:
            with closing(sqlite3.connect(path)) as db, db:
                db.execute('CREATE TABLE IF NOT EXISTS product_master (id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL)')
                stored=db.execute('SELECT payload FROM product_master WHERE id=1').fetchone()
            if not stored:return master
            payload=json.loads(stored[0])
            if (not isinstance(payload,dict) or type(payload.get('has_batch')) is not bool
                    or not isinstance(payload.get('items'),list)):
                raise ValueError('Saved product master is invalid. Select a trusted master again.')
            index=defaultdict(list)
            for item in payload['items']:
                if (not isinstance(item,dict) or set(item)!=set(COLUMNS)
                        or any(not isinstance(item[k],str) for k in COLUMNS)
                        or not item['name'] or not item['code']):
                    raise ValueError('Saved product master is invalid. Select a trusted master again.')
                index[norm(item['name'])].append(item)
            master.index=index
            master.count=sum(len(items) for items in index.values())
            master.has_batch=payload['has_batch']
            return master
        except (sqlite3.Error,OSError,json.JSONDecodeError) as exc:
            raise ValueError('Cannot restore the local product master. Check the BillFlow user folder.') from exc

    def save(self):
        if self.index is None:
            raise ValueError('Load and connect a product master before saving it.')
        items=[item for entries in self.index.values() for item in entries]
        payload=json.dumps({'has_batch':self.has_batch,'items':items},ensure_ascii=False)
        path=db_path()
        try:
            path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
            with closing(sqlite3.connect(path)) as db, db:
                db.execute('CREATE TABLE IF NOT EXISTS product_master (id INTEGER PRIMARY KEY CHECK(id=1), payload TEXT NOT NULL)')
                db.execute('INSERT OR REPLACE INTO product_master(id,payload) VALUES(1,?)',(payload,))
        except (sqlite3.Error,OSError) as exc:
            raise ValueError('Cannot save the local product master. Check the BillFlow user folder.') from exc

    @staticmethod
    def clear_saved():
        path=db_path()
        if not path.exists():return
        try:
            with closing(sqlite3.connect(path)) as db, db:
                db.execute('DELETE FROM product_master WHERE id=1')
        except (sqlite3.Error,OSError) as exc:
            raise ValueError('Cannot clear the local product master. Check the BillFlow user folder.') from exc

    def rows(self, num):
        if self.suffix=='.csv':
            for row in csv.reader(StringIO(self.raw,newline=''),dialect=self.dialect):
                yield [v.strip() for v in row[:256]]
        elif self.suffix=='.xlsx':
            sheet=self.raw.worksheets[num]
            limit=min(sheet.max_column or 128,256)
            for row in sheet.iter_rows(max_col=limit):
                yield [celltext(c.value,c.number_format or '') for c in row]
        else:
            sheet=self.raw.sheet_by_index(num)
            for i in range(sheet.nrows):
                row=[]
                for j in range(min(256,sheet.ncols)):
                    cell=sheet.cell(i,j)
                    fmt=self.raw.format_map.get(self.raw.xf_list[cell.xf_index].format_key)
                    row.append(celltext(cell.value,fmt.format_str if fmt else ''))
                yield row

    def preview(self, num):
        from itertools import islice
        if not 0<=num<len(self.sheets): raise ValueError('Invalid sheet.')
        self.sheet=num
        self.index=None
        self.count=0
        self.has_batch=False
        rows=list(islice(self.rows(num),50))
        if not rows: rows=[['']]
        ranks=[sum(2 if k in ('name','code') else 1 for k,v in guess(r).items() if v>=0) for r in rows]
        self.preview_rows=rows
        return dict(sheets=self.sheets, sheet=num, rows=rows, header=ranks.index(max(ranks)),
                    guesses=[guess(r) for r in rows])

    def apply(self, header, mapping):
        if not 0<=header<len(self.preview_rows):raise ValueError('Choose a heading row.')
        width=len(self.preview_rows[header])
        if any(type(mapping.get(k,-1)) is not int or not -1<=mapping.get(k,-1)<width for k in COLUMNS):
            raise ValueError('Invalid column.')
        mapped={key:mapping.get(key,-1) for key in COLUMNS}
        indices=[i for i in mapped.values() if i>=0]
        if min(mapped['name'],mapped['code'])<0 or len(indices)!=len(set(indices)):
            raise ValueError('Select separate product name and code columns. Pack and HSN are optional.')
        self.index=None
        self.count=0
        self.has_batch=mapped['batch']>=0
        result=defaultdict(list)
        for n,row in enumerate(self.rows(self.sheet)):
            if n<=header:continue
            r={k:row[i] if 0<=i<len(row) else '' for k,i in mapped.items()}
            if not r['name'] or not r['code']: continue
            result[norm(r['name'])].append(r)
            self.count+=1
        if not self.count:raise ValueError('No rows with both a name and code. Check sheet and header.')
        self.index=result
        return dict(count=self.count,names=len(result),has_batch=self.has_batch)

    def suggest(self,row,selected_code=''):
        if self.index is None:return {'match':'no master'}
        same=self.index.get(norm(row['name']),[])
        if not same:return {'match':'unmatched'}
        if not row['pack'] or not any(r['pack'] for r in same):return {'match':'verify pack'}
        exact=[r for r in same if norm(r['pack']).replace(' ','')==norm(row['pack']).replace(' ','')]
        if not exact:return {'match':'pack mismatch'}
        products={}
        for item in exact:
            products.setdefault((norm(item['code']),norm(item['hsn'])),item)
        choices=[dict(code=item['code'],pack=item['pack'],hsn=item['hsn'])
                 for item in products.values()]
        if selected_code:
            chosen=next((item for item in products.values() if item['code']==selected_code),None)
            if not chosen:return dict(match='invalid selection',choices=choices)
            conflict=bool(chosen['hsn'] and row['hsn'] and chosen['hsn']!=row['hsn'])
            return dict(match='selected',master_code=chosen['code'],master_hsn=chosen['hsn'],
                        master_issue='HSN conflict' if conflict else '',choices=choices)
        if len(products)>1:return dict(match='ambiguous',choices=choices)
        item=next(iter(products.values()))
        if item['hsn'] and row['hsn'] and item['hsn']!=row['hsn']:
            return dict(match='HSN conflict',master_hsn=item['hsn'],choices=choices)
        return dict(match='suggestion',master_code=item['code'],master_hsn=item['hsn'])

    def add(self, entry):
        if self.index is None:
            raise ValueError('Load a product master before adding items.')
        if not isinstance(entry,dict) or set(entry)-set(COLUMNS):
            raise ValueError('Check the product master fields.')
        item={key:entry.get(key,'') for key in COLUMNS}
        if any(not isinstance(value,str) or len(value)>250
               or any(ord(char)<32 for char in value) for value in item.values()):
            raise ValueError('Check the product master fields.')
        item={key:value.strip() for key,value in item.items()}
        if not item['name'] or not item['code'] or not item['pack']:
            raise ValueError('Enter a confirmed product name, master code, and pack.')
        if not norm(item['name']) or not norm(item['code']) or not norm(item['pack']):
            raise ValueError('Enter a confirmed product name, master code, and pack.')
        if self.has_batch and not item['batch']:
            raise ValueError('Enter the confirmed invoice batch before adding to this batch-aware master.')

        name=norm(item['name'])
        pack=norm(item['pack']).replace(' ','')
        code=norm(item['code'])
        batch=norm(item['batch']).replace(' ','')
        same_name=self.index.get(name,[])
        for existing in same_name:
            existing_pack=norm(existing['pack']).replace(' ','')
            if existing_pack==pack:
                if self.has_batch:
                    if norm(existing['batch']).replace(' ','')==batch:
                        raise ValueError('This product name, pack, and batch are already in the master.')
                    if (norm(existing['code'])!=code
                            or norm(existing['hsn'])!=norm(item['hsn'])):
                        raise ValueError('This product name and pack conflict with an existing master entry.')
                    continue
                if (norm(existing['code'])==code
                        and norm(existing['hsn'])==norm(item['hsn'])):
                    raise ValueError('This product name and pack are already in the master.')
                raise ValueError('This product name and pack conflict with an existing master entry.')
        for entries in self.index.values():
            for existing in entries:
                same_product=(norm(existing['name'])==name
                              and norm(existing['pack']).replace(' ','')==pack)
                if norm(existing['code'])==code and not same_product:
                    raise ValueError('This master code is already assigned to another product or pack.')

        self.index[name].append(item)
        self.count+=1
        return dict(count=self.count,names=len(self.index),has_batch=self.has_batch)
