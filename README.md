# Ridgeline

**A small, API-only [Frappe](https://frappe.io) app that gives external systems a clean REST interface for two ERPNext jobs:**

1. **Check stock**: live on-hand quantity for a list of SKUs, the shortfall against what's been committed, and approved substitute items.
2. **Raise a draft purchase order**: one Draft PO covering every short SKU, ready for procurement to review.

## Why it exists

Sales teams often commit to deals in a CRM without knowing whether the warehouse can fill them. Ridgeline connects the two systems: when a deal reaches a committed stage, the CRM (Salesforce, HubSpot, or any custom workflow) calls Ridgeline to see whether the line items are in stock. If they aren't, it can show the substitute items and create a restock PO in ERPNext. The PO is never submitted automatically. Procurement still approves it.

```mermaid
sequenceDiagram
    participant CRM as CRM / agent (stockout alert)
    participant R as ERPNext + Ridgeline
    CRM->>R: check_inventory(items, committed_qty)
    R-->>CRM: on-hand qty, shortfall, approved substitutes
    CRM->>R: create_draft_po(opportunity_id, shortfall items)
    R-->>CRM: Purchase Order name (Draft)
```

Ridgeline adds no DocTypes and no fixtures, so installing it doesn't change your schema.

## Endpoints

| Endpoint | Purpose |
|---|---|
| `POST /api/method/ridgeline.inventory.check_inventory` | Stock on hand, shortfall, and approved substitutes for a list of SKUs |
| `POST /api/method/ridgeline.purchasing.create_draft_po` | Create a Draft Purchase Order for shortfall SKUs |

Both endpoints need an authenticated user (OAuth bearer token or API key/secret). Guest access is disabled.

---

## Installation

**Prerequisites:** a Frappe bench with ERPNext (v14+) installed, and Python 3.10+.

```bash
cd /path/to/your/bench
bench get-app https://github.com/sinisterace/ridgeline
bench --site <your-site> install-app ridgeline
bench restart
```

On **Frappe Cloud**, add this repo as a custom app from your bench dashboard (Apps → Add App → GitHub), then install it on your site.

### Optional configuration

| Setting | Where | Default | Effect |
|---|---|---|---|
| `ridgeline_restock_supplier` | `site_config.json` | `Ridgeline Restock Supplier` | Supplier used on generated POs (created automatically if missing) |
| `custom_sf_opportunity_id` | Custom Field on **Purchase Order** | *(not set)* | If this field exists, the caller's opportunity/deal ID is written to it |

```bash
bench --site <your-site> set-config ridgeline_restock_supplier "Acme Wholesale"
```

---

## Quick test

```bash
# API key auth (User → API Access → Generate Keys)
curl -s -X POST "https://<your-site>/api/method/ridgeline.inventory.check_inventory" \
  -H "Authorization: token <api_key>:<api_secret>" \
  -H "Content-Type: application/json" \
  -d '{"items": [{"item_code": "A-1000", "committed_qty": 10}]}'
```

For OAuth, swap the header for `Authorization: Bearer <access_token>`.

---

## API reference

### `ridgeline.inventory.check_inventory`

**Request**
```json
{
  "items": [
    { "item_code": "A-1000", "committed_qty": 2500 },
    { "item_code": "B-500",  "committed_qty": 5 }
  ]
}
```

**Response** (Frappe wraps return values in `message`)
```json
{
  "message": [
    {
      "item_code": "A-1000",
      "item_name": "Large Turbine",
      "actual_qty": 2000.0,
      "committed_qty": 2500.0,
      "shortfall_qty": 500.0,
      "alternatives": [
        {
          "item_code": "A-500",
          "item_name": "Mid-Range Turbine",
          "actual_qty": 5000.0,
          "is_approved": true
        }
      ]
    }
  ]
}
```

- `actual_qty` is summed across all warehouses from the `Bin` doctype (`0.0` if the item has no stock transactions).
- `shortfall_qty` is `max(committed_qty - actual_qty, 0)`.
- `alternatives` come from ERPNext's **Item Alternative** doctype and are matched in both directions. Only records marked *Two Way Alternative* are included.

### `ridgeline.purchasing.create_draft_po`

**Request**
```json
{
  "opportunity_id": "OPP-0001",
  "transaction_date": "2026-04-21",
  "items": [
    {
      "item_code": "A-1000",
      "item_name": "Large Turbine",
      "qty": 500,
      "schedule_date": "2026-05-31"
    }
  ]
}
```

**Response**
```json
{
  "message": {
    "name": "PUR-ORD-2026-00001",
    "status": "Draft"
  }
}
```

- The PO is always left in **Draft** (`docstatus = 0`). Nothing gets submitted without a person reviewing it.
- The company is taken from *Global Defaults*, falling back to the first non-group Company.
- The rate comes from the latest buying **Item Price**, then the last submitted PO rate for that supplier, then `0.0`. Procurement can edit it on the draft.
- `transaction_date` defaults to today. Each line's `schedule_date` defaults to today + 7 days.

---

## Setting up item alternatives

1. Go to **Stock → Item Alternative**.
2. Link each SKU that tends to run short to an approved substitute.
3. Tick **Two Way Alternative** so the substitute works in both directions.

## Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| `App ridgeline is not installed` | App fetched but not installed on the site | `bench --site <site> install-app ridgeline` |
| `403 PermissionError` | Token or user lacks access | Use a user with Stock/Purchase roles, or an OAuth scope of `all` |
| `No company found in ERPNext` | Fresh site with no Company | Create a Company (or finish the setup wizard) |
| `actual_qty` is always `0` | Items have no stock ledger entries | Post a Stock Entry or Stock Reconciliation |

## Security note

`create_draft_po` inserts with `ignore_permissions=True`, so that the integration user doesn't need full Purchase Order rights. Give API access only to a dedicated integration user, and keep the generated POs in Draft.

## License

[MIT](LICENSE)
