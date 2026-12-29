from odoo.tests import TransactionCase


class TestProductPricePrecision(TransactionCase):
    def test_install_keeps_accounting_unit_price_precision(self):
        precision = self.env["decimal.precision"]
        for name in ("Product Price", "Foreign Product Price"):
            with self.subTest(precision=name):
                self.assertEqual(precision.precision_get(name), 6)
