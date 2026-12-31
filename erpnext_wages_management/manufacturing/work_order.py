import frappe
from frappe import _
from frappe.utils import flt

from erpnext.manufacturing.doctype.work_order.work_order import (
    get_operation_target_qty,
)

from erpnext_wages_management.services.wage_configuration import (
    build_wage_components,
    get_direct_wage_expense_account,
    get_wage_configuration,
)


def capture_bom_wage_configuration(doc):
    """
    Capture each BOM Operation's wage configuration exactly once.

    Configuration precedence:
    1. Direct BOM wage configuration.
    2. Workstation component-based wage configuration.

    Direct wages capture the rate, optional Labour Component, component
    name, and resolved company expense account.

    Workstation component wages capture each component's operating
    component, wage rate, and resolved company-specific expense account.

    Captured settings are not silently refreshed when the BOM is changed.
    """

    for operation in doc.get("operations") or []:
        # Never overwrite an existing Work Order wage snapshot.
        if operation.get("bom_wage_configuration_captured"):
            continue

        bom_operation = operation.get("bom_operation")

        if not bom_operation:
            continue

        source = frappe.db.get_value(
            "BOM Operation",
            bom_operation,
            [
                "parent",
                "operation",
                "use_direct_bom_wage_cost",
                "bom_wage_rate",
                "bom_wage_component",
                "workstation",
            ],
            as_dict=True,
        )

        if not source:
            frappe.throw(
                _("BOM Operation {0} could not be found.").format(
                    frappe.bold(bom_operation)
                )
            )

        expected_bom = operation.get("bom") or doc.bom_no

        if (
            source.parent != expected_bom
            or source.operation != operation.operation
        ):
            frappe.throw(
                _(
                    "BOM Operation {0} does not match Work Order "
                    "Operation {1}."
                ).format(
                    frappe.bold(bom_operation),
                    frappe.bold(operation.operation),
                )
            )

        use_direct = bool(source.use_direct_bom_wage_cost)

        components = []
        configuration_type = "Disabled"

        direct_rate = 0
        direct_component = None
        direct_component_name = None
        direct_expense_account = None

        if use_direct:
            direct_rate = flt(source.bom_wage_rate)

            if direct_rate <= 0:
                frappe.throw(
                    _(
                        "BOM Operation {0}: BOM Wage Rate Per Piece "
                        "must be greater than zero."
                    ).format(frappe.bold(bom_operation))
                )

            direct_component = source.bom_wage_component

            # A selected Labour Component supplies its company-specific
            # account. If no component is selected, use the Company's
            # Default Expense Account.
            direct_expense_account = get_direct_wage_expense_account(
                operating_component=direct_component,
                company=doc.company,
            )

            if direct_component:
                direct_component_name = frappe.db.get_value(
                    "Workstation Operating Component",
                    direct_component,
                    "component_name",
                )

                if not direct_component_name:
                    frappe.throw(
                        _(
                            "Labour Component {0} has no Component Name."
                        ).format(frappe.bold(direct_component))
                    )

            configuration_type = "Direct"

        else:
            # Capture Workstation component-based wage configuration.
            workstation = source.workstation or operation.workstation

            if workstation:
                workstation_doc = frappe.get_doc("Workstation", workstation)
                source_components = workstation_doc.get(
                    "labour_wage_components"
                ) or []

                components = build_wage_components(
                    source_components,
                    company=doc.company,
                )

                # Snapshot each component's name so that later changes to
                # the original component's name do not alter this Work Order.
                for component in components:
                    component_name = frappe.db.get_value(
                        "Workstation Operating Component",
                        component.get("operating_component"),
                        "component_name",
                    )
                    component["component_name"] = component_name or ""

                if components:
                    configuration_type = "Workstation"

        # Replace the component snapshot with the captured rows.
        operation.set("bom_labour_wage_components", [])

        for component in components:
            operation.append(
                "bom_labour_wage_components",
                {
                    "operating_component": component.get("operating_component"),
                    "component_name": component.get("component_name"),
                    "wage_rate": component.get("wage_rate"),
                    "expense_account": component.get("expense_account"),
                },
            )

        # Save the configuration decision and its direct-wage snapshot.
        # Direct fields are explicitly cleared for non-direct configurations.
        operation.bom_wage_configuration_type = configuration_type
        operation.bom_direct_wage_rate = direct_rate
        operation.bom_direct_wage_component = direct_component
        operation.bom_direct_component_name = direct_component_name
        operation.bom_direct_expense_account = direct_expense_account

        operation.bom_wage_configuration_enabled = (
            1 if configuration_type in ("Direct", "Workstation") else 0
        )

        operation.bom_wage_configuration_captured = 1


def get_operation_wage_rate(operation, company=None):
    """Return the resolved total per-piece labour wage rate."""

    configuration = get_wage_configuration(
        workstation=operation.workstation,
        work_order_operation=operation,
        company=company,
    )

    if configuration.get("wage_type") == "Direct":
        return flt(configuration.get("direct_wage_rate"))

    return sum(
        flt(row.get("wage_rate"))
        for row in configuration.get("components", [])
    )


def calculate_actual_work_order_wages(doc):
    """Sum actual wages from submitted Job Cards."""

    if not doc.name or doc.is_new():
        return 0

    result = frappe.db.sql(
        """
        SELECT COALESCE(SUM(total_labour_wage), 0)
        FROM `tabJob Card`
        WHERE work_order = %s
          AND docstatus = 1
        """,
        (doc.name,),
    )

    return flt(result[0][0]) if result else 0


def calculate_work_order_wages(doc, method=None):
    """Capture wage settings and calculate planned and actual wages."""

    capture_bom_wage_configuration(doc)

    planned_wages = 0

    for operation in doc.get("operations") or []:
        # Use ERPNext's native helper so semi-finished quantities and
        # upstream process loss are handled consistently.
        target_qty = get_operation_target_qty(doc, operation)

        wage_rate = get_operation_wage_rate(
            operation,
            company=doc.company,
        )

        operation_planned_wages = flt(target_qty) * flt(wage_rate)

        operation.planned_wages_cost = flt(operation_planned_wages)

        planned_wages += operation_planned_wages

    doc.planned_wages_cost = flt(planned_wages)

    # Submitted corrective Job Cards are included.
    # Cancelled Job Cards are excluded by docstatus = 1.
    doc.actual_wages_cost = calculate_actual_work_order_wages(doc)
