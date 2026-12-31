import frappe
from frappe import _
from frappe.utils import flt

from erpnext_wages_management.services.work_order_operations import (
    find_override_rows,
    find_snapshot_rows,
    validate_snapshot_rows,
)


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
                frappe.bold(company)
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
    used as-is. When no captured expense_account exists (historical snapshots),
    the account is resolved from the live component mapping.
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


def _resolve_operation(work_order_operation):
    """Resolve a Work Order Operation from a child-row name or a doc object."""

    if work_order_operation is None:
        return None

    if isinstance(work_order_operation, str):
        return frappe.get_doc("Work Order Operation", work_order_operation)

    return work_order_operation


def _override_configuration(work_order_doc, operation_name, company):
    """Resolve the explicit Work Order Operation override for an operation.

    Returns a component-based configuration or None when no override exists.
    An override replaces the inherited configuration; it is never combined
    with it.
    """

    rows = find_override_rows(work_order_doc, operation_name)

    if not rows:
        return None

    components = []
    seen_components = set()

    for row in rows:
        component = row.get("operating_component")

        if not component:
            frappe.throw(
                _("Labour Component is required for every wage override row.")
            )

        if component in seen_components:
            frappe.throw(
                _(
                    "Labour Component {0} is added more than once for the same "
                    "operation in the wage override table."
                ).format(frappe.bold(component))
            )

        seen_components.add(component)

        cost_type = frappe.db.get_value(
            "Workstation Operating Component",
            component,
            "cost_type",
        )

        if cost_type != "Labour":
            frappe.throw(
                _("Operating Component {0} must be classified as Labour.").format(
                    frappe.bold(component)
                )
            )

        rate = flt(row.get("wage_rate"))

        if rate <= 0:
            frappe.throw(
                _(
                    "Wage Rate Per Piece must be greater than zero for {0}."
                ).format(frappe.bold(component))
            )

        component_name = row.get("component_name") or component

        components.append({
            "operating_component": component,
            "component_name": component_name,
            "wage_rate": rate,
            "expense_account": get_component_expense_account(component, company),
        })

    return make_configuration(
        components,
        "Work Order Operation",
        operation_name,
    )


def validate_override_rows(work_order_doc):
    """Validate every override row on the Work Order parent table.

    Rejects missing operation references, references belonging to another
    Work Order, duplicate components for the same operation, invalid Labour
    components and invalid wage rates.
    """

    operation_names = {
        operation.name
        for operation in work_order_doc.get("operations") or []
        if operation.name
    }

    per_operation = {}

    for row in work_order_doc.get("operation_wage_overrides") or []:
        operation_name = row.get("work_order_operation")

        if not operation_name:
            frappe.throw(
                _("Work Order Operation is required for every wage override row.")
            )

        if operation_name not in operation_names:
            frappe.throw(
                _(
                    "Wage override references Work Order Operation {0} which is "
                    "not part of Work Order {1}."
                ).format(
                    frappe.bold(operation_name),
                    frappe.bold(work_order_doc.name or "<unsaved>"),
                )
            )

        per_operation.setdefault(operation_name, []).append(row)

    for operation_name, rows in per_operation.items():
        seen_components = set()

        for row in rows:
            component = row.get("operating_component")

            if not component:
                frappe.throw(
                    _("Labour Component is required for every wage override row.")
                )

            if component in seen_components:
                frappe.throw(
                    _(
                        "Labour Component {0} is added more than once for the "
                        "same operation in the wage override table."
                    ).format(frappe.bold(component))
                )

            seen_components.add(component)

            cost_type = frappe.db.get_value(
                "Workstation Operating Component",
                component,
                "cost_type",
            )

            if cost_type != "Labour":
                frappe.throw(
                    _(
                        "Operating Component {0} must be classified as Labour."
                    ).format(frappe.bold(component))
                )

            if flt(row.get("wage_rate")) <= 0:
                frappe.throw(
                    _(
                        "Wage Rate Per Piece must be greater than zero for {0}."
                    ).format(frappe.bold(component))
                )


def validate_wage_table_associations(work_order_doc):
    """Validate both wage parent-level tables.

    Ensures every override and snapshot row references a valid Work Order
    Operation that belongs to the current Work Order. Does not modify any
    snapshot values or delete any rows.
    """

    validate_override_rows(work_order_doc)
    validate_snapshot_rows(work_order_doc)


def _captured_configuration(work_order_doc, operation, company):
    """Resolve a captured wage configuration from the parent snapshot.

    Returns None when the operation has no captured configuration. A captured
    Disabled configuration returns an empty configuration and never falls
    back to live Workstation settings.
    """

    if not operation.get("bom_wage_configuration_captured"):
        return None

    configuration_type = operation.get("bom_wage_configuration_type")

    # Captured Disabled is an intentional decision: this operation has no
    # wage configuration. Do NOT fall through to live Workstation defaults.
    # Validate that no snapshot rows exist for a captured Disabled operation.
    if configuration_type == "Disabled":
        snapshot_rows = find_snapshot_rows(work_order_doc, operation.name)
        if snapshot_rows:
            frappe.throw(
                _(
                    "Work Order Operation {0} has a captured Disabled wage "
                    "configuration but contains {1} snapshot row(s). "
                    "Disabled means no wages; remove the snapshot rows or "
                    "change the configuration type."
                ).format(
                    frappe.bold(operation.name),
                    len(snapshot_rows),
                )
            )
        return make_configuration([])

    snapshot_rows = find_snapshot_rows(work_order_doc, operation.name)

    if configuration_type == "Work Order Operation":
        component_rows = [
            row for row in snapshot_rows
            if row.get("wage_type") == "Component"
        ]

        if not component_rows:
            frappe.throw(
                _(
                    "Work Order Operation {0} has a captured Work Order "
                    "Operation wage configuration but its captured component "
                    "list is empty."
                ).format(frappe.bold(operation.name))
            )

        seen_components = set()

        for row in component_rows:
            component = row.get("operating_component")
            if not component:
                frappe.throw(
                    _(
                        "Work Order Operation {0} snapshot row is missing a "
                        "Labour Component."
                    ).format(frappe.bold(operation.name))
                )

            if component in seen_components:
                frappe.throw(
                    _(
                        "Work Order Operation {0} has duplicate captured "
                        "Labour Component {1}."
                    ).format(frappe.bold(operation.name), frappe.bold(component))
                )

            seen_components.add(component)

            if flt(row.get("wage_rate")) <= 0:
                frappe.throw(
                    _(
                        "Work Order Operation {0} snapshot row has a "
                        "non-positive Wage Rate Per Piece for component {1}."
                    ).format(frappe.bold(operation.name), frappe.bold(component))
                )

            expense_account = row.get("expense_account")
            if not expense_account:
                frappe.throw(
                    _(
                        "Work Order Operation {0} snapshot row is missing a "
                        "captured Expense Account for component {1}."
                    ).format(frappe.bold(operation.name), frappe.bold(component))
                )

        source_components = [
            {
                "operating_component": row.get("operating_component"),
                "wage_rate": row.get("wage_rate"),
                "expense_account": row.get("expense_account"),
                "component_name": row.get("component_name"),
            }
            for row in component_rows
        ]

        # Use captured expense accounts as-is (validated above); do not
        # resolve them again using live component mappings.
        components = build_wage_components(source_components, company)

        return make_configuration(
            components,
            "Work Order Operation",
            operation.name,
        )

    if configuration_type == "Direct":
        direct_rows = [
            row for row in snapshot_rows
            if row.get("wage_type") == "Direct"
        ]

        if not direct_rows:
            frappe.throw(
                _(
                    "Work Order Operation {0} has a captured Direct BOM wage "
                    "configuration but its snapshot is missing."
                ).format(frappe.bold(operation.name))
            )

        if len(direct_rows) > 1:
            frappe.throw(
                _(
                    "Work Order Operation {0} has multiple captured Direct "
                    "wage snapshot rows; expected exactly one."
                ).format(frappe.bold(operation.name))
            )

        # Reject unexpected Component rows mixed into Direct configuration.
        component_rows = [
            row for row in snapshot_rows
            if row.get("wage_type") == "Component"
        ]
        if component_rows:
            frappe.throw(
                _(
                    "Work Order Operation {0} has a captured Direct BOM wage "
                    "configuration but also contains Component snapshot rows. "
                    "Direct and Component wages must not be combined."
                ).format(frappe.bold(operation.name))
            )

        row = direct_rows[0]

        return make_direct_configuration(
            rate=row.get("wage_rate"),
            expense_account=row.get("expense_account"),
            source=row.get("configuration_source") or "BOM Operation",
            source_document=row.get("source_document") or operation.bom_operation,
            operating_component=row.get("operating_component"),
            component_name=row.get("component_name"),
        )

    if configuration_type in ("Workstation", "Components"):
        component_rows = [
            row for row in snapshot_rows
            if row.get("wage_type") == "Component"
        ]

        # Reject unexpected Direct rows mixed into component configuration.
        direct_rows = [
            row for row in snapshot_rows
            if row.get("wage_type") == "Direct"
        ]
        if direct_rows:
            frappe.throw(
                _(
                    "Work Order Operation {0} has a captured {1} wage "
                    "configuration but also contains Direct snapshot rows. "
                    "Direct and Component wages must not be combined."
                ).format(
                    frappe.bold(operation.name),
                    frappe.bold(configuration_type),
                )
            )

        if not component_rows:
            frappe.throw(
                _(
                    "Work Order Operation {0} has a captured {1} wage "
                    "configuration but its captured component list is empty."
                ).format(
                    frappe.bold(operation.name),
                    frappe.bold(configuration_type),
                )
            )

        seen_components = set()

        for row in component_rows:
            component = row.get("operating_component")
            if not component:
                frappe.throw(
                    _(
                        "Work Order Operation {0} snapshot row is missing a "
                        "Labour Component."
                    ).format(frappe.bold(operation.name))
                )

            if component in seen_components:
                frappe.throw(
                    _(
                        "Work Order Operation {0} has duplicate captured "
                        "Labour Component {1}."
                    ).format(frappe.bold(operation.name), frappe.bold(component))
                )

            seen_components.add(component)

            if flt(row.get("wage_rate")) <= 0:
                frappe.throw(
                    _(
                        "Work Order Operation {0} snapshot row has a "
                        "non-positive Wage Rate Per Piece for component {1}."
                    ).format(frappe.bold(operation.name), frappe.bold(component))
                )

            expense_account = row.get("expense_account")
            if not expense_account:
                frappe.throw(
                    _(
                        "Work Order Operation {0} snapshot row is missing a "
                        "captured Expense Account for component {1}."
                    ).format(frappe.bold(operation.name), frappe.bold(component))
                )

        source_components = [
            {
                "operating_component": row.get("operating_component"),
                "wage_rate": row.get("wage_rate"),
                "expense_account": row.get("expense_account"),
                "component_name": row.get("component_name"),
            }
            for row in component_rows
        ]

        # Use captured expense accounts as-is; do not re-resolve live mappings.
        components = build_wage_components(source_components, company)

        if configuration_type == "Workstation":
            source = "Workstation"
            source_document = operation.workstation
        else:
            # Legacy captured BOM component configuration.
            source = "BOM Operation"
            source_document = operation.bom_operation

        return make_configuration(
            components,
            source,
            source_document,
        )

    frappe.throw(
        _(
            "Work Order Operation {0} has an unknown captured wage "
            "configuration type: {1}."
        ).format(frappe.bold(operation.name), frappe.bold(configuration_type))
    )


def get_wage_configuration(
    workstation,
    work_order_operation=None,
    company=None,
    work_order_doc=None,
):
    """
    Resolve labour configuration in priority order:

    1. Captured configuration (parent-level snapshot) - authoritative.
    2. Explicit Work Order Operation override - only for uncaptured operations
       (used during initial capture determination).
    3. Workstation defaults (live) for genuinely uncaptured Work Orders.

    A captured Disabled configuration means no wages and must never fall back
    to live Workstation defaults. The live BOM is never read here.

    Once a configuration has been captured into operation_wage_snapshot, the
    snapshot is authoritative. Editable operation_wage_overrides may not
    override a captured configuration.
    """

    operation = None

    if work_order_operation:
        operation = _resolve_operation(work_order_operation)

        # Priority 1: Captured configuration is authoritative.
        # Never let editable overrides override a captured snapshot.
        if work_order_doc is not None and operation.get("bom_wage_configuration_captured"):
            captured = _captured_configuration(work_order_doc, operation, company)

            if captured is not None:
                return captured

        # Priority 2: Explicit Work Order Operation override - only consulted
        # when the operation is NOT already captured. Used during initial
        # capture determination to decide what the server should capture.
        if work_order_doc is not None and not operation.get("bom_wage_configuration_captured"):
            override = _override_configuration(
                work_order_doc, operation.name, company
            )

            if override is not None:
                return override

    # Priority 3: Workstation defaults (live) for genuinely uncaptured Work Orders.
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
