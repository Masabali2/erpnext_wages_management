
import frappe
from frappe import _


def get_component_expense_account(operating_component, company):
    """Get and validate the component's Expense Account for a company."""

    if not company:
        frappe.throw(
            _("Company is required to resolve the Expense Account for labour component {0}.").format(
                frappe.bold(operating_component)
            )
        )

    expense_account = frappe.db.get_value(
        "Workstation Operating Component Account",
        {
            "parent": operating_component,
            "parenttype": "Workstation Operating Component",
            "parentfield": "accounts",
            "company": company,
        },
        "expense_account",
    )

    if not expense_account:
        frappe.throw(
            _("No Expense Account is configured for labour component {0} and company {1}.").format(
                frappe.bold(operating_component),
                frappe.bold(company),
            )
        )

    account = frappe.db.get_value(
        "Account",
        expense_account,
        ["company", "is_group", "root_type"],
        as_dict=True,
    )

    if (
        not account
        or account.company != company
        or account.is_group
        or account.root_type != "Expense"
    ):
        frappe.throw(
            _("Expense Account {0} for labour component {1} must be an Expense ledger account belonging to company {2}.").format(
                frappe.bold(expense_account),
                frappe.bold(operating_component),
                frappe.bold(company),
            )
        )

    return expense_account


def build_wage_components(source_components, company=None):
    """Build resolved components, including Expense Accounts when a company is supplied."""

    components = []

    for row in source_components or []:
        component = {
            "operating_component": row.operating_component,
            "wage_rate": row.wage_rate,
        }

        if company:
            component["expense_account"] = get_component_expense_account(
                row.operating_component,
                company,
            )

        components.append(component)

    return components

def make_configuration(components, source=None, source_document=None):
    """Return a consistent wage configuration structure."""

    return {
        "enabled": bool(components),
        "components": components,
        "source": source if components else None,
        "source_document": source_document if components else None,
    }


def get_wage_configuration(
    workstation,
    work_order_operation=None,
    company=None,
):
    """
    Resolve labour configuration in priority order:

    1. Work Order Operation override.
    2. Captured BOM Operation configuration, when enabled.
    3. Workstation defaults.

    A captured disabled BOM configuration deliberately falls back to
    Workstation defaults. It never reads the live BOM again.
    """

    operation = None

    if work_order_operation:
        if isinstance(work_order_operation, str):
            operation = frappe.get_doc(
                "Work Order Operation",
                work_order_operation,
            )
        else:
            operation = work_order_operation

        # Highest priority: explicit Work Order Operation override.
        if (
            operation.workstation == workstation
            and operation.override_workstation_wage_settings
        ):
            components = build_wage_components(
                operation.get("operation_labour_components") or [],
                company,
            )

            return make_configuration(
                components,
                "Work Order Operation",
                operation.name,
            )

        # Second priority: captured BOM Operation configuration.
        # The captured marker prevents later BOM edits from changing
        # an existing Work Order's wage configuration.
        if (
            getattr(operation, "bom_wage_configuration_captured", 0)
            and getattr(operation, "bom_wage_configuration_enabled", 0)
        ):
            source_components = (
                operation.get("bom_labour_wage_components") or []
            )

            if not source_components:
                frappe.throw(
                    _(
                        "Work Order Operation {0} has an enabled BOM wage "
                        "configuration but its captured component list is empty."
                    ).format(frappe.bold(operation.name))
                )

            components = build_wage_components(
                source_components,
                company,
            )

            return make_configuration(
                components,
                "BOM Operation",
                operation.bom_operation,
            )

    # Third priority: Workstation defaults.
    if not workstation:
        return make_configuration([])

    workstation_doc = frappe.get_doc("Workstation", workstation)

    components = build_wage_components(
        workstation_doc.get("labour_wage_components") or [],
        company,
    )

    return make_configuration(
        components,
        "Workstation",
        workstation_doc.name,
    )
