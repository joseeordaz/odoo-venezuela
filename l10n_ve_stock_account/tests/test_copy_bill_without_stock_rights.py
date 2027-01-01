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

    def _as_accountant(self, records):
        # Without this the setup's cache answers the reads the user is not allowed to make.
        self.env.invalidate_all()
        return records.with_user(self.accountant)

    def test_unreconcile_with_exchange_difference(self):
        """Odoo reverses the exchange entry with copy(), as the accountant."""
        if "taxpayer_type" in self.env.company._fields:
            # A special taxpayer must type the printed bolivar totals; not what this tests.
            self.env.company.taxpayer_type = "ordinary"
        currency = self.env["res.currency"].create({"name": "TXD", "symbol": "TXD"})
        for date, rate in (("2026-01-15", 0.5), ("2026-02-15", 0.25)):
            self.env["res.currency.rate"].create(
                {
                    "currency_id": currency.id,
                    "company_id": self.env.company.id,
                    "name": date,
                    "rate": rate,
                }
            )
        bill = self.bill.copy({"currency_id": currency.id, "ref": "SUP-FX"})
        bill.invoice_date = "2026-01-15"
        bill.action_post()
        self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=bill.ids
        ).create({"payment_date": "2026-02-15"})._create_payments()
        payable = bill.line_ids.filtered(
            lambda line: line.account_id.account_type == "liability_payable"
        )
        self.assertTrue(payable.matched_debit_ids.exchange_move_id)
        self._as_accountant(payable).remove_move_reconcile()
        self.assertFalse(payable.matched_debit_ids)

    def test_cancel_without_stock_rights(self):
        """Cancelling a bill or a manual payment entry never needs the transfers."""
        bill = self._as_accountant(self.bill)
        bill.button_draft()
        bill.button_cancel()
        self.assertEqual(bill.state, "cancel")

    def test_duplicate_keeps_the_transfer_link(self):
        duplicate = self._as_accountant(self.bill).copy()
        self.assertEqual(duplicate.sudo().transfer_ids, self.picking)

    def test_reverse_and_create_keeps_the_transfer_link(self):
        """That button builds the corrected bill with copy_data() and create(), not copy()."""
        self.accountant.group_ids = [Command.link(self.env.ref("stock.group_stock_user").id)]
        wizard = self._as_accountant(self.env["account.move.reversal"]).with_context(
            active_model="account.move", active_ids=self.bill.ids
        ).create({"journal_id": self.bill.journal_id.id})
        corrected = self.env["account.move"].browse(wizard.modify_moves()["res_id"])
        self.assertEqual(corrected.move_type, "in_invoice")
        self.assertEqual(corrected.sudo().transfer_ids, self.picking)

    def test_reverse_keeps_the_transfer_link(self):
        refund = self._as_accountant(self.bill)._reverse_moves(
            [{"invoice_date": "2026-01-16", "ref": "SUP-COPY-NC"}]
        )
        self.assertEqual(refund.move_type, "in_refund")
        self.assertEqual(refund.sudo().transfer_ids, self.picking)
