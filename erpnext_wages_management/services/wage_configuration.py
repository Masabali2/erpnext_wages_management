import frappe
from frappe import _
from frappe.utils import flt


def validate_expense_account(expense_account, company, description):
    """Validate that an account is an Expense ledger for the given company."""

    if not expense_account:
        frappe.throw(
            _("{0} is required for company {1}.").format(
                description,
                frappe.bold(company or ""),
            )
        )

    if not company:
        frappe.throw(
            _("Company is required to validate {0}.").format(description)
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
            _("{0} must be an Expense ledger account belonging to company {1}.").format(
                frappe.bold(expense_account),
                frappe.bold(company),
            )
        )

    return expense_account


def get_company_default_expense_account(company):
    """Resolve and validate the Company's Default Expense Account."""

    if not company:
        frappe.throw(_("Company is required to resolve the Default Expense Account."))

    expense_account = frappe.db.get_value(
        "Company",
        company,
        "default_expense_account",
    )

    if not expense_account:
        frappe.throw(
            _("Company {0} has no Default Expense Account configured.").format(
                frappe.bold(company)
            )
        )

    return validate_expense_account(
        expense_account,
        company,
        _("Company Default Expense Account"),
    )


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

    return validate_expense_account(
        expense_account,
        company,
        _("Expense Account for labour component {0}").format(
            frappe.bold(operating_component)
        ),
    )


def get_direct_wage_expense_account(operating_component, company):
    """Resolve a direct wage account from a Labour Component or Company default."""

    if not operating_component:
        return get_company_default_expense_account(company)

    cost_type = frappe.db.get_value(
        "Workstation Operating Component",
        operating_component,
        "cost_type",
    )

    if cost_type != "Labour":
        frappe.throw(
            _("Component {0} must be classified as Labour.").format(
                frappe.bold(operating_component)
            )
        )

    return get_component_expense_account(operating_component, company)


def build_wage_components(source_components, company=None):
    """Build resolved components, using captured Expense Account when present.

    When a captured expense_account exists, it is validated against the
    existing account rules (exists, non-group Expense, company match) and
    used as-is. When no captured account exists (historical snapshots), the
    account is resolved from the live component mapping.
    """

    components = []

    for row in source_components or []:
        if isinstance(row, dict):
            operating_component = row.get("operating_component")
            wage_rate = row.get("wage_rate")
            expense_account = row.get("expense_account")
            component_name = row.get("component_name")
        else:
            operating_component = row.operating_component
            wage_rate = row.wage_rate
            expense_account = getattr(row, "expense_account", None)
            component_name = getattr(row, "component_name", None)

        component = {
            "operating_component": operating_component,
            "wage_rate": wage_rate,
        }

        if component_name:
            component["component_name"] = component_name

        if expense_account:
            # Captured account: validate it exists, is non-group Expense,
            # and belongs to the correct company. Do not silently fall back
            # to live resolution. Skip validation when company is unknown
            # (backward compatibility with callers that do not pass company).
            if company:
                component["expense_account"] = validate_expense_account(
                    expense_account,
                    company,
                    _("Captured Expense Account"),
                )
            else:
                component["expense_account"] = expense_account
        elif company:
            # No captured account (historical snapshot): resolve live.
            component["expense_account"] = get_component_expense_account(
                operating_component,
                company,
            )

        components.append(component)

    return components


def make_configuration(components, source=None, source_document=None):
    """Return a consistent component-based wage configuration."""

    return {
        "enabled": bool(components),
        "wage_type": "Component",
        "components": components,
        "source": source if components else None,
        "source_document": source_document if components else None,
    }


def make_direct_configuration(
    rate,
    expense_account,
    source,
    source_document,
    operating_component=None,
    component_name=None,
):
    """Return a direct per-piece wage configuration."""

    rate = flt(rate)

    if rate <= 0:
        frappe.throw(_("Direct BOM Wage Rate Per Piece must be greater than zero."))

    if not expense_account:
        frappe.throw(_("Captured Direct BOM Wage Expense Account is missing."))

    return {
        "enabled": True,
        "wage_type": "Direct",
        "direct_wage_rate": rate,
        "operating_component": operating_component,
        "component_name": component_name,
        "expense_account": expense_account,
        "components": [],
        "source": source,
        "source_document": source_document,
    }


def get_wage_configuration(
    workstation,
    work_order_operation=None,
    company=None,
):
    """
    Resolve labour configuration in priority order:

    1. Explicit Work Order Operation override.
    2. Captured direct BOM wage.
    3. Captured Workstation component configuration.
    4. Captured legacy BOM component configuration (historical).
    5. Workstation defaults (for uncaptured or Disabled Work Orders).

    A captured Disabled BOM configuration falls back to Workstation defaults.
    The live BOM is never read here.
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

        if getattr(operation, "bom_wage_configuration_captured", 0):
            configuration_type = getattr(
                operation,
                "bom_wage_configuration_type",
                None,
            )

            # Second priority: captured direct BOM wage.
            if configuration_type == "Direct":
                return make_direct_configuration(
                    rate=operation.bom_direct_wage_rate,
                    expense_account=operation.bom_direct_expense_account,
                    source="BOM Operation",
                    source_document=operation.bom_operation,
                    operating_component=getattr(
                        operation, "bom_direct_wage_component", None
                    ),
                    component_name=getattr(
                        operation, "bom_direct_component_name", None
                    ),
                )

            # Third priority: captured Workstation component configuration.
            if configuration_type == "Workstation":
                source_components = (
                    operation.get("bom_labour_wage_components") or []
                )

                if not source_components:
                    frappe.throw(
                        _(
                            "Work Order Operation {0} has a captured Workstation "
                            "wage configuration but its captured component list is empty."
                        ).format(frappe.bold(operation.name))
                    )

                components = build_wage_components(
                    source_components,
                    company,
                )

                return make_configuration(
                    components,
                    "Workstation",
                    operation.workstation,
                )

            # Fourth priority: captured legacy BOM component configuration.
            # Historical snapshots are preserved and not reinterpreted as Workstation.
            if configuration_type == "Components":
                source_components = (
                    operation.get("bom_labour_wage_components") or []
                )

                if not source_components:
                    frappe.throw(
                        _(
                            "Work Order Operation {0} has a captured legacy BOM wage "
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

            # Captured Disabled is an intentional decision: this operation has
            # no wage configuration. Do NOT fall through to live Workstation
            # defaults, otherwise later Workstation changes would silently
            # alter an existing Work Order's captured decision.
            if configuration_type == "Disabled":
                return make_configuration([])

            # Disabled without a captured flag falls through to defaults.

    # Fifth priority: Workstation defaults.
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
