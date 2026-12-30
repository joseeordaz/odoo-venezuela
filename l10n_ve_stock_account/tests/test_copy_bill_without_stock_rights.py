from odoo import Command
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install", "l10n_ve_stock_account", "copy_bill_without_stock_rights")
class TestCopyBillWithoutStockRights(TransactionCase):
    """Accounting duplicates and reverses a bill without an Inventory group."""

    def setUp(self):
        super().setUp()
        self.accountant = new_test_user(
            self.env, login="copy.accountant", groups="account.group_account_invoice"
        )
        self.assertFalse(self.accountant.has_group("stock.group_stock_user"))
        product = self.env["product.product"].create({"name": "Supplier service"})
        exempt = self.env["account.tax"].create(
            {"name": "Exempt copy test", "amount": 0, "type_tax_use": "purchase"}
        )
        self.bill = self.env["account.move"].create(
            {
                "move_type": "in_invoice",
                "partner_id": self.env["res.partner"].create({"name": "Supplier"}).id,
                "ref": "SUP-COPY",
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
        picking_type = self.env["stock.picking.type"].search(
            [("code", "=", "incoming"), ("company_id", "=", self.env.company.id)], limit=1
        )
        self.picking = self.env["stock.picking"].create(
            {
                "picking_type_id": picking_type.id,
                "location_id": self.env.ref("stock.stock_location_suppliers").id,
                "location_dest_id": picking_type.default_location_dest_id.id,
            }
        )
        self.bill.transfer_ids = self.picking
        self.bill.action_post()

    def test_duplicate_keeps_the_transfer_link(self):
        duplicate = self.bill.with_user(self.accountant).copy()
        self.assertEqual(duplicate.sudo().transfer_ids, self.picking)

    def test_reverse_keeps_the_transfer_link(self):
        refund = self.bill.with_user(self.accountant)._reverse_moves(
            [{"invoice_date": "2026-01-16", "ref": "SUP-COPY-NC"}]
        )
        self.assertEqual(refund.move_type, "in_refund")
        self.assertEqual(refund.sudo().transfer_ids, self.picking)
