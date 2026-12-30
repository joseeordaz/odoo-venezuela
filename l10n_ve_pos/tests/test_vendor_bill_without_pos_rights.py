from odoo import Command
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install", "l10n_ve_pos", "vendor_bill_without_pos_rights")
class TestVendorBillWithoutPosRights(TransactionCase):
    """An accountant with no POS access resets a vendor bill to draft."""

    def test_reset_to_draft(self):
        accountant = new_test_user(
            self.env, login="bill.accountant", groups="account.group_account_manager"
        )
        self.assertFalse(accountant.has_group("point_of_sale.group_pos_user"))
        product = self.env["product.product"].create({"name": "Supplier service"})
        exempt = self.env["account.tax"].create(
            {"name": "Exempt test", "amount": 0, "type_tax_use": "purchase"}
        )
        bill = self.env["account.move"].create(
            {
                "move_type": "in_invoice",
                "partner_id": self.env["res.partner"].create({"name": "Supplier"}).id,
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
        bill.action_post()

        bill.with_user(accountant).button_draft()
        self.assertEqual(bill.state, "draft")
