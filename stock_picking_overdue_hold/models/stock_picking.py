from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import format_date


class StockPicking(models.Model):
    _inherit = "stock.picking"

    overdue_release_ids = fields.One2many(
        "stock.picking.overdue.release",
        "picking_id",
        string="Overdue Releases",
        readonly=True,
    )
    overdue_hold_message = fields.Text(
        string="Overdue Hold",
        compute="_compute_overdue_hold_message",
        help="Why this delivery cannot be validated. Empty when it is not on hold.",
    )

    @api.depends(
        "state",
        "company_id",
        "partner_id",
        "picking_type_id",
        "location_dest_id",
        "overdue_release_ids",
    )
    @api.depends_context("lang")
    def _compute_overdue_hold_message(self):
        messages = self._get_overdue_hold_messages()
        for picking in self:
            picking.overdue_hold_message = messages.get(picking, False)

    def _pre_action_done_hook(self):
        # Odoo calls this hook before validating from any screen, and before it asks
        # about backorders.
        self._check_overdue_hold()
        return super()._pre_action_done_hook()

    def _is_customer_delivery(self):
        """Tell customer deliveries from the other pickings.

        The operation type is not enough: a return to a supplier can also be an
        outgoing picking, but it does not go to a customer location.
        """
        self.ensure_one()
        return (
            self.picking_type_id.code == "outgoing"
            and self.location_dest_id.usage == "customer"
        )

    def _get_overdue_debt_messages(self):
        """Return ``{picking: message}`` for the deliveries of overdue customers.

        It does not look at the releases, and runs one query per company.
        """
        deliveries = self.filtered(
            lambda picking: picking.company_id.overdue_hold_enabled
            and picking.state not in ("done", "cancel")
            and picking.partner_id
            and picking._is_customer_delivery()
        )
        messages = {}
        for company, pickings in deliveries.grouped("company_id").items():
            # ``_origin`` because the form also computes this on unsaved records.
            company = company._origin
            partners = pickings.partner_id.commercial_partner_id._origin
            receivables = company._get_overdue_receivables(partners)
            for picking in pickings:
                partner = picking.partner_id.commercial_partner_id._origin
                if partner in receivables:
                    count, amount, oldest_date = receivables[partner]
                    messages[picking] = self.env._(
                        "%(customer)s. Overdue invoices: %(count)s. "
                        "Amount due: %(amount)s. Overdue since: %(date)s.",
                        customer=partner.display_name,
                        count=count,
                        amount=company.currency_id.format(amount),
                        date=format_date(self.env, oldest_date),
                    )
        return messages

    def _get_overdue_hold_messages(self):
        """Same as the debt messages, without the deliveries already released."""
        return self.filtered(
            lambda picking: not picking.overdue_release_ids
        )._get_overdue_debt_messages()

    def _check_overdue_hold(self):
        messages = self._get_overdue_hold_messages()
        if messages:
            raise UserError(
                self.env._(
                    "Nothing was validated. These deliveries are on hold because the "
                    "customer has overdue invoices:\n\n%(deliveries)s\n\n"
                    "A user with permission can release each one with a reason.",
                    deliveries="\n".join(
                        f"{picking.name}: {message}"
                        for picking, message in messages.items()
                    ),
                )
            )
