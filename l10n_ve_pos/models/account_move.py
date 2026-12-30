from odoo import Command, _, fields, models
from odoo.exceptions import UserError


class AccountMove(models.Model):
    _inherit = "account.move"

    def button_draft(self):
        """
        Validate if the journal entry is linked to a POS session that is still opened
        """
        # sudo: this is only a guard, and accountants without POS rights must pass through it.
        pos_session_opened = self.env["pos.session"].sudo().search(
            [("state", "=", "opened"), ("company_id", "=", self.env.company.id)]
        )
        for pos_session in pos_session_opened:
            all_related_moves = pos_session._get_related_account_moves()
            if (
                set(self.ids) & set(all_related_moves.ids)
                and not self.env.company.pos_move_to_draft
            ):
                raise UserError(
                    _("You cannot modify a journal entry linked to a POS session that is still opened")
                )
        return super().button_draft()

class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    # copy_data() below carries it: the generic copy reads it as the user, who may lack POS rights.
    pos_order_line_ids = fields.Many2many("pos.order.line", copy=False)

    def copy_data(self, default=None):
        """Duplicate and Reverse work on a bill without POS rights; POS invoices keep their link."""
        vals_list = super().copy_data(default)
        for line, vals in zip(self, vals_list):
            linked = line.sudo().pos_order_line_ids
            if linked and "pos_order_line_ids" not in (default or {}):
                vals["pos_order_line_ids"] = [Command.set(linked.ids)]
        return vals_list
