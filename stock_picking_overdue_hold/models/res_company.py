from datetime import timedelta

from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"
    _sql_constraints = [
        (
            "overdue_hold_grace_days_not_negative",
            "CHECK(overdue_hold_grace_days >= 0)",
            "The grace days cannot be negative.",
        ),
    ]

    overdue_hold_enabled = fields.Boolean(string="Hold Deliveries of Overdue Customers")
    overdue_hold_grace_days = fields.Integer(
        string="Grace Days",
        default=0,
        help="Days after the due date before an unpaid invoice holds the deliveries.",
    )

    def _get_overdue_receivable_domain(self, partners):
        """Journal items that count as overdue debt of ``partners`` in this company.

        It works on journal items instead of invoices, so an invoice paid in
        installments only counts for the installments that are already overdue.
        """
        self.ensure_one()
        last_accepted_date = fields.Date.context_today(self) - timedelta(
            days=self.overdue_hold_grace_days
        )
        return [
            ("company_id", "=", self.id),
            # Odoo always writes the commercial partner on the journal items.
            ("partner_id", "in", partners.ids),
            ("parent_state", "=", "posted"),
            ("move_id.move_type", "=", "out_invoice"),
            # In Odoo 18 with the Accounting app, a payment without an outstanding
            # account has no journal entry. The invoice is in payment, but its
            # residual does not change until the bank statement is reconciled.
            ("move_id.payment_state", "in", ("not_paid", "partial")),
            ("account_id.account_type", "=", "asset_receivable"),
            ("amount_residual", ">", 0),
            ("date_maturity", "<", last_accepted_date),
        ]

    def _get_overdue_receivables(self, partners):
        """Return ``{partner: (invoice count, amount due, oldest due date)}``.

        Partners without overdue debt are not in the result. The amount is in the
        currency of the company.
        """
        self.ensure_one()
        # Warehouse users cannot read journal items. The domain is limited to this
        # company, and only the totals leave this method.
        groups = (
            self.env["account.move.line"]
            .sudo()
            ._read_group(
                self._get_overdue_receivable_domain(partners),
                groupby=["partner_id"],
                aggregates=[
                    "move_id:count_distinct",
                    "amount_residual:sum",
                    "date_maturity:min",
                ],
            )
        )
        return {
            partner: (count, amount, oldest_date)
            for partner, count, amount, oldest_date in groups
        }
