"""Frappe tests for the custom Payment Entry override."""

from unittest.mock import patch

import erpnext
import frappe
from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
from frappe.tests import IntegrationTestCase

from optima_payment.tests.utils import (
    get_or_create_account,
    get_or_create_customer,
    get_or_create_supplier,
    make_order_advance,
    make_payment_entry,
    make_reference_purchase_order,
    make_reference_sales_order,
)
from optima_payment.override.doctype_class.payment_entry import CustomPaymentEntry


class TestCustomPaymentEntry(IntegrationTestCase):
    def tearDown(self):
        frappe.db.rollback()

    def test_new_payment_entry_uses_custom_override(self):
        self.assertIsInstance(frappe.new_doc("Payment Entry"), CustomPaymentEntry)

    def test_multi_expense_pay_skips_party_side_account_mandatory_fields(self):
        pe = make_payment_entry(multi_expense=1)
        pe.set_missing_values()

        missing = {field for field, _message in pe._get_missing_mandatory_fields()}

        self.assertNotIn("paid_to", missing)
        self.assertNotIn("paid_to_account_currency", missing)
        self.assertEqual(pe.paid_to_account_currency, pe.paid_from_account_currency)

    def test_normal_pay_still_requires_party_side_account_fields(self):
        pe = make_payment_entry(multi_expense=0)

        missing = {field for field, _message in pe._get_missing_mandatory_fields()}

        self.assertIn("paid_to", missing)
        self.assertIn("paid_to_account_currency", missing)

    def test_multi_expense_validate_mandatory_keeps_exchange_rate_checks(self):
        pe = make_payment_entry(multi_expense=1)
        pe.target_exchange_rate = None

        pe.set_missing_values()

        with self.assertRaises(frappe.ValidationError) as exc:
            pe.validate_mandatory()

        self.assertIn("Target Exchange Rate", str(exc.exception))

    def test_on_submit_allows_difference_amount_for_multi_expense(self):
        pe = make_payment_entry(multi_expense=1)
        pe.difference_amount = 25

        with (
            patch.object(CustomPaymentEntry, "update_payment_requests", autospec=True) as update_requests,
            patch.object(CustomPaymentEntry, "update_payment_schedule", autospec=True) as update_schedule,
            patch.object(CustomPaymentEntry, "make_gl_entries", autospec=True) as make_gl_entries,
            patch.object(
                CustomPaymentEntry, "update_outstanding_amounts", autospec=True
            ) as update_outstanding,
            patch.object(CustomPaymentEntry, "set_status", autospec=True) as set_status,
        ):
            pe.on_submit()

        update_requests.assert_called_once_with(pe)
        update_schedule.assert_called_once_with(pe)
        make_gl_entries.assert_called_once_with(pe)
        update_outstanding.assert_called_once_with(pe)
        set_status.assert_called_once_with(pe)

    def test_on_submit_keeps_difference_amount_check_for_normal_entries(self):
        pe = make_payment_entry(multi_expense=0)
        pe.difference_amount = 25

        with self.assertRaises(frappe.ValidationError) as exc:
            pe.on_submit()

        self.assertIn("Difference Amount must be zero", str(exc.exception))


class TestOrderAdvance(IntegrationTestCase):
    def setUp(self):
        self.company = erpnext.get_default_company()

    def tearDown(self):
        frappe.db.rollback()
        frappe.clear_cache()

    def test_supplier_advance_updates_purchase_order(self):
        """Does a purchase order know what was paid in advance, until the payment is cancelled?"""
        order = make_reference_purchase_order(self.company, get_or_create_supplier())
        self.assert_advance_follows_payment("Purchase Order", order)

    def test_customer_advance_updates_sales_order(self):
        """Does a sales order know what was received in advance, until the payment is cancelled?"""
        order = make_reference_sales_order(self.company, get_or_create_customer())
        self.assert_advance_follows_payment("Sales Order", order)

    def test_invoice_matched_to_separate_account_advance_is_settled_once(self):
        """When an advance kept in its own account is matched to an invoice, is the invoice paid only once?"""
        pe = make_payment_entry(company=self.company)
        currency = erpnext.get_company_currency(self.company)
        account = get_or_create_account("Optima Test Advances Paid", self.company, "Asset", "Payable")
        pe.update(
            {
                "name": "TEST-ADVANCE",
                "party_type": "Supplier",
                "party": "Test Supplier",
                "paid_to": account,
                "paid_from_account_currency": currency,
                "paid_to_account_currency": currency,
                "book_advance_payments_in_separate_party_account": 1,
            }
        )
        pe.append(
            "references",
            {
                "reference_doctype": "Purchase Invoice",
                "reference_name": "TEST-INVOICE",
                "allocated_amount": 100,
                "exchange_rate": 1,
                "account": account,
                "reconcile_effect_on": pe.posting_date,
                "advance_voucher_type": "Purchase Order",
                "advance_voucher_no": "TEST-ORDER",
            },
        )
        pe.setup_party_account_field()
        pe.set_transaction_currency_and_rate()

        rows = []
        pe.add_party_gl_entries(rows)
        pe.add_advance_gl_entries(rows, None)

        settled = sum(row.debit - row.credit for row in rows if row.against_voucher == "TEST-INVOICE")
        self.assertEqual(settled, 100)
        self.assertEqual(rows[0].advance_voucher_no, "TEST-ORDER")

    def assert_advance_follows_payment(self, doctype, name):
        total = get_payment_entry(doctype, name).paid_amount
        payment = make_order_advance(doctype, name, amount=40)

        self.assertEqual(frappe.db.get_value(doctype, name, "advance_paid"), 40)
        self.assertEqual(get_payment_entry(doctype, name).paid_amount, total - 40)

        payment.cancel()
        self.assertEqual(frappe.db.get_value(doctype, name, "advance_paid"), 0)
