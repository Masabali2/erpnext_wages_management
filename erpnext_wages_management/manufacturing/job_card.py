import frappe
from frappe import _

from erpnext_wages_management.services.wage_configuration import (
    get_wage_configuration,
)

from erpnext_wages_management.services.wage_calculation import (
    calculate_labour_wage,
)


def get_snapshot_data(doc):
    """Return the business data stored in the wage snapshot."""

    return [
        {
            "wage_type": getattr(row, "wage_type", "Component"),
            "operating_component": getattr(row, "operating_component", None),
            "component_name": row.component_name,
            "expense_account": row.expense_account,
            "wage_rate": row.wage_rate,
            "configuration_source": row.configuration_source,
            "source_document": row.source_document,
        }
        for row in doc.get("wage_component_snapshot") or []
    ]


def validate_existing_snapshot(doc, previous_doc):
    """Prevent changes to an already captured wage configuration."""

    protected_fields = (
        "wage_configuration_captured",
        "wage_calculation_enabled",
        "wage_configuration_source",
    )

    for fieldname in protected_fields:
        if doc.get(fieldname) != previous_doc.get(fieldname):
            frappe.throw(
                _("The captured Job Card wage configuration cannot be modified.")
            )

    if get_snapshot_data(doc) != get_snapshot_data(previous_doc):
        frappe.throw(
            _("The captured labour wage snapshot cannot be modified.")
        )


def append_component_snapshot(doc, component, configuration):
    """Append one component-based wage snapshot row."""

    component_name = component.get("component_name")

    if not component_name:
        component_name = frappe.db.get_value(
            "Workstation Operating Component",
            component["operating_component"],
            "component_name",
        )

    doc.append(
        "wage_component_snapshot",
        {
            "wage_type": "Component",
            "operating_component": component["operating_component"],
            "component_name": component_name or component["operating_component"],
            "expense_account": component["expense_account"],
            "wage_rate": component["wage_rate"],
            "configuration_source": configuration["source"],
            "source_document": configuration["source_document"],
        },
    )


def append_direct_snapshot(doc, configuration):
    """Append one direct BOM wage snapshot row."""

    operating_component = configuration.get("operating_component")

    component_name = (
        configuration.get("component_name")
        or operating_component
        or "Direct BOM Wage"
    )

    doc.append(
        "wage_component_snapshot",
        {
            "wage_type": "Direct",
            "operating_component": operating_component,
            "component_name": component_name,
            "expense_account": configuration["expense_account"],
            "wage_rate": configuration["direct_wage_rate"],
            "configuration_source": configuration["source"],
            "source_document": configuration["source_document"],
        },
    )


def capture_wage_configuration(doc, method=None):
    """Capture the applicable wage configuration once per Job Card."""

    previous_doc = doc.get_doc_before_save()

    if previous_doc and previous_doc.wage_configuration_captured:
        validate_existing_snapshot(doc, previous_doc)
        return

    # Never trust client-supplied snapshot values or capture flags.
    doc.set("wage_component_snapshot", [])
    doc.wage_calculation_enabled = 0
    doc.wage_configuration_source = None
    doc.wage_configuration_captured = 0

    # Wait until ERPNext identifies the correct Work Order Operation.
    if doc.work_order and doc.operation and not doc.operation_id:
        return

    work_order_doc = None
    if doc.work_order:
        work_order_doc = frappe.get_doc("Work Order", doc.work_order)

    configuration_kwargs = dict(
        workstation=doc.workstation,
        work_order_operation=doc.operation_id,
        company=doc.company,
    )
    if work_order_doc is not None:
        configuration_kwargs["work_order_doc"] = work_order_doc

    configuration = get_wage_configuration(**configuration_kwargs)

    if configuration.get("wage_type") == "Direct":
        append_direct_snapshot(doc, configuration)
    else:
        for component in configuration.get("components") or []:
            append_component_snapshot(doc, component, configuration)

    doc.wage_calculation_enabled = configuration["enabled"]
    doc.wage_configuration_source = configuration["source"]
    doc.wage_configuration_captured = 1


def update_job_card_labour_wage(doc):
    """Calculate wages exclusively from the captured snapshot."""

    if not doc.wage_configuration_captured:
        return

    snapshots = doc.get("wage_component_snapshot") or []

    direct_snapshot = next(
        (
            row
            for row in snapshots
            if getattr(row, "wage_type", "Component") == "Direct"
        ),
        None,
    )

    if direct_snapshot:
        configuration = {
            "enabled": bool(doc.wage_calculation_enabled),
            "wage_type": "Direct",
            "direct_wage_rate": direct_snapshot.wage_rate,
            "components": [],
        }
    else:
        configuration = {
            "enabled": bool(doc.wage_calculation_enabled),
            "wage_type": "Component",
            "components": [
                {
                    "operating_component": row.operating_component,
                    "wage_rate": row.wage_rate,
                }
                for row in snapshots
            ],
        }

    result = calculate_labour_wage(
        wage_configuration=configuration,
        completed_qty=doc.total_completed_qty,
    )

    doc.wage_quantity = result["quantity"]
    doc.total_labour_wage = result["total_labour_wage"]
    doc.wage_calculation_details = result["details"]


def calculate_wage_before_save(doc, method=None):
    """Calculate draft wages from completed quantity."""

    update_job_card_labour_wage(doc)


def calculate_wage_before_submit(doc, method=None):
    """Recalculate wages before Job Card submission."""

    update_job_card_labour_wage(doc)


def refresh_corrective_work_order_wages(doc, method=None):
    """Refresh Work Order wages when ERPNext skips corrective Job Card updates."""

    if not doc.work_order or not doc.is_corrective_job_card:
        return

    include_corrective_cost = frappe.db.get_single_value(
        "Manufacturing Settings",
        "add_corrective_operation_cost_in_finished_good_valuation",
    )

    if include_corrective_cost:
        return

    work_order = frappe.get_doc("Work Order", doc.work_order)
    work_order.flags.ignore_validate_update_after_submit = True
    work_order.save()
