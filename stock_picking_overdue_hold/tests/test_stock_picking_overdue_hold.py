from datetime import timedelta
from unittest.mock import patch

from psycopg2 import IntegrityError

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import Form, new_test_user, tagged
from odoo.tools import format_date, mute_logger

from odoo.addons.account.tests.common import AccountTestInvoicingCommon

RELEASE_GROUP = "stock_picking_overdue_hold.stock_picking_overdue_hold_group_release"


@tagged("post_install", "-at_install")
class TestStockPickingOverdueHold(AccountTestInvoicingCommon):
    @classmethod
    def get_default_groups(cls):
        groups = super().get_default_groups()
        return groups | cls.env.ref("stock.group_stock_manager")

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.company_data["company"]
        cls.company.overdue_hold_enabled = True
        cls.today = fields.Date.context_today(cls.company)
        cls.customer = cls.env["res.partner"].create(
            {"name": "Overdue customer", "is_company": True}
        )
        cls.delivery_address = cls.env["res.partner"].create(
            {
                "name": "Customer warehouse",
                "type": "delivery",
                "parent_id": cls.customer.id,
            }
        )
        cls.other_customer = cls.env["res.partner"].create({"name": "Good customer"})
        cls.customer_location = cls.env.ref("stock.stock_location_customers")
        cls.supplier_location = cls.env.ref("stock.stock_location_suppliers")
        cls.warehouse = cls._get_warehouse(cls.company)
        cls.warehouse_user = new_test_user(
            cls.env,
            login="overdue_warehouse",
            groups="stock.group_stock_user",
            company_id=cls.company.id,
        )
        cls.release_user = new_test_user(
            cls.env,
            login="overdue_release",
            groups=RELEASE_GROUP,
            company_id=cls.company.id,
        )

    # Helpers

    @classmethod
    def _get_warehouse(cls, company):
        return cls.env["stock.warehouse"].search(
            [("company_id", "=", company.id)], limit=1
        )

    @classmethod
    def _create_customer_invoice(
        cls, days_overdue=10, amount=100, partner=None, company=None, post=True, **vals
    ):
        """Create an invoice due ``days_overdue`` days ago, without taxes.

        With a payment term, the due dates are counted from that day instead.
        """
        due_date = cls.today - timedelta(days=days_overdue)
        if "invoice_payment_term_id" not in vals:
            vals["invoice_date_due"] = due_date
        move = (
            cls.env["account.move"]
            .with_company(company or cls.company)
            .create(
                {
                    "move_type": "out_invoice",
                    "partner_id": (partner or cls.customer).id,
                    "invoice_date": min(due_date, cls.today),
                    "invoice_line_ids": [
                        Command.create(
                            {
                                "name": "Test line",
                                "price_unit": amount,
                                "tax_ids": [Command.clear()],
                            }
                        )
                    ],
                    **vals,
                }
            )
        )
        if post:
            move.action_post()
        return move

    @classmethod
    def _create_picking(
        cls, picking_type=None, source=None, destination=None, partner=None
    ):
        """Create a picking ready to validate; a customer delivery by default."""
        picking_type = picking_type or cls.warehouse.out_type_id
        source = source or picking_type.default_location_src_id
        destination = destination or cls.customer_location
        picking = cls.env["stock.picking"].create(
            {
                "partner_id": (partner or cls.delivery_address).id,
                "company_id": picking_type.company_id.id,
                "picking_type_id": picking_type.id,
                "location_id": source.id,
                "location_dest_id": destination.id,
                "move_ids": [
                    Command.create(
                        {
                            "name": cls.product.name,
                            "company_id": picking_type.company_id.id,
                            "product_id": cls.product.id,
                            "product_uom_qty": 2,
                            "location_id": source.id,
                            "location_dest_id": destination.id,
                        }
                    )
                ],
            }
        )
        picking.action_confirm()
        picking.move_ids.quantity = 2
        return picking

    def _release(self, picking, reason="Payment proof received", user=None):
        return (
            self.env["stock.picking.overdue.release"]
            .with_user(user or self.release_user)
            .create({"picking_id": picking.id, "reason": reason})
        )

    def _validate(self, pickings):
        return pickings.with_user(self.warehouse_user).button_validate()

    def assertOnHold(self, pickings):
        with self.assertRaisesRegex(UserError, "on hold") as capture:
            self._validate(pickings)
        self.assertNotIn("done", pickings.mapped("state"))
        return str(capture.exception)

    def assertDelivered(self, pickings):
        self.assertIs(self._validate(pickings), True)
        self.assertEqual(set(pickings.mapped("state")), {"done"})

    # What counts as overdue

    def test_overdue_invoices_hold_the_delivery(self):
        self._create_customer_invoice(days_overdue=10, amount=100)
        self._create_customer_invoice(days_overdue=30, amount=50)
        picking = self._create_picking()
        message = self.assertOnHold(picking)
        self.assertIn(picking.name, message)
        self.assertIn(self.customer.display_name, message)
        self.assertIn("Overdue invoices: 2.", message)
        self.assertIn(self.company.currency_id.format(150), message)
        self.assertIn(
            format_date(self.env, self.today - timedelta(days=30)),
            message,
        )

    def test_customer_without_debt(self):
        self._create_customer_invoice()
        self.assertDelivered(self._create_picking(partner=self.other_customer))

    def test_invoice_to_another_contact_of_the_customer(self):
        billing_address = self.env["res.partner"].create(
            {
                "name": "Customer accounting",
                "type": "invoice",
                "parent_id": self.customer.id,
            }
        )
        self._create_customer_invoice(partner=billing_address)
        self.assertOnHold(self._create_picking(partner=self.delivery_address))

    def test_documents_that_do_not_count(self):
        self._create_customer_invoice(days_overdue=0)
        self._create_customer_invoice(days_overdue=-15)
        self._create_customer_invoice(post=False)
        self._create_customer_invoice().button_cancel()
        self._create_customer_invoice(move_type="out_refund")
        self._create_customer_invoice(move_type="in_invoice")
        self.assertDelivered(self._create_picking())

    def test_paid_invoice(self):
        invoice = self._create_customer_invoice()
        self._register_payment(invoice)
        self.assertEqual(invoice.amount_residual, 0)
        self.assertDelivered(self._create_picking())

    def test_payment_without_journal_entry(self):
        """The invoice is in payment, but its residual does not change.

        Odoo 18 only does it when the Accounting app is installed. That app is not in
        Odoo Community, so the test replaces the method that tells them apart, as
        the tests of Odoo do.
        """
        self.inbound_payment_method_line.payment_account_id = False
        invoice = self._create_customer_invoice()
        with patch.object(
            self.env.registry["account.move"],
            "_get_invoice_in_payment_state",
            lambda move: "in_payment",
        ):
            payment = self._register_payment(invoice)
            self.assertFalse(payment.move_id)
            self.assertEqual(invoice.payment_state, "in_payment")
            self.assertEqual(invoice.amount_residual, 100)
            self.assertDelivered(self._create_picking())

    def test_partial_payment(self):
        invoice = self._create_customer_invoice(amount=100)
        self._register_payment(invoice, amount=30)
        message = self.assertOnHold(self._create_picking())
        self.assertIn(self.company.currency_id.format(70), message)

    def test_installments(self):
        """Only the installments already overdue are in the amount."""
        payment_term = self.env["account.payment.term"].create(
            {
                "name": "40% now, 60% in 60 days",
                "line_ids": [
                    Command.create(
                        {"value": "percent", "value_amount": 40, "nb_days": 0}
                    ),
                    Command.create(
                        {"value": "percent", "value_amount": 60, "nb_days": 60}
                    ),
                ],
            }
        )
        invoice = self._create_customer_invoice(
            days_overdue=10,
            amount=100,
            invoice_payment_term_id=payment_term.id,
        )
        self.assertGreater(invoice.invoice_date_due, self.today)
        message = self.assertOnHold(self._create_picking())
        self.assertIn("Overdue invoices: 1.", message)
        self.assertIn(self.company.currency_id.format(40), message)

    def test_foreign_currency_invoice(self):
        """The amount is in the currency of the company."""
        currency = self.setup_other_currency("EUR", rates=[("1900-01-01", 2.0)])
        self._create_customer_invoice(amount=100, currency_id=currency.id)
        message = self.assertOnHold(self._create_picking())
        self.assertIn(self.company.currency_id.format(50), message)

    # Settings

    def test_grace_days(self):
        self.company.overdue_hold_grace_days = 5
        self._create_customer_invoice(days_overdue=5)
        self.assertDelivered(self._create_picking())
        self._create_customer_invoice(days_overdue=6)
        self.assertOnHold(self._create_picking())

    def test_disabled(self):
        self.company.overdue_hold_enabled = False
        self._create_customer_invoice()
        self.assertDelivered(self._create_picking())

    def test_settings_are_saved_on_the_company(self):
        settings = self.env["res.config.settings"].create(
            {"overdue_hold_enabled": False, "overdue_hold_grace_days": 8}
        )
        settings.execute()
        self.assertFalse(self.company.overdue_hold_enabled)
        self.assertEqual(self.company.overdue_hold_grace_days, 8)

    def test_negative_grace_days(self):
        with self.assertRaises(IntegrityError), mute_logger("odoo.sql_db"):
            self.company.overdue_hold_grace_days = -1
            self.company.flush_recordset()

    def test_two_companies(self):
        """Each company looks at its own invoices, settings and currency."""
        currency = self.setup_other_currency("EUR", rates=[("1900-01-01", 2.0)])
        company_2 = self.setup_other_company(currency_id=currency.id)["company"]
        company_2.write({"overdue_hold_enabled": True, "overdue_hold_grace_days": 20})
        self.warehouse_user.company_ids = [Command.link(company_2.id)]
        out_type_2 = self._get_warehouse(company_2).out_type_id
        picking_1 = self._create_picking()
        picking_2 = self._create_picking(picking_type=out_type_2)
        self.assertEqual(picking_2.company_id, company_2)

        self._create_customer_invoice(days_overdue=15, company=company_2)
        self.assertFalse(picking_1.overdue_hold_message)
        self.assertFalse(picking_2.overdue_hold_message)

        self._create_customer_invoice(days_overdue=25, amount=80, company=company_2)
        pickings = picking_1 | picking_2
        pickings.invalidate_recordset(["overdue_hold_message"])
        self.assertFalse(picking_1.overdue_hold_message)
        self.assertIn(currency.format(80), picking_2.overdue_hold_message)
        self.assertOnHold(picking_2)
        self.assertDelivered(picking_1)

    # Which pickings are held

    def test_customer_return(self):
        delivery = self._create_picking()
        self.assertDelivered(delivery)
        self._create_customer_invoice()
        wizard = (
            self.env["stock.return.picking"]
            .with_context(active_id=delivery.id, active_model="stock.picking")
            .create({})
        )
        action = wizard.action_create_returns_all()
        customer_return = self.env["stock.picking"].browse(action["res_id"])
        self.assertDelivered(customer_return)

    def test_return_to_supplier(self):
        """It is an outgoing picking, but the goods do not go to a customer."""
        self._create_customer_invoice()
        picking = self._create_picking(
            destination=self.supplier_location, partner=self.customer
        )
        self.assertEqual(picking.picking_type_code, "outgoing")
        self.assertDelivered(picking)

    def test_receipt_and_internal_transfer(self):
        self._create_customer_invoice()
        stock_location = self.warehouse.lot_stock_id
        receipt = self._create_picking(
            picking_type=self.warehouse.in_type_id,
            source=self.supplier_location,
            destination=stock_location,
        )
        shelf = self.env["stock.location"].create(
            {"name": "Shelf", "location_id": stock_location.id}
        )
        internal = self._create_picking(
            picking_type=self.warehouse.int_type_id,
            source=stock_location,
            destination=shelf,
        )
        self.assertDelivered(receipt | internal)

    def test_validate_several_deliveries(self):
        """One delivery on hold stops them all, and the message says which one."""
        self._create_customer_invoice()
        held = self._create_picking()
        free = self._create_picking(partner=self.other_customer)
        message = self.assertOnHold(held | free)
        self.assertIn(held.name, message)
        self.assertNotIn(free.name, message)

        self._create_customer_invoice(partner=self.other_customer)
        message = self.assertOnHold(held | free)
        self.assertIn(held.name, message)
        self.assertIn(free.name, message)

        self._release(held)
        self._release(free)
        self.assertDelivered(held | free)

    # Release

    def test_release(self):
        self._create_customer_invoice(amount=100)
        picking = self._create_picking()
        self.assertOnHold(picking)
        with Form(
            self.env["stock.picking.overdue.release"]
            .with_user(self.release_user)
            .with_context(default_picking_id=picking.id)
        ) as release_form:
            self.assertIn("Overdue invoices: 1.", release_form.overdue_hold_message)
            release_form.reason = "Payment proof received"
        release = release_form.record
        self.assertEqual(release.create_uid, self.release_user)
        self.assertTrue(release.create_date)
        self.assertEqual(
            release.action_close_dialog(), {"type": "ir.actions.act_window_close"}
        )

        message = picking.message_ids[0]
        self.assertEqual(message.author_id, self.release_user.partner_id)
        self.assertIn("Payment proof received", message.body)
        self.assertIn("Overdue invoices: 1.", message.body)
        self.assertFalse(picking.overdue_hold_message)
        self.assertDelivered(picking)

    def test_demo_delivery(self):
        picking = self.env.ref(
            "stock_picking_overdue_hold.stock_picking_on_hold", raise_if_not_found=False
        )
        if not picking:
            self.skipTest("The demo data is not installed.")
        self.assertIn("Overdue invoices: 1.", picking.sudo().overdue_hold_message)

    def test_release_only_one_delivery(self):
        self._create_customer_invoice()
        released = self._create_picking()
        other = self._create_picking()
        self._release(released)
        self.assertDelivered(released)
        self.assertOnHold(other)

    def test_release_is_not_inherited_by_the_backorder(self):
        self._create_customer_invoice()
        picking = self._create_picking()
        self._release(picking)
        picking.move_ids.quantity = 1
        action = self._validate(picking)
        self.assertEqual(action["res_model"], "stock.backorder.confirmation")
        Form(
            self.env[action["res_model"]]
            .with_user(self.warehouse_user)
            .with_context(**action["context"])
        ).save().process()
        self.assertEqual(picking.state, "done")
        backorder = picking.backorder_ids
        self.assertEqual(len(backorder), 1)
        backorder.move_ids.quantity = 1
        self.assertOnHold(backorder)

    def test_user_without_permission(self):
        self._create_customer_invoice()
        picking = self._create_picking()
        with self.assertRaises(AccessError):
            self._release(picking, user=self.warehouse_user)
        # The same attempt through the picking, which this user can write.
        with self.assertRaises(AccessError):
            picking.with_user(self.warehouse_user).write(
                {"overdue_release_ids": [Command.create({"reason": "Let me pass"})]}
            )
        self.assertOnHold(picking)

    def test_release_cannot_be_changed(self):
        self._create_customer_invoice()
        release = self._release(self._create_picking())
        with self.assertRaises(AccessError):
            release.reason = "Another reason"
        with self.assertRaises(AccessError):
            release.unlink()

    def test_release_needs_a_reason(self):
        self._create_customer_invoice()
        picking = self._create_picking()
        for reason in ("", "   "):
            with self.subTest(reason=reason), self.assertRaises(ValidationError):
                self._release(picking, reason=reason)
        self.assertOnHold(picking)

    def test_release_needs_a_delivery_on_hold(self):
        with self.assertRaisesRegex(UserError, "nothing to release"):
            self._release(self._create_picking())

    def test_release_twice(self):
        self._create_customer_invoice()
        picking = self._create_picking()
        self._release(picking)
        with self.assertRaises(IntegrityError), mute_logger("odoo.sql_db"):
            self._release(picking)

    # Translation

    def test_message_in_spanish(self):
        self.env["res.lang"]._activate_lang("es_ES")
        self._create_customer_invoice()
        picking = self._create_picking().with_context(lang="es_ES")
        self.assertIn("Facturas vencidas: 1.", picking.overdue_hold_message)
