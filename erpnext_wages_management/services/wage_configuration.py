
import frappe


def get_wage_configuration(workstation, work_order_operation=None):
    """
    Resolve component-based labour wage configuration.

    Operation-specific components take priority over Workstation components.
    An enabled operation override replaces the complete Workstation list.
    """

    disabled_configuration = {
        "enabled": False,
        "components": [],
        "source": None,
        "source_document": None,
    }

    if not workstation:
        return disabled_configuration.copy()

    # Check operation-specific configuration first.
    if work_order_operation:
        operation = frappe.get_doc(
            "Work Order Operation",
            work_order_operation,
        )

        if (
            operation.workstation == workstation
            and operation.override_workstation_wage_settings
        ):
            components = [
                {
                    "operating_component": row.operating_component,
                    "wage_rate": row.wage_rate,
                }
                for row in operation.get("operation_labour_components") or []
            ]

            return {
                "enabled": bool(components),
                "components": components,
                "source": "Work Order Operation",
                "source_document": operation.name,
            }

    # Fall back to Workstation configuration.
    workstation_doc = frappe.get_doc("Workstation", workstation)

    components = [
        {
            "operating_component": row.operating_component,
            "wage_rate": row.wage_rate,
        }
        for row in workstation_doc.get("labour_wage_components") or []
    ]

    return {
        "enabled": bool(components),
        "components": components,
        "source": "Workstation" if components else None,
        "source_document": workstation_doc.name if components else None,
    }
