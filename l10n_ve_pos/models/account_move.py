from odoo import fields, models, _
from odoo.exceptions import UserError


class AccountMove(models.Model):
    _inherit = "account.move"

    def button_draft(self):
        """
        Validate if the journal entry is linked to a POS session that is still opened
        """
        pos_session_opened = self.env["pos.session"].search(
            [("state", "=", "opened"), ("company_id", "=", self.env.company.id)]
        )
        for pos_session in pos_session_opened:
            all_related_moves = pos_session._get_related_account_moves()
            if (
                self.id in all_related_moves.mapped(lambda x: x.id)
                and not self.env.company.pos_move_to_draft
            ):
                raise UserError(
                    _("You cannot modify a journal entry linked to a POS session that is still opened")
                )
        return super().button_draft()

class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    pos_order_line_ids = fields.Many2many("pos.order.line")

    def copy_data(self, default=None):
        """An empty POS link must not be written: that alone needs POS rights to duplicate a bill."""
        vals_list = super().copy_data(default)
        for line, vals in zip(self, vals_list):
            if not line.sudo().pos_order_line_ids:
                vals.pop("pos_order_line_ids", None)
        return vals_list
