from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install", "l10n_ve_payment_extension", "unreconcile_without_igtf")
class TestUnreconcileWithoutIgtf(TransactionCase):
    """The bill's Unreconcile button must not depend on fields of l10n_ve_igtf."""

    def setUp(self):
        super().setUp()
        product = self.env["product.product"].create({"name": "Supplier service"})
        exempt = self.env["account.tax"].create(
            {"name": "Exempt unreconcile test", "amount": 0, "type_tax_use": "purchase"}
        )
        self.bill = self.env["account.move"].create(
            {
                "move_type": "in_invoice",
                "partner_id": self.env["res.partner"].create({"name": "Supplier"}).id,
                "ref": "SUP-UNRECONCILE",
                "invoice_date": "2026-01-15",
                "invoice_line_ids": [
                    Command.create(
                        {
                            "product_id": product.id,
                            "quantity": 1,
                            "price_unit": 10.0,
                            "tax_ids": [Command.set(exempt.ids)],
                        }
                    )
                ],
            }
        )
        self.bill.action_post()
        self.payment = (
            self.env["account.payment.register"]
            .with_context(active_model="account.move", active_ids=self.bill.ids)
            .create({})
            ._create_payments()
        )
        payable = self.bill.line_ids.filtered(
            lambda line: line.account_id.account_type == "liability_payable"
        )
        self.partial = payable.matched_debit_ids
        self.assertTrue(self.partial)

    def test_unreconcile_payment(self):
        self.bill.js_remove_outstanding_partial(self.partial.id)
        self.assertFalse(self.partial.exists())

    def test_retention_payment_stays_locked(self):
        self.payment.is_retention = True
        with self.assertRaises(UserError):
            self.bill.js_remove_outstanding_partial(self.partial.id)
        self.assertTrue(self.partial.exists())
