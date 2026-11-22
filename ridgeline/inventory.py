"""
Ridgeline Inventory API
-----------------------
Endpoint: POST /api/method/ridgeline.inventory.check_inventory

Called by an external system (e.g. a CRM action) to check live stock levels
for a list of SKUs against the quantities committed on a deal or order.

Request body (JSON):
    {
        "items": [
            {"item_code": "A-1000", "committed_qty": 10},
            {"item_code": "B-500",  "committed_qty": 5}
        ]
    }

Response (Frappe wraps return value in "message"):
    {
        "message": [
            {
                "item_code": "A-1000",
                "item_name": "Large Turbine",
                "actual_qty": 2000,
                "committed_qty": 10,
                "shortfall_qty": 0,
                "alternatives": [
                    {
                        "item_code": "A-500",
                        "item_name": "Mid-Range Turbine",
                        "actual_qty": 5000,
                        "is_approved": true
                    }
                ]
            }
        ]
    }
"""

import json
import frappe


@frappe.whitelist(allow_guest=False)
def check_inventory(items=None):
    """
    Returns live stock levels from ERPNext Bin for each requested item,
    the shortfall against committed_qty, and approved substitute items
    where configured.
    """
    if items is None:
        frappe.throw("items is required", frappe.MandatoryError)

    if isinstance(items, str):
        items = json.loads(items)

    if not isinstance(items, list):
        frappe.throw("items must be a list", frappe.ValidationError)

    results = []
    for entry in items:
        item_code = (entry.get("item_code") or "").strip()
        if not item_code:
            continue

        committed_qty = float(entry.get("committed_qty") or 0)
        result = _build_item_result(item_code, committed_qty)
        results.append(result)

    return results


def _build_item_result(item_code, committed_qty=0.0):
    """Fetch actual_qty from Bin, compute shortfall, resolve approved alternatives."""
    actual_qty = _get_actual_qty(item_code)
    item_name = _get_item_name(item_code)
    alternatives = _get_alternatives(item_code)

    return {
        "item_code": item_code,
        "item_name": item_name,
        "actual_qty": actual_qty,
        "committed_qty": committed_qty,
        "shortfall_qty": max(committed_qty - actual_qty, 0.0),
        "alternatives": alternatives,
    }


def _get_actual_qty(item_code):
    """Sum actual_qty across all warehouses from the Bin doctype."""
    result = frappe.db.sql(
        """
        SELECT COALESCE(SUM(actual_qty), 0) AS total_qty
        FROM `tabBin`
        WHERE item_code = %s
        """,
        (item_code,),
        as_dict=True,
    )
    if result:
        return float(result[0].get("total_qty") or 0)
    return 0.0


def _get_item_name(item_code):
    """Fetch the human-readable item name from Item master."""
    name = frappe.db.get_value("Item", item_code, "item_name")
    return name or item_code


def _get_alternatives(item_code):
    """
    Return approved substitute items from ERPNext's Item Alternative doctype
    (two-way alternatives only, matched in both directions).
    Returns an empty list if the doctype is unavailable.
    """
    if not frappe.db.exists("DocType", "Item Alternative"):
        return []

    try:
        rows = frappe.db.get_all(
            "Item Alternative",
            filters={"item_code": item_code, "two_way_alternative": 1},
            fields=["alternative_item_code"],
        )
        # Also check the reverse direction
        rows += frappe.db.get_all(
            "Item Alternative",
            filters={"alternative_item_code": item_code, "two_way_alternative": 1},
            fields=["item_code as alternative_item_code"],
        )

        alternatives = []
        seen = set()
        for row in rows:
            alt_code = (row.get("alternative_item_code") or "").strip()
            if not alt_code or alt_code in seen:
                continue
            seen.add(alt_code)
            alt_qty = _get_actual_qty(alt_code)
            alt_name = _get_item_name(alt_code)
            alternatives.append(
                {
                    "item_code": alt_code,
                    "item_name": alt_name,
                    "actual_qty": alt_qty,
                    "is_approved": True,
                }
            )
        return alternatives

    except Exception:
        frappe.log_error(title="ridgeline: failed to resolve item alternatives")
        return []
