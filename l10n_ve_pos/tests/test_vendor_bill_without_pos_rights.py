from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install", "l10n_ve_pos", "vendor_bill_without_pos_rights")
class TestVendorBillWithoutPosRights(TransactionCase):
    """An accountant with no POS access undoes vendor bills; open tills stay protected."""

    def setUp(self):
        super().setUp()
        self.accountant = new_test_user(
            self.env, login="bill.accountant", groups="account.group_account_manager"
        )
        self.assertFalse(self.accountant.has_group("point_of_sale.group_pos_user"))
        product = self.env["product.product"].create({"name": "Supplier service"})
        exempt = self.env["account.tax"].create(
            {"name": "Exempt test", "amount": 0, "type_tax_use": "purchase"}
        )
        partner = self.env["res.partner"].create({"name": "Supplier"})
        self.bill = self.env["account.move"].create(
            {
                "move_type": "in_invoice",
                "partner_id": partner.id,
                "ref": "SUP-POS-RIGHTS",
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

    def _reconcile_bill(self):
        """Settle the bill with a journal entry, so there is something to undo."""
        payable = self.bill.line_ids.filtered(
            lambda line: line.account_id.account_type == "liability_payable"
        )
        entry = self.env["account.move"].create(
            {
                "move_type": "entry",
                "line_ids": [
                    Command.create(
                        {
                            "account_id": payable.account_id.id,
                            "partner_id": self.bill.partner_id.id,
                            "debit": payable.credit,
                        }
                    ),
                    Command.create(
                        {
                            "account_id": self.bill.invoice_line_ids.account_id.id,
                            "credit": payable.credit,
                        }
                    ),
                ],
            }
        )
        entry.action_post()
        debit = entry.line_ids.filtered(lambda line: line.account_id == payable.account_id)
        (payable + debit).reconcile()
        self.assertTrue(payable.matched_debit_ids)
        return payable

    def test_reset_to_draft(self):
        self.bill.with_user(self.accountant).button_draft()
        self.assertEqual(self.bill.state, "draft")

    def test_unreconcile(self):
        payable = self._reconcile_bill()
        payable.with_user(self.accountant).remove_move_reconcile()
        self.assertFalse(payable.matched_debit_ids)

    def test_open_till_stays_protected(self):
        payable = self._reconcile_bill()
        config = self.env["pos.config"].create({"name": "Open till"})
        session = self.env["pos.session"].create({"config_id": config.id})
        session.state = "opened"
        self.env["pos.order"].create(
            {
                "session_id": session.id,
                "account_move": self.bill.id,
                "amount_total": 0,
                "amount_tax": 0,
                "amount_paid": 0,
                "amount_return": 0,
            }
        )
        with self.assertRaises(ValidationError):
            payable.with_user(self.accountant).remove_move_reconcile()
        with self.assertRaises(UserError):
            self.bill.with_user(self.accountant).button_draft()
