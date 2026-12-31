import frappe
from frappe import _
from frappe.utils import flt

from erpnext.manufacturing.doctype.work_order.work_order import (
    get_operation_target_qty,
)

from erpnext_wages_management.services.wage_configuration import (
    build_wage_components,
    get_component_expense_account,
    get_direct_wage_expense_account,
    get_wage_configuration,
    validate_expense_account,
    validate_wage_table_associations,
)

from erpnext_wages_management.services.work_order_operations import (
    build_amendment_operation_mapping,
    find_override_rows,
    find_snapshot_rows,
    relink_wage_rows,
)


def capture_bom_wage_configuration(doc, trusted_baseline_doc=None):
    """
    Capture each Work Order Operation's wage configuration exactly once into
    the Work Order parent-level snapshot table.

    Configuration precedence:
    1. Explicit Work Order Operation override (operation_wage_overrides).
    2. Direct BOM wage configuration.
    3. Workstation component-based wage configuration.
    4. Disabled (no wages) when the BOM Operation has no wage configuration.

    Captured settings are written to the parent-level operation_wage_snapshot
    table and are never silently refreshed when the BOM or Workstation
    changes. Historical nested-table writes are no longer performed.

    Operation-level overrides are processed before requiring a BOM Operation,
    so manual Work Order Operations without a BOM reference can still capture
    an explicit override configuration.

    trusted_baseline_doc: the trusted previously-saved document (previous_doc
    for existing Work Orders, original_doc from amended_from for amendments).
    For new Work Orders, pass None; server-generated snapshot rows (not
    client-submitted captured flags) determine capture state.
    """

    for operation in doc.get("operations") or []:
        # Determine if this operation was already captured using trusted state.
        # Client-submitted captured flags are never trusted.
        already_captured = False

        if trusted_baseline_doc:
            # Existing document or amendment: trust the baseline document's
            # captured state. Match operations by name (re-save) or by stable
            # BOM operation identity (amendment).
            baseline_op = _find_matching_baseline_operation(
                trusted_baseline_doc, operation
            )
            if baseline_op and baseline_op.get("bom_wage_configuration_captured"):
                already_captured = True
        else:
            # New Work Order: trust server-generated snapshot rows only.
            # Client-submitted snapshot rows were already rejected by
            # validate_snapshot_immutability before capture runs.
            if find_snapshot_rows(doc, operation.name):
                already_captured = True

        if already_captured:
            continue

        # Explicit Work Order Operation override replaces the inherited
        # configuration; capture the override into the snapshot instead.
        # Process overrides before requiring a BOM Operation so that manual
        # operations without bom_operation can still capture their override.
        override_rows = find_override_rows(doc, operation.name)

        if override_rows:
            components = []
            seen_components = set()

            for row in override_rows:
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
                expense_account = (
                    row.get("expense_account")
                    or get_component_expense_account(component, doc.company)
                )

                # Validate the resolved expense account against company rules.
                validate_expense_account(
                    expense_account,
                    doc.company,
                    _("Expense Account for labour component {0}").format(
                        frappe.bold(component)
                    ),
                )

                components.append({
                    "operating_component": component,
                    "component_name": component_name,
                    "wage_rate": rate,
                    "expense_account": expense_account,
                })

            for component in components:
                doc.append(
                    "operation_wage_snapshot",
                    {
                        "wage_type": "Component",
                        "work_order_operation": operation.name,
                        "bom_operation": operation.bom_operation,
                        "operating_component": component.get("operating_component"),
                        "component_name": component.get("component_name"),
                        "wage_rate": component.get("wage_rate"),
                        "expense_account": component.get("expense_account"),
                        "configuration_source": "Work Order Operation",
                        "source_document": operation.name,
                    },
                )

            operation.bom_wage_configuration_type = "Work Order Operation"
            operation.bom_direct_wage_rate = 0
            operation.bom_direct_wage_component = None
            operation.bom_direct_component_name = None
            operation.bom_direct_expense_account = None

            operation.bom_wage_configuration_enabled = 1
            operation.bom_wage_configuration_captured = 1

            continue

        bom_operation = operation.get("bom_operation")

        if not bom_operation:
            # Manual operation without override and without BOM: mark as
            # captured Disabled so live Workstation defaults are never used.
            operation.bom_wage_configuration_type = "Disabled"
            operation.bom_wage_configuration_enabled = 0
            operation.bom_wage_configuration_captured = 1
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
            _row_field(source, "parent") != expected_bom
            or _row_field(source, "operation") != operation.operation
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

        use_direct = bool(_row_field(source, "use_direct_bom_wage_cost"))

        components = []
        configuration_type = "Disabled"

        direct_rate = 0
        direct_component = None
        direct_component_name = None
        direct_expense_account = None

        if use_direct:
            direct_rate = flt(_row_field(source, "bom_wage_rate"))

            if direct_rate <= 0:
                frappe.throw(
                    _(
                        "BOM Operation {0}: BOM Wage Rate Per Piece "
                        "must be greater than zero."
                    ).format(frappe.bold(bom_operation))
                )

            direct_component = _row_field(source, "bom_wage_component")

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
            workstation = _row_field(source, "workstation") or operation.workstation

            if workstation:
                workstation_doc = frappe.get_doc("Workstation", workstation)
                source_components = workstation_doc.get(
                    "labour_wage_components"
                ) or []

                components = build_wage_components(
                    source_components,
                    company=doc.company,
                )

                for component in components:
                    component_name = frappe.db.get_value(
                        "Workstation Operating Component",
                        component.get("operating_component"),
                        "component_name",
                    )
                    component["component_name"] = component_name or ""

                if components:
                    configuration_type = "Workstation"

        # Append the captured rows to the parent-level snapshot table.
        # Direct wages are captured as a single snapshot row; component-based
        # wages are captured as one row per component.
        if configuration_type == "Direct":
            doc.append(
                "operation_wage_snapshot",
                {
                    "wage_type": "Direct",
                    "work_order_operation": operation.name,
                    "bom_operation": operation.bom_operation,
                    "operating_component": direct_component,
                    "component_name": (
                        direct_component_name or direct_component or "Direct BOM Wage"
                    ),
                    "wage_rate": direct_rate,
                    "expense_account": direct_expense_account,
                    "configuration_source": "BOM Operation",
                    "source_document": operation.bom_operation,
                },
            )
        else:
            for component in components:
                doc.append(
                    "operation_wage_snapshot",
                    {
                        "wage_type": "Component",
                        "work_order_operation": operation.name,
                        "bom_operation": operation.bom_operation,
                        "operating_component": component.get("operating_component"),
                        "component_name": component.get("component_name"),
                        "wage_rate": component.get("wage_rate"),
                        "expense_account": component.get("expense_account"),
                        "configuration_source": configuration_type,
                        "source_document": (
                            workstation
                            if configuration_type == "Workstation"
                            else operation.bom_operation
                            if configuration_type == "Components"
                            else operation.name
                        ),
                    },
                )

        # Save the configuration decision and its direct-wage snapshot.
        operation.bom_wage_configuration_type = configuration_type
        operation.bom_direct_wage_rate = direct_rate
        operation.bom_direct_wage_component = direct_component
        operation.bom_direct_component_name = direct_component_name
        operation.bom_direct_expense_account = direct_expense_account

        operation.bom_wage_configuration_enabled = (
            1 if configuration_type in ("Direct", "Workstation", "Components", "Work Order Operation") else 0
        )

        operation.bom_wage_configuration_captured = 1


def get_operation_wage_rate(operation, company=None, work_order_doc=None):
    """Return the resolved total per-piece labour wage rate."""

    configuration = get_wage_configuration(
        workstation=operation.workstation,
        work_order_operation=operation,
        company=company,
        work_order_doc=work_order_doc,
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


def _row_field(row, fieldname):
    if hasattr(row, "get"):
        return row.get(fieldname)
    return getattr(row, fieldname, None)


def _find_matching_baseline_operation(baseline_doc, current_operation):
    """Find the matching operation in the trusted baseline document.

    Matches by operation name (same document re-save) or by stable BOM
    operation identity (amendment, where bom_operation is preserved during
    copy).
    """
    if not baseline_doc:
        return None

    current_name = _row_field(current_operation, "name")
    current_bom_op = _row_field(current_operation, "bom_operation")

    for baseline_op in baseline_doc.get("operations") or []:
        baseline_name = _row_field(baseline_op, "name")
        baseline_bom_op = _row_field(baseline_op, "bom_operation")

        # Match by name (same document re-save)
        if baseline_name == current_name:
            return baseline_op

        # Match by stable BOM operation identity (amendment)
        if current_bom_op and baseline_bom_op and current_bom_op == baseline_bom_op:
            return baseline_op

    return None


def _serialize_snapshot(rows):
    """Serialise snapshot rows for immutability comparison."""

    serialised = []

    for row in rows or []:
        serialised.append({
            "work_order_operation": _row_field(row, "work_order_operation"),
            "bom_operation": _row_field(row, "bom_operation"),
            "wage_type": _row_field(row, "wage_type"),
            "operating_component": _row_field(row, "operating_component"),
            "component_name": _row_field(row, "component_name"),
            "wage_rate": flt(_row_field(row, "wage_rate")),
            "expense_account": _row_field(row, "expense_account"),
            "configuration_source": _row_field(row, "configuration_source"),
            "source_document": _row_field(row, "source_document"),
        })

    return serialised


def validate_snapshot_immutability(doc, previous_doc=None):
    """Prevent changes to an already captured Work Order wage snapshot.

    Does NOT trust client-submitted captured flags. The trusted baseline is
    the previous persisted document (for existing Work Orders) or the
    original document from amended_from (for amendments).

    For new Work Orders: rejects any client-supplied snapshot rows
    unconditionally. A new Work Order always enters capture in an uncaptured
    state.

    For existing Work Orders: compares submitted snapshot rows against the
    persisted previous document before any capture or normalization modifies
    the incoming document. Rejects added, removed, or modified snapshot rows.

    For amendments: normalizes copied snapshot associations to the new
    Work Order Operation row names, then compares against the original
    document's snapshot content.

    Also protects captured operation state fields (captured flag, type,
    enabled flag, direct-wage fields) against client modification.
    """

    current_snapshot = doc.get("operation_wage_snapshot") or []

    # Determine the trusted baseline document.
    # - Amendments: original document from amended_from (trusted source of
    #   copied captured configuration).
    # - Existing Work Orders: previous persisted document.
    # - New Work Orders: no baseline.
    baseline_doc = None
    amendment_mapping = None

    if doc.get("amended_from"):
        baseline_doc = frappe.get_doc("Work Order", doc.amended_from)
        amendment_mapping = build_amendment_operation_mapping(
            baseline_doc, doc
        )
    elif previous_doc:
        baseline_doc = previous_doc

    # Case 1: New Work Order (no trusted baseline).
    # Client-submitted captured flags are not trusted. Reject any
    # snapshot rows unconditionally - the server captures during validation.
    if not baseline_doc:
        if current_snapshot:
            frappe.throw(
                _(
                    "Wage snapshot rows must not be supplied directly on a new "
                    "Work Order. They are generated by the server during "
                    "configuration capture."
                )
            )
        return

    # Case 2: Existing Work Order or Amendment.
    # Compare current snapshot against baseline snapshot.
    baseline_snapshot = baseline_doc.get("operation_wage_snapshot") or []

    # Baseline had no snapshots but current one does: user-supplied rows
    # are rejected. Capture happens server-side.
    if not baseline_snapshot and current_snapshot:
        frappe.throw(
            _(
                "Wage snapshot rows must not be supplied directly. "
                "They are generated by the server during configuration "
                "capture."
            )
        )

    # Normalize baseline snapshot for comparison.
    # For amendments, map old operation names to new operation names.
    if amendment_mapping:
        normalized_baseline = _normalize_snapshot_operations(
            baseline_snapshot, amendment_mapping
        )
    else:
        normalized_baseline = baseline_snapshot

    if _serialize_snapshot(current_snapshot) != _serialize_snapshot(
        normalized_baseline
    ):
        frappe.throw(
            _("The captured Work Order wage snapshot cannot be modified.")
        )

    # Protect captured operation state fields against client modification.
    # Compare incoming operation fields with baseline values.
    current_operations = {op.name: op for op in doc.get("operations") or []}
    baseline_operations = {
        op.name: op for op in baseline_doc.get("operations") or []
    }

    for op_name, current_op in current_operations.items():
        baseline_op = baseline_operations.get(op_name)
        if not baseline_op:
            continue

        # Protect captured configuration state fields.
        protected_fields = [
            "bom_wage_configuration_captured",
            "bom_wage_configuration_type",
            "bom_wage_configuration_enabled",
            "bom_direct_wage_rate",
            "bom_direct_wage_component",
            "bom_direct_component_name",
            "bom_direct_expense_account",
        ]

        for field in protected_fields:
            current_val = current_op.get(field)
            baseline_val = baseline_op.get(field)

            if current_val != baseline_val:
                frappe.throw(
                    _(
                        "Captured wage configuration field '{0}' for operation "
                        "{1} cannot be modified."
                    ).format(
                        frappe.bold(field),
                        frappe.bold(op_name),
                    )
                )


def _normalize_snapshot_operations(snapshot_rows, amendment_mapping):
    """Return snapshot rows with operation references normalized through
    the amendment mapping (old operation name -> new operation name).
    """

    normalized = []

    for row in snapshot_rows or []:
        old_op = _row_field(row, "work_order_operation")
        new_op = amendment_mapping.get(old_op, old_op)

        normalized_row = {}
        for key in (
            "work_order_operation",
            "bom_operation",
            "wage_type",
            "operating_component",
            "component_name",
            "wage_rate",
            "expense_account",
            "configuration_source",
            "source_document",
        ):
            normalized_row[key] = _row_field(row, key)

        normalized_row["work_order_operation"] = new_op
        normalized.append(normalized_row)

    return normalized


def calculate_work_order_wages(doc, method=None):
    """Capture wage settings and calculate planned and actual wages.

    Amendment relinking runs before any configuration lookup so that copied
    wage rows reference the amended Work Order's new operation row names.
    """

    previous_doc = doc.get_doc_before_save() if hasattr(doc, "get_doc_before_save") else None

    # Determine the trusted baseline document for capture and immutability.
    # - Amendments: original document from amended_from (trusted source of
    #   copied captured configuration).
    # - Existing Work Orders: previous persisted document.
    # - New Work Orders: None (server captures fresh).
    trusted_baseline_doc = None

    # Amendment relinking: recopy child-table references to the new operation
    # row names before any wage calculation or configuration lookup.
    if doc.get("amended_from"):
        trusted_baseline_doc = frappe.get_doc("Work Order", doc.amended_from)
        mapping = build_amendment_operation_mapping(trusted_baseline_doc, doc)
        relink_wage_rows(doc, mapping)
    else:
        trusted_baseline_doc = previous_doc

    # Validate override and snapshot row associations before any
    # configuration lookup. Runs after amendment relinking when
    # amended_from is present.
    validate_wage_table_associations(doc)

    # Captured snapshots are immutable.
    validate_snapshot_immutability(doc, trusted_baseline_doc)

    capture_bom_wage_configuration(doc, trusted_baseline_doc)

    planned_wages = 0

    for operation in doc.get("operations") or []:
        target_qty = get_operation_target_qty(doc, operation)

        wage_rate = get_operation_wage_rate(
            operation,
            company=doc.company,
            work_order_doc=doc,
        )

        operation_planned_wages = flt(target_qty) * flt(wage_rate)

        operation.planned_wages_cost = flt(operation_planned_wages)

        planned_wages += operation_planned_wages

    doc.planned_wages_cost = flt(planned_wages)

    doc.actual_wages_cost = calculate_actual_work_order_wages(doc)
