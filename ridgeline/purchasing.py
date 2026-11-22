"""
Ridgeline Purchasing API
------------------------
Endpoint: POST /api/method/ridgeline.purchasing.create_draft_po

Called by an external system (e.g. a CRM action) to create a Draft Purchase
Order in ERPNext for all shortfall SKUs on a committed deal / opportunity.

Request body (JSON):
    {
        "opportunity_id": "OPP-0001",
        "transaction_date": "2026-04-21",
        "items": [
            {
                "item_code":     "A-1000",
                "item_name":     "Large Turbine",
                "qty":           8000,
                "schedule_date": "2026-05-31"
            }
        ]
    }

Response (Frappe wraps return value in "message"):
    {
        "message": {
            "name":   "PUR-ORD-2026-00001",
            "status": "Draft"
        }
    }
"""

import json

import frappe
from frappe.utils import today, add_days


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

@frappe.whitelist(allow_guest=False)
def create_draft_po(opportunity_id=None, items=None, transaction_date=None):
    """
    Creates a Draft Purchase Order for the given shortfall items and returns
    the PO name so the calling system can store it on its source record.
    """
    if not items:
        frappe.throw("items is required", frappe.MandatoryError)
    if not opportunity_id:
        frappe.throw("opportunity_id is required", frappe.MandatoryError)

    if isinstance(items, str):
        items = json.loads(items)
    if not isinstance(items, list) or len(items) == 0:
        frappe.throw("items must be a non-empty list", frappe.ValidationError)

    txn_date = transaction_date or today()
    company = _get_default_company()
    supplier = _get_or_create_restock_supplier()
    warehouse = _get_default_warehouse(company)

    po = frappe.new_doc("Purchase Order")
    po.supplier = supplier
    po.company = company
    po.transaction_date = txn_date
    po.schedule_date = _latest_schedule_date(items)
    # Store the external opportunity / deal ID for cross-reference (optional custom field)
    if frappe.db.has_column("Purchase Order", "custom_sf_opportunity_id"):
        po.custom_sf_opportunity_id = opportunity_id

    for item_entry in items:
        item_code = (item_entry.get("item_code") or "").strip()
        if not item_code:
            continue

        qty = float(item_entry.get("qty") or 1)
        schedule_date = item_entry.get("schedule_date") or add_days(today(), 7)
        uom = _get_stock_uom(item_code)
        rate = _get_last_purchase_rate(item_code, supplier, company)

        po.append(
            "items",
            {
                "item_code":     item_code,
                "item_name":     item_entry.get("item_name") or _get_item_name(item_code),
                "qty":           qty,
                "rate":          rate,
                "uom":           uom,
                "schedule_date": schedule_date,
                "warehouse":     warehouse,
            },
        )

    if not po.items:
        frappe.throw("No valid item_code values were supplied", frappe.ValidationError)

    po.insert(ignore_permissions=True)
    # Intentionally NOT submitting — PO stays as Draft for procurement review.

    return {"name": po.name, "status": po.status or "Draft"}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _get_default_company():
    """Return the first active company configured in ERPNext."""
    company = frappe.db.get_single_value("Global Defaults", "default_company")
    if not company:
        companies = frappe.db.get_all("Company", filters={"is_group": 0}, fields=["name"], limit=1)
        if companies:
            company = companies[0]["name"]
    if not company:
        frappe.throw("No company found in ERPNext. Please configure a company first.")
    return company


def _get_or_create_restock_supplier():
    """
    Return the designated restock supplier. The name can be overridden with
    `ridgeline_restock_supplier` in site_config.json; a minimal Supplier record
    is created on first use if it does not exist yet.
    """
    supplier_name = frappe.conf.get("ridgeline_restock_supplier") or "Ridgeline Restock Supplier"
    if frappe.db.exists("Supplier", supplier_name):
        return supplier_name

    supplier = frappe.new_doc("Supplier")
    supplier.supplier_name = supplier_name
    supplier.supplier_group = _get_supplier_group()
    supplier.supplier_type = "Company"
    supplier.insert(ignore_permissions=True)
    return supplier_name


def _get_supplier_group():
    """Return first available supplier group, creating a default if none exists."""
    groups = frappe.db.get_all("Supplier Group", fields=["name"], limit=1)
    if groups:
        return groups[0]["name"]
    # Create a minimal group
    sg = frappe.new_doc("Supplier Group")
    sg.supplier_group_name = "All Supplier Groups"
    sg.insert(ignore_permissions=True)
    return sg.name


def _get_stock_uom(item_code):
    """Get the stock UOM for an item, defaulting to 'Nos' if not found."""
    uom = frappe.db.get_value("Item", item_code, "stock_uom")
    return uom or "Nos"


def _get_item_name(item_code):
    name = frappe.db.get_value("Item", item_code, "item_name")
    return name or item_code


def _get_last_purchase_rate(item_code, supplier, company):
    """
    Look up last purchase rate from Item Price or Purchase Order history.
    Returns 0.0 if no price found — PO can still be created as Draft
    and procurement team sets the price.
    """
    # Try Item Price first (buying price list)
    price = frappe.db.get_value(
        "Item Price",
        {"item_code": item_code, "buying": 1},
        "price_list_rate",
        order_by="valid_from desc",
    )
    if price:
        return float(price)

    # Fall back to last PO rate for this supplier
    last_rate = frappe.db.sql(
        """
        SELECT poi.rate
        FROM `tabPurchase Order Item` poi
        JOIN `tabPurchase Order` po ON po.name = poi.parent
        WHERE poi.item_code = %s
          AND po.supplier = %s
          AND po.company = %s
          AND po.docstatus = 1
        ORDER BY po.transaction_date DESC
        LIMIT 1
        """,
        (item_code, supplier, company),
    )
    if last_rate:
        return float(last_rate[0][0] or 0)

    return 0.0


def _get_default_warehouse(company):
    """Return the default buying warehouse for the company."""
    warehouse = frappe.db.get_value(
        "Warehouse",
        {"company": company, "is_group": 0},
        "name",
        order_by="creation asc",
    )
    return warehouse or ""


def _latest_schedule_date(items):
    """
    Determine the PO-level schedule_date from the latest item-level date.
    Falls back to 7 days from today.
    """
    dates = []
    for item in items:
        d = item.get("schedule_date")
        if d:
            dates.append(str(d))
    if dates:
        return max(dates)
    return add_days(today(), 7)
