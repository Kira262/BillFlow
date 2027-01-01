"""Supplier-specific reviewed OCR substitutions stored on the user's PC."""
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3

KEYS=('name','pack','item_code','hsn','manufacturer')


def db_path():
    folder=Path(os.getenv('LOCALAPPDATA') or Path.home()/'.local'/'share')
    return folder/'BillFlow'/'corrections.sqlite3'


def clean(s):
    if not isinstance(s,str) or len(s)>250 or any(ord(c)<32 for c in s):
        raise ValueError('Check the product fields before saving.')
    return s.strip()


def norm(s):
    return ' '.join(clean(s).upper().split())


def identity(company,source,k):
    if k not in KEYS or not isinstance(source,dict):
        raise ValueError('Only stable product fields can be remembered.')
    keys=[norm(company),*(norm(source.get(f,'')) for f in ('name','pack','item_code','manufacturer'))]
    if not keys[0] or not keys[1]:
        raise ValueError('A supplier and scanned product name are required.')
    return json.dumps([*keys,k,norm(source.get(k,''))],ensure_ascii=False)


def correction(company,source,k,value):
    sig=identity(company,source,k)
    value=clean(value)
    if not value or value.startswith(('=','+','-','@')) or value==clean(source.get(k,'')):
        raise ValueError('Save a changed, nonempty product value.')
    if k=='hsn' and not re.fullmatch(r'[0-9]{4}(?:[0-9]{2}){0,2}',value):
        raise ValueError('Check HSN before saving. Use 4, 6 or 8 digits.')
    return sig,value


def handle(action,data):
    try:
        path=db_path()
        path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS edits (id INTEGER PRIMARY KEY AUTOINCREMENT, sig TEXT UNIQUE, value TEXT)')
            if action=='forget':
                db.execute('DELETE FROM edits WHERE id=?',(int(data['id']),))
                return dict(ok=True)
            if action=='list':
                rules=[]
                for i,s,v in db.execute('SELECT id,sig,value FROM edits ORDER BY id DESC'):
                    company,name,pack,code,maker,k,before=json.loads(s)
                    rules.append(dict(id=i,company=company,name=name,pack=pack,code=code,maker=maker,key=k,before=before,value=v))
                return dict(rules=rules)
            company=data.get('company','')
            rows=data.get('rows',[])
            if not isinstance(rows,list) or len(rows)>500:
                raise ValueError('Use up to 500 products at a time.')
            if action=='match':
                matches=[]
                for source in rows:
                    found={}
                    if norm(company) and source and norm(source.get('name','')):
                        for key in KEYS:
                            sig=identity(company,source,key)
                            rule=db.execute('SELECT value FROM edits WHERE sig=?',(sig,)).fetchone()
                            if rule and rule[0]!=source.get(key,''):
                                found[key]=rule[0]
                    matches.append(found)
                return dict(matches=matches)
            if action!='save':
                raise ValueError('Unknown memory action.')
            pending={}
            for row in rows:
                for key,value in row['changes'].items():
                    sig,value=correction(company,row['source'],key,value)
                    if pending.setdefault(sig,value)!=value:
                        raise ValueError('Conflicting corrections for one product. Save each variant separately.')
            if not pending:
                raise ValueError('No product corrections to remember.')
            db.execute('BEGIN IMMEDIATE')
            for sig,value in pending.items():
                prior=db.execute('SELECT value FROM edits WHERE sig=?',(sig,)).fetchone()
                if prior and prior[0]!=value:
                    raise ValueError('A different correction is saved. Forget the old entry first.')
                db.execute('INSERT OR IGNORE INTO edits(sig,value) VALUES(?,?)',(sig,value))
            return dict(saved=len(pending))
    except (sqlite3.Error,OSError) as exc:
        raise ValueError('Cannot access local correction memory. Check the BillFlow user folder.') from exc
