from odoo import fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = "res.config.settings"

    overdue_hold_enabled = fields.Boolean(
        related="company_id.overdue_hold_enabled", readonly=False
    )
    overdue_hold_grace_days = fields.Integer(
        related="company_id.overdue_hold_grace_days", readonly=False
    )
