# Time Based Overdue Limit — User Guide

A plain-language guide for accountants and implementers to warn about, or stop, new sales to
customers who have left an invoice unpaid too long. For the technical model, see
[reference.md](reference.md).

---

## What it does

You set a rule for a customer, or for a whole customer group: *"once this customer has an invoice
**20 days** past its due date, **warn** the person making a new sale"*, or **block** the sale
instead. The rule is checked on every new **Sales Invoice** and **Sales Order** for that customer.

### Worked example

Today is 02-11-2026. Customer **Al Noor Trading** has one unpaid invoice:

| Invoice | Due date | Outstanding |
|---------|----------|-------------|
| SINV-2026-00041 | 08-10-2026 | 1,150.00 |

It is **25 days** past its due date. Two rules are set for the customer:

| Rule | Action | Threshold Days |
|------|--------|----------------|
| TBOL-00001 | Warn on Save | 20 |
| TBOL-00002 | Block on Save | 30 |

A sales user saves a new Sales Order for Al Noor Trading. 25 days is past TBOL-00001's 20, but not
yet TBOL-00002's 30, so the order **saves** and shows:

> Customer **Al Noor Trading** has Sales Invoice **SINV-2026-00041** overdue by **25** days; it was
> due on 08-10-2026.
> - Rule **TBOL-00001** (Warn on Save) applies from 20 days overdue.

Five days later the invoice is 30 days overdue, and TBOL-00002 **refuses** the save until the
invoice is paid. Only the refusal shows: when a save is refused, the TBOL-00001 warning is not
displayed with it. A user with an exempt role on TBOL-00002 would instead see two messages, one
under the other: the TBOL-00001 warning, then TBOL-00002 with *Your role lets you continue*.

---

## Who can set rules

Only **Accounts Manager** and **System Manager** can create, submit, cancel or delete rules. Sales Users
and Accounts Users can open them but not change them, so nobody can lift a block on their own
customer or add their own role to the exempt list.

---

## Create a rule (step by step)

1. New **Time Based Overdue Limit**.
2. **Applies To**: *Customer* for one customer, or *Customer Group* for every customer in that
   group and in all the groups under it.
3. **Party**: pick the customer or the group.
4. **Company**: the rule only counts invoices of this company and only checks its documents.
   A new rule starts with your default company. **Clear it** to apply the rule in every company.
5. **Action**: see the table below.
6. **Threshold Days**: how many days past its due date the oldest unpaid invoice must be. The
   rule applies **from** that day: with 20, an invoice 20 days overdue already counts.
7. *(Block actions only)* **Exempt Roles**: users with any of these roles get the warning but are
   not blocked.
8. **Save**, then **Submit**. The rule applies only once it is submitted with **Enabled** ticked.

To switch a rule off, **Cancel** it. To change it, cancel it, then **Amend** and submit the new copy.

A customer can have several rules, for example a 20-day warning and a 30-day block. Two
submitted, enabled rules with the same customer or group, company and action are not allowed.

---

## The three actions

Each action does exactly what its name says, and nothing at the other step:

| Action | Saving a draft | Submitting |
|--------|----------------|------------|
| **Warn on Save** | Saves, with a warning | Goes through, with the same warning |
| **Block on Save** | **Refused** | Not checked |
| **Block on Submit** | Not checked | **Refused** |

- **Warn on Save** shows again when you submit, because submitting saves the document once more.
- **Block on Save** does not stop a submit: a draft saved before the customer became overdue can
  still be submitted. To stop submits too, add a **Block on Submit** rule for the same customer.
- **Block on Submit** says nothing at save; the draft saves normally and only the submit is refused.
- A user with an **exempt role** sees the warning instead of the refusal. Exempt roles have no
  effect on **Warn on Save**: everybody sees that warning.
- Exemption is **per rule**. Being exempt from one block rule does not help against another block
  rule that lists different roles, or none.
- The **Administrator** user holds every role, so is exempt from any block rule that lists at least
  one exempt role. A block rule with no exempt roles blocks everyone, Administrator included.

---

## Which rule applies

The most specific rules win, and only those:

1. The customer's **own** rules.
2. If it has none, the rules of **its customer group**.
3. If that group has none, the rules of the **parent group**, then its parent, and so on up the
   tree.

All the rules at that first level apply together. A level counts as soon as it has any rule,
whatever its action: a customer with only its own Warn on Save rule is never blocked by its group's
Block on Save rule. A rule for a different company is ignored and does not hide the rules above it.

```
Al Noor Trading (no rule) → Retail (no rule) → Commercial: Block on Save, 30 days ← applies
                                                 ↓
                                     All Customer Groups: Warn on Save, 10 days   ← ignored
```

---

## How the days are counted

- Only the customer's **Sales Invoices** in the document's **company** that ERPNext shows as
  **Overdue** (or **Overdue and Discounted**, under Invoice Discounting) are counted. Paid
  invoices, drafts and credit notes never are.
- The **oldest** due date among them decides. Newer overdue invoices don't change the count.
- The day count is today minus that due date.
- ERPNext marks invoices Overdue once a day, so an invoice that fell due yesterday can still show
  **Unpaid** for a few hours. If the site's **scheduler** is switched off, invoices stay Unpaid and
  no rule fires.
- On an invoice paid in installments, ERPNext shows **Overdue** as soon as one installment is late,
  but the days are counted from the **last** installment's due date, so the rule waits for that one.

---

## What is never checked

- **Credit notes** (return invoices), so you can always reduce what the customer owes.
- **POS consolidated invoices**, which POS Closing creates. Blocking them would stop the closing.
- Documents created by **Data Import**, a migration or an app install.

---

## Things to know

- **A submitted Sales Order does not let its Sales Invoice through.** The invoice is checked on its
  own when it is made.
- **Cancel and amend.** The amended document is a new save, so it is blocked like any other
  unless you hold an exempt role.
- **With Block on Save, a sales user can't even prepare a draft** for an overdue customer. Choose
  **Block on Submit** if drafts should still be allowed.
- **Only allocated payments count.** A payment or credit note recorded for the customer but not
  allocated to the overdue invoice leaves that invoice unpaid, so the rule still applies, even
  when the customer owes nothing overall. Match it to the invoice with **Payment Reconciliation**.
- **A tiny leftover balance counts.** An invoice with 0.01 outstanding is still unpaid and can
  block. Write such balances off.
- **Background jobs are checked too.** A Sales Invoice made automatically (for example by Auto
  Repeat) for a blocked customer is refused the same way.

---

## Troubleshooting

| Message or symptom | Cause | Fix |
|--------------------|-------|-----|
| *Customer X has Sales Invoice Y overdue by N days … (Block on Save) applies …* when you save | A Block on Save rule applies | Collect and record the payment against invoice Y, or ask a user with an exempt role |
| *… (Block on Submit) applies …* when you submit | A Block on Submit rule applies | As above. The draft stays saved |
| A draft was submitted for an overdue customer | The customer only has a Block on Save rule, and the draft was saved before the rule applied | Add a Block on Submit rule |
| A customer is blocked though they have paid | The payment or credit note is recorded but not allocated to the overdue invoice | Allocate it with **Payment Reconciliation** |
| *Threshold Days must be greater than 0* | Threshold Days is 0 or empty | Enter a number of days above 0 |
| *Enabled rule … already has the same Applies To, Party, Company and Action* | A second rule repeats an enabled one | Cancel the existing rule first, or amend it instead |
| A rule never fires though the invoice is long past due | The invoice still shows **Unpaid**: the site's scheduler is switched off | Ask the administrator to enable the scheduler |
| A rule never fires at all | It is still a draft, is cancelled, or was submitted with **Enabled** unticked | Submit it, or amend it with **Enabled** ticked |
| A rule never fires in one company | It names a different company | Clear **Company**, or set the right one |
