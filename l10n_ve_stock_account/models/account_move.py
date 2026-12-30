from odoo import models, fields, api, _, Command
from odoo.exceptions import UserError, ValidationError

import logging

_logger = logging.getLogger(__name__)

class AccountMove(models.Model):
    _inherit = "account.move"

    guide_number = fields.Char(compute='_compute_guide_number', string="Guide Number", store=True)
    transfer_ids = fields.Many2many(
        "stock.picking",
        string="Transfers",
        groups="stock.group_stock_user",
        # copy() below carries it: the generic copy reads it as the user, who may lack Inventory.
        copy=False,
    )
    picking_ids = fields.Many2many("stock.picking", column1='account_move_id', column2= 'stock_picking_id', relation='pickings_invoice_rel')
    from_picking = fields.Boolean(string="From Picking", default=False)

    

    def copy(self, default=None):
        """Duplicate and Reverse keep the transfer link for users without Inventory rights."""
        new_moves = super().copy(default)
        if "transfer_ids" not in (default or {}):
            for old_move, new_move in zip(self, new_moves):
                new_move.sudo().transfer_ids = old_move.sudo().transfer_ids
        return new_moves

    def copy_data(self, default=None):
        """«Reverse and create invoice» uses copy_data() and create(), not copy()."""
        vals_list = super().copy_data(default)
        if self.env.user.has_group("stock.group_stock_user"):
            for move, vals in zip(self, vals_list):
                if move.transfer_ids and "transfer_ids" not in (default or {}):
                    vals["transfer_ids"] = [Command.set(move.transfer_ids.ids)]
        return vals_list

    @api.depends("picking_ids")
    def _compute_guide_number(self):
        for record in self:
            list_guide_number = [picking.guide_number for picking in record.picking_ids]
            record.guide_number = "/".join(list_guide_number)

    def _get_tax_grouped_lines(self):
        """
        Agrupa las líneas de factura por el conjunto de impuestos que tienen aplicados.
        Retorna un diccionario: { tuple(ids_impuestos): {'base_amount': suma_base, 'taxes': recordset_impuestos} }
        """
        self.ensure_one()
        tax_groups = {}
        for line in self.invoice_line_ids:
            tax_ids = line.tax_ids.ids
            tax_key = tuple(sorted(tax_ids))

            if tax_key not in tax_groups:
                tax_groups[tax_key] = {
                    'base_amount': 0.0,
                    'taxes': line.tax_ids,
                }
            tax_groups[tax_key]['base_amount'] += line.price_subtotal
        return tax_groups
