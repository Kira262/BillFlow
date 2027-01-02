import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from backend import history


class History(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path=Path(self.temp.name)/'history.sqlite3'
        mock=patch.object(history,'db_path',return_value=self.path)
        mock.start()
        self.addCleanup(mock.stop)

    def test_supplier_invoice_and_financial_year_form_duplicate_key(self):
        self.assertEqual(history.invoice_key(' Example Supplier ',' inv 007 ','31-03-2026'),
                         ('EXAMPLE SUPPLIER','INV 007','2025-2026'))
        self.assertFalse(history.was_exported('Example Supplier','INV 007','31-03-2026'))
        history.record_export('Example Supplier','INV 007','31-03-2026')
        self.assertTrue(history.was_exported(' example  supplier ','inv 007','15-03-2026'))
        self.assertFalse(history.was_exported('Example Supplier','INV 007','01-04-2026'))
        self.assertFalse(history.was_exported('Example Supplier','INV 007','01-04-2027'))

    def test_invalid_export_identity_is_rejected(self):
        for values in (('', 'INV 007', '31-03-2026'),
                       ('Example Supplier', '', '31-03-2026'),
                       ('Example Supplier', 'INV 007', '')):
            with self.subTest(values=values), self.assertRaises(ValueError):
                history.record_export(*values)
