"""Local history of PharmaBytes invoice exports."""
from contextlib import closing
from pathlib import Path
import os
import sqlite3
from .dates import parse_bill


def db_path():
    folder=Path(os.getenv('LOCALAPPDATA') or Path.home()/'.local'/'share')
    return folder/'BillFlow'/'history.sqlite3'


def invoice_key(supplier,invoice,purchase_date):
    def normalized(value,label):
        if (not isinstance(value,str) or len(value)>250
                or any(ord(char)<32 for char in value)):
            raise ValueError(f'Check the {label} before checking export history.')
        value=' '.join(value.upper().split())
        if not value:raise ValueError(f'Enter the {label} before checking export history.')
        return value

    supplier=normalized(supplier,'supplier')
    invoice=normalized(invoice,'invoice number')
    if not isinstance(purchase_date,str):
        raise ValueError('Enter a valid purchase date before checking export history.')
    purchase=parse_bill(purchase_date)
    if not purchase:raise ValueError('Enter a valid purchase date before checking export history.')
    start=purchase.year if purchase.month>=4 else purchase.year-1
    return supplier,invoice,f'{start}-{start+1}'


def _connect():
    path=db_path()
    path.parent.mkdir(mode=0o700,parents=True,exist_ok=True)
    db=sqlite3.connect(path)
    db.execute('''CREATE TABLE IF NOT EXISTS invoices (
        supplier TEXT NOT NULL,
        invoice TEXT NOT NULL,
        financial_year TEXT NOT NULL,
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(supplier,invoice,financial_year)
    )''')
    db.commit()
    return db


def was_exported(supplier,invoice,purchase_date):
    key=invoice_key(supplier,invoice,purchase_date)
    try:
        with closing(_connect()) as db, db:
            return db.execute(
                'SELECT 1 FROM invoices WHERE supplier=? AND invoice=? AND financial_year=?',
                key).fetchone() is not None
    except (sqlite3.Error,OSError) as exc:
        raise ValueError('Cannot access local invoice history. Check the BillFlow user folder.') from exc


def record_export(supplier,invoice,purchase_date):
    key=invoice_key(supplier,invoice,purchase_date)
    try:
        with closing(_connect()) as db, db:
            db.execute('INSERT OR IGNORE INTO invoices(supplier,invoice,financial_year) VALUES(?,?,?)',key)
    except (sqlite3.Error,OSError) as exc:
        raise ValueError('Cannot save local invoice history. Check the BillFlow user folder.') from exc
