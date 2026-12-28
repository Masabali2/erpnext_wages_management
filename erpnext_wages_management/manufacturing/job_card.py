
import frappe
from frappe import _

from erpnext_wages_management.services.wage_configuration import (
    get_wage_configuration,
)

from erpnext_wages_management.services.wage_calculation import (
    calculate_labour_wage,
)


def get_snapshot_data(doc):
    """Return the business data stored in the wage component snapshot."""

    return [
        {
            "operating_component": row.operating_component,
            "component_name": row.component_name,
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
            _("The captured labour component snapshot cannot be modified.")
        )


def capture_wage_configuration(doc, method=None):
    """Capture the applicable labour components once per Job Card."""

    previous_doc = doc.get_doc_before_save()

    # Once captured, the configuration must remain unchanged.
    if previous_doc and previous_doc.wage_configuration_captured:
        validate_existing_snapshot(doc, previous_doc)
        return

    # Do not trust client-supplied snapshot values or capture flags.
    doc.set("wage_component_snapshot", [])
    doc.wage_calculation_enabled = 0
    doc.wage_configuration_source = None
    doc.wage_configuration_captured = 0

    # Wait until ERPNext identifies the correct Work Order Operation.
    if doc.work_order and doc.operation and not doc.operation_id:
        return

    configuration = get_wage_configuration(
        workstation=doc.workstation,
        work_order_operation=doc.operation_id,
    )

    for component in configuration["components"]:
        component_name = frappe.db.get_value(
            "Workstation Operating Component",
            component["operating_component"],
            "component_name",
        )

        doc.append(
            "wage_component_snapshot",
            {
                "operating_component": component["operating_component"],
                "component_name": component_name or component["operating_component"],
                "wage_rate": component["wage_rate"],
                "configuration_source": configuration["source"],
                "source_document": configuration["source_document"],
            },
        )

    doc.wage_calculation_enabled = configuration["enabled"]
    doc.wage_configuration_source = configuration["source"]
    doc.wage_configuration_captured = 1


def update_job_card_labour_wage(doc):
    """Calculate wages using the captured component snapshot."""

    if not doc.wage_configuration_captured:
        return

    configuration = {
        "enabled": bool(doc.wage_calculation_enabled),
        "components": [
            {
                "operating_component": row.operating_component,
                "wage_rate": row.wage_rate,
            }
            for row in doc.get("wage_component_snapshot") or []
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
