from markupsafe import Markup

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError


class StockPickingOverdueRelease(models.Model):
    """Permission to validate one delivery of a customer with overdue invoices.

    It is a model and not a few fields on the picking, because every warehouse user
    can write on a picking. Here the access rights decide who can create a release,
    nobody can change or delete it, and ``create_uid`` and ``create_date`` tell who
    did it and when.
    """

    _name = "stock.picking.overdue.release"
    _description = "Overdue Delivery Release"
    _rec_name = "picking_id"
    _order = "id desc"
    _sql_constraints = [
        (
            "picking_unique",
            "UNIQUE(picking_id)",
            "This delivery was already released.",
        ),
    ]

    picking_id = fields.Many2one(
        "stock.picking",
        string="Delivery",
        required=True,
        ondelete="cascade",
    )
    company_id = fields.Many2one(related="picking_id.company_id", store=True)
    overdue_hold_message = fields.Text(related="picking_id.overdue_hold_message")
    reason = fields.Text(required=True)

    @api.constrains("reason")
    def _check_reason(self):
        for release in self:
            if not (release.reason or "").strip():
                raise ValidationError(self.env._("Write the reason for the release."))

    @api.model_create_multi
    def create(self, vals_list):
        releases = super().create(vals_list)
        releases._post_release_messages()
        return releases

    def action_close_dialog(self):
        """The button saves the record; this only closes the dialog."""
        self.ensure_one()
        return {"type": "ir.actions.act_window_close"}

    def _post_release_messages(self):
        """Leave the release in the chatter, with the debt at that moment."""
        messages = self.picking_id._get_overdue_debt_messages()
        for release in self:
            picking = release.picking_id
            if picking not in messages:
                raise UserError(
                    self.env._(
                        "%(delivery)s is not on hold, so there is nothing to release.",
                        delivery=picking.name,
                    )
                )
            picking.message_post(
                body=Markup("%s<br/>%s<br/>%s")
                % (
                    self.env._("Delivery released despite the overdue invoices."),
                    messages[picking],
                    self.env._("Reason: %(reason)s", reason=release.reason),
                )
            )
