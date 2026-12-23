"""Shared test factories for Optima Payment.

Provides reusable, defensive (frappe.db.exists/get_value-guarded) builders for
the fixtures Optima Payment's integration tests need: Payment Entry overrides,
and the full chain required to submit a Bank Guarantee-BG (Optima Payment
Setting, Bank, Account, Cost Center, Project, Customer/Supplier, and a
reference Sales/Purchase Order with its own taxes table pre-populated to dodge
this site's KSA/ZATCA mandatory-field customizations), plus Purchases Bulk Tool
documents with their purchase taxes template, the party Journal Entries
and users the statement of account needs, and the Sales Invoices, payments
and rules the Time Based Overdue Limit needs. Tests import these factories
instead of constructing documents inline.
"""

import frappe
import erpnext
from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
from erpnext.accounts.doctype.sales_invoice.sales_invoice import make_sales_return
from erpnext.accounts.party import get_party_account
from erpnext.controllers.accounts_controller import update_invoice_status
from frappe.utils import add_days, getdate, nowdate

from optima_payment.override.doctype_class.payment_entry import CustomPaymentEntry
from optima_payment.optima_payment.doctype.bank_guarantee_bg.bank_guarantee_bg import BankGuaranteeBG
from optima_payment.optima_payment.doctype.letter_of_credit.letter_of_credit import LetterofCredit
from optima_payment.optima_payment.doctype.purchases_bulk_tool.purchases_bulk_tool import PurchasesBulkTool


# ====================================================================================================
# PAYMENT ENTRY FACTORIES


def get_payment_entry_naming_series() -> str:
    """Return the default naming series used by Payment Entry tests."""
    return frappe.get_meta("Payment Entry").get_field("naming_series").default or "PAY-.FY.-"


def get_payment_entry_account(company: str | None = None) -> str:
    """Pick a bank or cash account that Payment Entry is allowed to use."""
    company = company or erpnext.get_default_company()
    account = frappe.get_list(
        "Account",
        filters={"company": company, "account_type": ("in", ["Bank", "Cash"]), "is_group": 0},
        pluck="name",
        reference_doctype="Payment Entry",
        limit=1,
    )

    if not account:
        frappe.throw(f"No bank or cash account is permitted for Payment Entry in company {company}")

    return account[0]


def make_payment_entry(
    *,
    multi_expense: int = 0,
    company: str | None = None,
    payment_account: str | None = None,
    naming_series: str | None = None,
) -> CustomPaymentEntry:
    """Build a minimal Payment Entry document for override-focused tests."""
    company = company or erpnext.get_default_company()
    payment_account = payment_account or get_payment_entry_account(company)
    naming_series = naming_series or get_payment_entry_naming_series()

    pe = frappe.new_doc("Payment Entry")
    pe.update(
        {
            "naming_series": naming_series,
            "payment_type": "Pay",
            "posting_date": nowdate(),
            "company": company,
            "multi_expense": multi_expense,
            "paid_from": payment_account,
            "paid_amount": 100,
            "received_amount": 100,
            "source_exchange_rate": 1,
            "target_exchange_rate": 1,
            "base_paid_amount": 100,
            "base_received_amount": 100,
        }
    )
    return pe


def make_order_advance(doctype: str, name: str, *, amount: float) -> CustomPaymentEntry:
    """Submit an advance payment against a Purchase Order or Sales Order."""
    pe = get_payment_entry(doctype, name, party_amount=amount)
    account = get_payment_entry_account(pe.company)
    pe.update(
        {
            "paid_from" if pe.payment_type == "Pay" else "paid_to": account,
            "reference_no": frappe.generate_hash(length=10),
            "reference_date": nowdate(),
            # Some sites make Remarks mandatory.
            "custom_remarks": 1,
            "remarks": "Optima test advance",
        }
    )
    pe.insert(ignore_permissions=True)
    pe.submit()
    return pe


# ====================================================================================================
# ACCOUNT TREE / COMPANY FIXTURES
# Shared financial fixtures (account, bank, cost center, project) reused across
# Bank Guarantee-BG and Payment Entry factories below.


def get_or_create_account(
    account_name: str, company: str, root_type: str, account_type: str | None = None
) -> str:
    """Find or create a leaf Account of the given root_type under company's account tree."""
    existing = frappe.db.get_value("Account", {"account_name": account_name, "company": company}, "name")
    if existing:
        return existing

    parent_account = frappe.db.get_value(
        "Account", {"company": company, "root_type": root_type, "is_group": 1}, "name"
    )
    if not parent_account:
        frappe.throw(f"No {root_type} group account found for company {company}")

    account = frappe.get_doc(
        {
            "doctype": "Account",
            "account_name": account_name,
            "parent_account": parent_account,
            "company": company,
            "is_group": 0,
            "account_type": account_type,
        }
    )
    account.insert(ignore_permissions=True)
    return account.name


def get_or_create_bank(bank_name: str = "Optima Test Bank") -> str:
    """Find or create the Bank used by Bank Guarantee-BG tests."""
    if not frappe.db.exists("Bank", bank_name):
        frappe.get_doc({"doctype": "Bank", "bank_name": bank_name}).insert(ignore_permissions=True)
    return bank_name


def ensure_fiscal_year(date: str) -> None:
    """Create the calendar Fiscal Year holding date when the site has none.

    A fresh test site has only the current year, so a voucher dated a month ahead fails in December.
    """
    if frappe.db.exists("Fiscal Year", {"year_start_date": ["<=", date], "year_end_date": [">=", date]}):
        return

    year = getdate(date).year
    frappe.get_doc(
        {
            "doctype": "Fiscal Year",
            "year": str(year),
            "year_start_date": f"{year}-01-01",
            "year_end_date": f"{year}-12-31",
        }
    ).insert(ignore_permissions=True)


def get_or_create_cost_center(company: str) -> str:
    """Return an existing leaf Cost Center for company."""
    cost_center = frappe.db.get_value("Cost Center", {"company": company, "is_group": 0}, "name")
    if not cost_center:
        frappe.throw(f"No cost center found for company {company}")
    return cost_center


def get_or_create_project(company: str, project_name: str = "Optima Test Project") -> str:
    """Find or create a Project for company."""
    name = frappe.db.get_value("Project", {"project_name": project_name, "company": company}, "name")
    if name:
        return name

    project = frappe.get_doc(
        {"doctype": "Project", "project_name": project_name, "company": company}
    )
    project.insert(ignore_permissions=True)
    return project.name


# ====================================================================================================
# PARTY FIXTURES


def get_or_create_customer(customer_name: str = "Optima Test Customer") -> str:
    """Find or create the Customer used as the default Sales Order party in tests."""
    if not frappe.db.exists("Customer", customer_name):
        customer_group = frappe.db.get_value("Customer Group", {"is_group": 0}, "name")
        frappe.get_doc(
            {
                "doctype": "Customer",
                "customer_name": customer_name,
                "customer_group": customer_group,
                # customer_type=Individual dodges KSA site customizations that make
                # registration_type / registration_value / tax_id mandatory for Companies.
                "customer_type": "Individual",
                "tax_category": get_test_tax_category(),
                # Site-specific mandatory custom field; the key is ignored where it doesn't exist.
                "customer_name_in_arabic": customer_name,
            }
        ).insert(ignore_permissions=True)
    return customer_name


def get_test_tax_category() -> str | None:
    """The Tax Category test parties carry, and so the category of every voucher made for them.

    KSA/ZATCA customizations on some sites make tax_category mandatory on Customer and Supplier.
    """
    return frappe.db.get_value("Tax Category", {}, "name")


def get_or_create_supplier(supplier_name: str = "Optima Test Supplier") -> str:
    """Find or create the Supplier used as the default Purchase Order party in tests."""
    if not frappe.db.exists("Supplier", supplier_name):
        # KSA sites make tax_id mandatory for local suppliers; prefer an "external" supplier
        # group when the site defines one, otherwise fall back to any leaf group.
        supplier_group = frappe.db.get_value(
            "Supplier Group", {"supplier_group_name": "موردين خارجيين"}, "name"
        ) or frappe.db.get_value("Supplier Group", {"is_group": 0}, "name")
        tax_category = get_test_tax_category()
        frappe.get_doc(
            {
                "doctype": "Supplier",
                "supplier_name": supplier_name,
                "supplier_group": supplier_group,
                "tax_category": tax_category,
                # Site-specific mandatory custom field; ignored where it doesn't exist.
                "supplier_name_in_arabic": supplier_name,
            }
        ).insert(ignore_permissions=True)
    return supplier_name


# ====================================================================================================
# MODE OF PAYMENT FIXTURE


def get_or_create_mode_of_payment(
    company: str, account: str, mode_name: str = "Optima LC Transfer"
) -> str:
    """Find or create a Mode of Payment whose per-company account maps to ``account``.

    Letter of Credit requires a Mode of Payment (validate_mode_of_payment) and every
    system-generated Payment Entry copies it over, so the mode must have a Mode of
    Payment Account row for this company pointing at a real (Bank/Cash) account.
    """
    if not frappe.db.exists("Mode of Payment", mode_name):
        frappe.get_doc(
            {
                "doctype": "Mode of Payment",
                "mode_of_payment": mode_name,
                "type": "Bank",
                "accounts": [{"company": company, "default_account": account}],
            }
        ).insert(ignore_permissions=True)
        return mode_name

    mop = frappe.get_doc("Mode of Payment", mode_name)
    if not any(row.company == company for row in mop.accounts):
        mop.append("accounts", {"company": company, "default_account": account})
        mop.save(ignore_permissions=True)
    return mode_name


# ====================================================================================================
# ITEM / TAX FIXTURES
# Item.taxes and the order-level taxes table are pre-populated here to dodge this
# site's KSA/ZATCA mandatory-field customizations (see get_item_tax_charge).


SALES_VAT_ACCOUNT = "Optima Test Sales VAT"
SALES_VAT_RATE = 15.0
TEST_ITEM = "Optima Test Item"


def get_or_create_sales_item_tax_template(company: str, title: str = "Optima Test Sales VAT 15%") -> str:
    """An Item Tax Template charging SALES_VAT_RATE on the suite's own VAT account."""
    existing = frappe.db.get_value("Item Tax Template", {"title": title, "company": company}, "name")
    if existing:
        return existing

    account = get_or_create_account(SALES_VAT_ACCOUNT, company, "Liability", account_type="Tax")
    template = frappe.get_doc(
        {
            "doctype": "Item Tax Template",
            "title": title,
            "company": company,
            "taxes": [{"tax_type": account, "tax_rate": SALES_VAT_RATE}],
        }
    )
    template.insert(ignore_permissions=True)
    return template.name


def get_or_create_item(company: str, item_code: str = TEST_ITEM) -> str:
    """Find or create a non-stock Item usable on both Sales and Purchase Orders.

    KSA/ZATCA customizations on some sites make the Item Tax Template table mandatory, so a new
    item carries the suite's own sales template; a fresh site has none of its own to lend.
    """
    if not frappe.db.exists("Item", item_code):
        frappe.get_doc(
            {
                "doctype": "Item",
                "item_code": item_code,
                "item_name": item_code,
                "item_group": frappe.db.get_value("Item Group", {"is_group": 0}, "name"),
                "stock_uom": "Nos",
                "is_stock_item": 0,
                "is_fixed_asset": 0,
                "taxes": [{"item_tax_template": get_or_create_sales_item_tax_template(company)}],
            }
        ).insert(ignore_permissions=True)
    return item_code


def get_item_tax_charge(company: str, item_code: str = TEST_ITEM) -> tuple[str, float]:
    """Return (account_head, tax_rate) of the item's own Item Tax Template for company.

    Used to pre-populate the order's own ``taxes`` table so that ERPNext's
    "Add taxes from item tax template" Accounts Settings option doesn't
    auto-append a Sales/Purchase Taxes and Charges row without a cost_center
    (which this site's customizations make mandatory). Read from the item, not
    the site, so the row is on the account the item's template charges.
    """
    templates = frappe.get_all("Item Tax", {"parent": item_code, "parenttype": "Item"}, pluck="item_tax_template")
    template = frappe.db.get_value("Item Tax Template", {"name": ("in", templates), "company": company}, "name")
    if not template:
        frappe.throw(f"Item {item_code} has no Item Tax Template for company {company}")
    return frappe.db.get_value("Item Tax Template Detail", {"parent": template}, ["tax_type", "tax_rate"])


# ====================================================================================================
# REFERENCE SALES / PURCHASE ORDERS


def get_sales_lines(company: str) -> dict:
    """One item line and the pre-seeded taxes row of a Sales Order or Invoice, on the test cost center."""
    cost_center = get_or_create_cost_center(company)
    item = get_or_create_item(company)
    account_head, tax_rate = get_item_tax_charge(company, item)
    return {
        "items": [{"item_code": item, "qty": 1, "rate": 100, "cost_center": cost_center}],
        "taxes": [
            {
                "charge_type": "On Net Total",
                "account_head": account_head,
                "rate": tax_rate,
                "cost_center": cost_center,
                "description": account_head,
            }
        ],
    }


def make_sales_order(
    *,
    customer: str,
    company: str | None = None,
    do_not_insert: bool = False,
    do_not_submit: bool = False,
    **overrides,
) -> frappe.model.document.Document:
    company = company or erpnext.get_default_company()
    so = frappe.get_doc(
        {
            "doctype": "Sales Order",
            "company": company,
            "customer": customer,
            "cost_center": get_or_create_cost_center(company),
            "delivery_date": nowdate(),
            **get_sales_lines(company),
            **overrides,
        }
    )
    if do_not_insert:
        return so

    so.insert(ignore_permissions=True)
    if not do_not_submit:
        so.submit()
    return so


def make_reference_sales_order(company: str, customer: str) -> str:
    """Create and submit a minimal Sales Order to use as a Bank Guarantee-BG reference."""
    return make_sales_order(customer=customer, company=company).name


def make_reference_purchase_order(company: str, supplier: str) -> str:
    """Create and submit a minimal Purchase Order to use as a Bank Guarantee-BG reference."""
    item = get_or_create_item(company)
    cost_center = get_or_create_cost_center(company)
    account_head, tax_rate = get_item_tax_charge(company, item)
    po = frappe.get_doc(
        {
            "doctype": "Purchase Order",
            "company": company,
            "supplier": supplier,
            "cost_center": cost_center,
            "schedule_date": nowdate(),
            "items": [{"item_code": item, "qty": 1, "rate": 100, "cost_center": cost_center}],
            "taxes": [
                {
                    "charge_type": "On Net Total",
                    "account_head": account_head,
                    "rate": tax_rate,
                    "cost_center": cost_center,
                    "description": account_head,
                }
            ],
        }
    )
    po.insert(ignore_permissions=True)
    po.submit()
    return po.name


# ====================================================================================================
# BANK GUARANTEE-BG FACTORIES


def make_optima_payment_setting(company: str | None = None, **overrides) -> frappe.model.document.Document:
    """Find or create the (unique, per-company) Optima Payment Setting with all
    Bank Guarantee-BG and Letter of Credit accounts populated, so each doctype's
    validate_company_account() passes."""
    company = company or erpnext.get_default_company()

    existing = frappe.db.get_value("Optima Payment Setting", {"company": company}, "name")
    if existing:
        setting = frappe.get_doc("Optima Payment Setting", existing)
        # Backfill any account the persisted setting is missing - a real site may already
        # have an Optima Payment Setting that predates some of these BG/LC account fields.
        missing_account_fields = {
            "bank_guarantee_insurance_account": lambda: get_or_create_account(
                "Optima BG Insurance", company, "Asset"
            ),
            "bank_guarantee_receiving_insurance_account": lambda: get_or_create_account(
                "Optima BG Receiving Insurance", company, "Asset"
            ),
            "bank_guarantee_bank_fees_account": lambda: get_or_create_account(
                "Optima BG Bank Fees", company, "Expense"
            ),
            "bank_guarantee_loss_expense_account": lambda: get_or_create_account(
                "Optima BG Loss Expense", company, "Expense"
            ),
            "lc_insurance_account": lambda: get_or_create_account("Optima LC Insurance", company, "Asset"),
            "lc_receiving_insurance_account": lambda: get_or_create_account(
                "Optima LC Receiving Insurance", company, "Asset"
            ),
            "lc_bank_fees_account": lambda: get_or_create_account("Optima LC Bank Fees", company, "Expense"),
            "lc_loss_expense_account": lambda: get_or_create_account(
                "Optima LC Loss Expense", company, "Expense"
            ),
        }
        dirty = False
        for fieldname, make_value in missing_account_fields.items():
            if not setting.get(fieldname):
                setting.set(fieldname, make_value())
                dirty = True
        if dirty:
            setting.save(ignore_permissions=True)
        return setting

    fields = {
        "company": company,
        "bank_guarantee_insurance_account": get_or_create_account(
            "Optima BG Insurance", company, "Asset"
        ),
        "bank_guarantee_receiving_insurance_account": get_or_create_account(
            "Optima BG Receiving Insurance", company, "Asset"
        ),
        "bank_guarantee_bank_fees_account": get_or_create_account(
            "Optima BG Bank Fees", company, "Expense"
        ),
        "bank_guarantee_loss_expense_account": get_or_create_account(
            "Optima BG Loss Expense", company, "Expense"
        ),
        "lc_insurance_account": get_or_create_account(
            "Optima LC Insurance", company, "Asset"
        ),
        "lc_receiving_insurance_account": get_or_create_account(
            "Optima LC Receiving Insurance", company, "Asset"
        ),
        "lc_bank_fees_account": get_or_create_account(
            "Optima LC Bank Fees", company, "Expense"
        ),
        "lc_loss_expense_account": get_or_create_account(
            "Optima LC Loss Expense", company, "Expense"
        ),
    }
    fields.update(overrides)

    setting = frappe.get_doc({"doctype": "Optima Payment Setting", **fields})
    setting.insert(ignore_permissions=True)
    return setting


def make_bank_guarantee_bg(
    *,
    bg_type: str = "Providing",
    company: str | None = None,
    issue_commission: int = 0,
    do_not_submit: bool = False,
    **overrides,
) -> BankGuaranteeBG:
    """Build a minimally valid Bank Guarantee-BG document for integration tests."""
    company = company or erpnext.get_default_company()
    make_optima_payment_setting(company)
    ensure_fiscal_year(add_days(nowdate(), 30))

    bank = get_or_create_bank()
    account = get_or_create_account("Optima BG Test Account", company, "Asset", account_type="Bank")
    cost_center = get_or_create_cost_center(company)
    project = get_or_create_project(company)

    if bg_type == "Providing":
        customer = get_or_create_customer()
        reference_doctype = "Sales Order"
        reference_docname = make_reference_sales_order(company, customer)
        party_fields = {"customer": customer}
    else:
        supplier = get_or_create_supplier()
        reference_doctype = "Purchase Order"
        reference_docname = make_reference_purchase_order(company, supplier)
        party_fields = {"supplier": supplier}

    fields = {
        "doctype": "Bank Guarantee-BG",
        "bg_type": bg_type,
        "guarantee_type": "Initial",
        "company": company,
        "posting_date": nowdate(),
        "start_date": nowdate(),
        "validity": 30,
        "end_date": add_days(nowdate(), 29),
        "no_of_extended_days": 0,
        "bank": bank,
        "account": account,
        "cost_center": cost_center,
        "project": project,
        "reference_doctype": reference_doctype,
        "reference_docname": reference_docname,
        "net_amount": 1000,
        "tax_amount": 0,
        "amount": 1000,
        "bank_guarantee_percent": 10,
        "bank_guarantee_amount": 100,
        "bank_rate_": 100,
        "bank_amount": 100,
        "name_of_beneficiary": company,
        "bank_guarantee_number": frappe.generate_hash(length=10),
        "issue_commission": issue_commission,
        "issue_commission_amount": 50 if issue_commission else 0,
    }
    fields.update(party_fields)
    fields.update(overrides)

    doc = frappe.get_doc(fields)
    doc.insert(ignore_permissions=True)

    if not do_not_submit:
        doc.submit()

    return doc


# ====================================================================================================
# LETTER OF CREDIT FACTORIES


def make_letter_of_credit(
    *,
    lc_type: str = "Providing",
    company: str | None = None,
    issue_commission: int = 0,
    do_not_submit: bool = False,
    **overrides,
) -> LetterofCredit:
    """Build a minimally valid Letter of Credit document for integration tests."""
    company = company or erpnext.get_default_company()
    make_optima_payment_setting(company)
    ensure_fiscal_year(add_days(nowdate(), 30))

    bank = get_or_create_bank()
    account = get_or_create_account("Optima LC Test Account", company, "Asset", account_type="Bank")
    # Explicit collateral account so the generated Payment Entry uses the primary
    # get_payment_entry_accounts() path (self.lc_account) rather than the
    # settings.lc_insurance_account fallback. Pass lc_account=None to exercise the fallback.
    lc_account = get_or_create_account("Optima LC Collateral Account", company, "Asset", account_type="Bank")
    mode_of_payment = get_or_create_mode_of_payment(company, account)
    cost_center = get_or_create_cost_center(company)
    project = get_or_create_project(company)

    if lc_type == "Providing":
        customer = get_or_create_customer()
        reference_doctype = "Sales Order"
        reference_docname = make_reference_sales_order(company, customer)
        party_fields = {"customer": customer}
    else:
        supplier = get_or_create_supplier()
        reference_doctype = "Purchase Order"
        reference_docname = make_reference_purchase_order(company, supplier)
        party_fields = {"supplier": supplier}

    fields = {
        "doctype": "Letter of Credit",
        "lc_type": lc_type,
        "lc_category": "Sight",
        # lc_status has no JSON default; set_status() only promotes it to Issued/Exists
        # when it starts as "New", so seed it here.
        "lc_status": "New",
        "company": company,
        "posting_date": nowdate(),
        "start_date": nowdate(),
        "validity": 30,
        "end_date": add_days(nowdate(), 29),
        "no_of_extended_days": 0,
        # Seed the extend accumulators to 0 so the in-memory doc matches a DB-loaded one
        # (these Currency columns default to 0.0); lc_extend_action increments them.
        "extended_cash_margin_amount": 0,
        "extended_facility_amount": 0,
        "bank": bank,
        "account": account,
        "lc_account": lc_account,
        "mode_of_payment": mode_of_payment,
        "cost_center": cost_center,
        "project": project,
        "reference_doctype": reference_doctype,
        "reference_docname": reference_docname,
        "net_amount": 1000,
        "tax_amount": 0,
        "amount": 1000,
        "lc_percent": 10,
        "lc_amount": 100,
        "bank_rate_": 100,
        "bank_amount": 100,
        "name_of_beneficiary": company,
        "lc_number": frappe.generate_hash(length=10),
        "issue_commission": issue_commission,
        "issue_commission_amount": 50 if issue_commission else 0,
    }
    fields.update(party_fields)
    fields.update(overrides)

    doc = frappe.get_doc(fields)
    doc.insert(ignore_permissions=True)

    if not do_not_submit:
        doc.submit()

    return doc


# ====================================================================================================
# PURCHASES BULK TOOL FACTORIES
# The suite owns its whole VAT chain: account, item tax template, purchase template and items. A
# voucher's tax then comes from these records alone, never from the site's own templates.

PURCHASE_VAT_ACCOUNT = "Optima Test Purchase VAT"
PURCHASE_VAT_RATE = 15.0


def get_or_create_purchase_item_tax_template(company: str, title: str = "Optima Test Purchase VAT 15%") -> str:
    """An Item Tax Template charging PURCHASE_VAT_RATE on the suite's own VAT account."""
    existing = frappe.db.get_value("Item Tax Template", {"title": title, "company": company}, "name")
    if existing:
        return existing

    account = get_or_create_account(PURCHASE_VAT_ACCOUNT, company, "Asset", account_type="Tax")
    template = frappe.get_doc(
        {
            "doctype": "Item Tax Template",
            "title": title,
            "company": company,
            "taxes": [{"tax_type": account, "tax_rate": PURCHASE_VAT_RATE}],
        }
    )
    template.insert(ignore_permissions=True)
    return template.name


def get_or_create_purchase_item(
    company: str, item_code: str = "Optima Test Purchase Item", is_stock_item: int = 0
) -> str:
    """A purchase Item taxed by the suite's own Item Tax Template.

    ERPNext uses an item's own tax row only when the row's tax category equals the voucher's, which
    comes from the supplier, and otherwise falls back to the item group's templates, which are site
    data. The row carries the test suppliers' tax category so the item's own template applies.
    """
    if not frappe.db.exists("Item", item_code):
        frappe.get_doc(
            {
                "doctype": "Item",
                "item_code": item_code,
                "item_name": item_code,
                "item_group": frappe.db.get_value("Item Group", {"is_group": 0}, "name"),
                "stock_uom": "Nos",
                "is_stock_item": is_stock_item,
                "is_fixed_asset": 0,
                "is_purchase_item": 1,
                "taxes": [
                    {
                        "item_tax_template": get_or_create_purchase_item_tax_template(company),
                        "tax_category": get_test_tax_category(),
                    }
                ],
            }
        ).insert(ignore_permissions=True)
    return item_code


def get_or_create_purchase_taxes_template(company: str, title: str = "Optima Test Purchase VAT") -> str:
    """A Purchase Taxes and Charges Template matching the item tax template: one On Net Total row on
    the same account at the same rate, so the item-wise rate ERPNext applies agrees with it. The row
    carries a cost center, which this site's customizations make mandatory on tax rows, and is
    explicitly exclusive: a site can default included_in_print_rate to 1, and the voucher would then
    read the typed rate as VAT-inclusive.
    """
    existing = frappe.db.get_value(
        "Purchase Taxes and Charges Template", {"title": title, "company": company}, "name"
    )
    if existing:
        return existing

    template = frappe.get_doc(
        {
            "doctype": "Purchase Taxes and Charges Template",
            "title": title,
            "company": company,
            "taxes": [
                {
                    "charge_type": "On Net Total",
                    "account_head": get_or_create_account(
                        PURCHASE_VAT_ACCOUNT, company, "Asset", account_type="Tax"
                    ),
                    "rate": PURCHASE_VAT_RATE,
                    "included_in_print_rate": 0,
                    "cost_center": get_or_create_cost_center(company),
                    "description": PURCHASE_VAT_ACCOUNT,
                }
            ],
        }
    )
    template.insert(ignore_permissions=True)
    return template.name


def get_or_create_warehouse(company: str, warehouse_name: str = "Optima Test Warehouse") -> str:
    """A leaf Warehouse of company, under one of its warehouse groups."""
    existing = frappe.db.get_value("Warehouse", {"warehouse_name": warehouse_name, "company": company}, "name")
    if existing:
        return existing

    warehouse = frappe.get_doc(
        {
            "doctype": "Warehouse",
            "warehouse_name": warehouse_name,
            "company": company,
            "parent_warehouse": frappe.db.get_value("Warehouse", {"company": company, "is_group": 1}, "name"),
        }
    )
    warehouse.insert(ignore_permissions=True)
    return warehouse.name


def set_test_cost_center_default(company: str) -> str:
    """Make a leaf cost center of company the session user's ``cost_center`` default.

    Some sites make cost_center mandatory on Purchase Invoice and its items, and no server code
    fills the header one: ERPNext sets it only in the form. frappe.new_doc and insert fill an empty
    Link field from the user's defaults, so every voucher the tool builds picks this one up. The
    default is cached outside the transaction, so clear the user's cache after the rollback.
    """
    cost_center = get_or_create_cost_center(company)
    frappe.defaults.set_user_default("cost_center", cost_center)
    return cost_center


def make_purchases_bulk_tool(
    *,
    voucher_type: str = "Purchase Invoice",
    rows: list[dict] | None = None,
    company: str | None = None,
    auto_submit: int = 0,
    do_not_submit: bool = False,
    **overrides,
) -> PurchasesBulkTool:
    """Build a Purchases Bulk Tool for integration tests.

    Each dict in ``rows`` becomes one item row and only needs the keys it changes: supplier,
    item, rate, vat and voucher_posting_date default to the fixtures above and today.
    """
    company = company or erpnext.get_default_company()
    row_defaults = {
        "voucher_posting_date": nowdate(),
        "supplier": get_or_create_supplier(),
        "item": get_or_create_purchase_item(company),
        "rate": 100,
        "vat": get_or_create_purchase_taxes_template(company),
    }

    fields = {
        "doctype": "Purchases Bulk Tool",
        "company": company,
        "voucher_type": voucher_type,
        "posting_date": nowdate(),
        "auto_submit": auto_submit,
        "items": [{**row_defaults, **row} for row in rows or [{}]],
    }
    fields.update(overrides)

    doc = frappe.get_doc(fields)
    doc.insert(ignore_permissions=True)

    if not do_not_submit:
        doc.submit()

    return doc


# ====================================================================================================
# PARTY STATEMENT FACTORIES
# A Journal Entry is the shortest voucher that posts to a party: one row on the party's own account,
# balanced by a bank or cash account, which needs no item, tax or cost center rule.


def make_party_journal_entry(
    *,
    party_type: str,
    party: str,
    amount: float,
    posting_date: str,
    company: str | None = None,
    do_not_submit: bool = False,
) -> frappe.model.document.Document:
    """A Journal Entry that debits ``party`` by ``amount``; a negative amount credits it."""
    company = company or erpnext.get_default_company()
    party_debit, party_credit = (amount, 0) if amount > 0 else (0, -amount)
    jv = frappe.get_doc(
        {
            "doctype": "Journal Entry",
            "voucher_type": "Journal Entry",
            "company": company,
            "posting_date": posting_date,
            "accounts": [
                {
                    "account": get_party_account(party_type, party, company),
                    "party_type": party_type,
                    "party": party,
                    "debit_in_account_currency": party_debit,
                    "credit_in_account_currency": party_credit,
                    "cost_center": get_or_create_cost_center(company),
                },
                {
                    "account": get_payment_entry_account(company),
                    "debit_in_account_currency": party_credit,
                    "credit_in_account_currency": party_debit,
                    "cost_center": get_or_create_cost_center(company),
                },
            ],
        }
    )
    jv.insert(ignore_permissions=True)

    if not do_not_submit:
        jv.submit()

    return jv


def get_or_create_user(email: str, roles: list[str]) -> str:
    """A desk User holding exactly ``roles``, for permission tests run under frappe.set_user."""
    if not frappe.db.exists("User", email):
        frappe.get_doc(
            {
                "doctype": "User",
                "email": email,
                "first_name": email.split("@")[0],
                "send_welcome_email": 0,
                "user_type": "System User",
            }
        ).insert(ignore_permissions=True)

    user = frappe.get_doc("User", email)
    user.set("roles", [{"role": role} for role in roles])
    user.save(ignore_permissions=True)
    return email


# ====================================================================================================
# TIME BASED OVERDUE LIMIT FACTORIES


def make_sales_invoice(
    *,
    customer: str,
    company: str | None = None,
    posting_date: str | None = None,
    due_date: str | None = None,
    do_not_insert: bool = False,
    do_not_submit: bool = False,
    **overrides,
) -> frappe.model.document.Document:
    """A one-line Sales Invoice, due on ``posting_date`` unless ``due_date`` says otherwise.

    set_posting_time keeps a past posting date, which validate would otherwise reset to today. The
    header has no cost center: a payment copies it onto balance sheet lines, which some sites refuse.
    """
    company = company or erpnext.get_default_company()
    posting_date = posting_date or nowdate()
    si = frappe.get_doc(
        {
            "doctype": "Sales Invoice",
            "company": company,
            "customer": customer,
            "set_posting_time": 1,
            "posting_date": posting_date,
            "due_date": due_date or posting_date,
            **get_sales_lines(company),
            **overrides,
        }
    )
    if do_not_insert:
        return si

    si.insert(ignore_permissions=True)
    if not do_not_submit:
        si.submit()
    return si


def make_invoice_overdue(invoice: str, days: int) -> None:
    """Move the due date of ``invoice`` and of its payment schedule ``days`` into the past, then run
    ERPNext's daily status job, which marks it Overdue as it would on a live site.

    Only the due dates move, not the posting date, so the invoice stays in the fiscal year even in
    January (CI's is the calendar year). Validate refuses a due date before the posting date, hence
    the direct writes.
    """
    due_date = add_days(nowdate(), -days)
    frappe.db.set_value("Sales Invoice", invoice, "due_date", due_date)
    frappe.db.set_value("Payment Schedule", {"parenttype": "Sales Invoice", "parent": invoice}, "due_date", due_date)
    update_invoice_status()


def make_credit_note(invoice: str) -> frappe.model.document.Document:
    """An unsaved full return of ``invoice``."""
    credit_note = make_sales_return(invoice)
    # Site-specific field, mandatory on returns; ignored where it doesn't exist.
    credit_note.reason_for_issuance = "Optima test return"
    return credit_note


def make_invoice_payment(invoice: str, *, allocate: bool = True) -> frappe.model.document.Document:
    """A submitted Payment Entry receiving the whole outstanding amount of ``invoice``.

    Without ``allocate`` the payment names no invoice, so ``invoice`` stays outstanding while the
    customer owes nothing.
    """
    company = frappe.db.get_value("Sales Invoice", invoice, "company")
    pe = get_payment_entry("Sales Invoice", invoice, bank_account=get_payment_entry_account(company))
    if not allocate:
        pe.set("references", [])
    pe.reference_no = "OPTIMA-TEST"
    pe.reference_date = nowdate()
    # Some sites make remarks mandatory on Payment Entry.
    pe.remarks = "Optima test payment"
    pe.insert(ignore_permissions=True)
    pe.submit()
    return pe


def make_overdue_limit(
    *,
    party: str,
    action: str,
    threshold_days: int = 20,
    applies_to: str = "Customer",
    company: str | None = None,
    exempt_roles: list[str] | None = None,
    enabled: int = 1,
    do_not_insert: bool = False,
) -> frappe.model.document.Document:
    rule = frappe.get_doc(
        {
            "doctype": "Time Based Overdue Limit",
            "enabled": enabled,
            "applies_to": applies_to,
            "party": party,
            "company": company,
            "action": action,
            "threshold_days": threshold_days,
            "exempt_roles": [{"role": role} for role in exempt_roles or []],
        }
    )
    if not do_not_insert:
        rule.insert(ignore_permissions=True)
    return rule
