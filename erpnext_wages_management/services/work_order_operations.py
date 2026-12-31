
import frappe
from frappe import _


def get_operation_by_name(doc, operation_row_name):
    """Return the Work Order Operation child row matching operation_row_name.

    Raises a validation error when no such row exists on the document.
    """

    for operation in doc.get("operations") or []:
        if operation.name == operation_row_name:
            return operation

    frappe.throw(
        _(
            "Work Order Operation {0} does not belong to Work Order {1}."
        ).format(
            frappe.bold(operation_row_name),
            frappe.bold(doc.name or "<unsaved>"),
        )
    )


def verify_operation_belongs(doc, operation_row_name):
    """Verify that operation_row_name is a child row of the current Work Order."""

    get_operation_by_name(doc, operation_row_name)
    return True


def operation_row_names(doc):
    """Return the set of Work Order Operation child-row names on the document."""

    return {
        operation.name
        for operation in doc.get("operations") or []
        if operation.name
    }


def _row_field(row, fieldname):
    if hasattr(row, "get"):
        return row.get(fieldname)
    return getattr(row, fieldname, None)


def find_override_rows(doc, operation_row_name):
    """Return override rows associated with the given operation."""

    return [
        row
        for row in doc.get("operation_wage_overrides") or []
        if _row_field(row, "work_order_operation") == operation_row_name
    ]


def find_snapshot_rows(doc, operation_row_name):
    """Return snapshot rows associated with the given operation."""

    return [
        row
        for row in doc.get("operation_wage_snapshot") or []
        if _row_field(row, "work_order_operation") == operation_row_name
    ]


def validate_snapshot_rows(doc):
    """Validate every snapshot row on the Work Order parent table.

    Rejects missing operation references and references belonging to another
    Work Order. Does not modify any snapshot values or delete any rows.
    """

    operation_names = operation_row_names(doc)

    for row in doc.get("operation_wage_snapshot") or []:
        operation_name = _row_field(row, "work_order_operation")

        if not operation_name:
            frappe.throw(
                _("Work Order Operation is required for every wage snapshot row.")
            )

        if operation_name not in operation_names:
            frappe.throw(
                _(
                    "Wage snapshot references Work Order Operation {0} which is "
                    "not part of Work Order {1}."
                ).format(
                    frappe.bold(operation_name),
                    frappe.bold(doc.name or "<unsaved>"),
                )
            )


def _operation_match_key(operation):
    """Stable identity key for a Work Order Operation row.

    BOM-derived operations use bom_operation plus BOM and operation identity.
    Manual operations fall back to their preserved data fields.
    """

    bom_operation = _row_field(operation, "bom_operation")
    if bom_operation:
        return ("bom", bom_operation, _row_field(operation, "bom"), _row_field(operation, "operation"))

    return (
        "manual",
        _row_field(operation, "operation"),
        _row_field(operation, "workstation"),
        _row_field(operation, "sequence_id"),
    )


def build_amendment_operation_mapping(original_doc, amended_doc):
    """Build old operation row name -> new operation row name mapping.

    Matches corresponding operations between the original and amended Work
    Order. BOM-derived operations are matched by bom_operation, BOM identity
    and operation identity. Manual operations are matched deterministically by
    their preserved data fields.

    Raises a validation error when the relationship cannot be established
    unambiguously.
    """

    original_operations = original_doc.get("operations") or []
    amended_operations = amended_doc.get("operations") or []

    mapping = {}
    used_new_names = set()

    for original in original_operations:
        original_name = _row_field(original, "name")
        key = _operation_match_key(original)

        candidates = [
            amended
            for amended in amended_operations
            if _operation_match_key(amended) == key
        ]

        if not candidates:
            frappe.throw(
                _(
                    "Could not find a matching Work Order Operation for original "
                    "operation {0} in the amended Work Order."
                ).format(frappe.bold(original_name))
            )

        if len(candidates) > 1:
            frappe.throw(
                _(
                    "Ambiguous operation mapping for original operation {0}: "
                    "multiple amended operations match the same identity."
                ).format(frappe.bold(original_name))
            )

        amended = candidates[0]
        amended_name = _row_field(amended, "name")

        if amended_name in used_new_names:
            frappe.throw(
                _(
                    "Conflicting amendment mapping: original operation {0} and "
                    "another operation both map to amended operation {1}."
                ).format(
                    frappe.bold(original_name),
                    frappe.bold(amended_name),
                )
            )

        mapping[original_name] = amended_name
        used_new_names.add(amended_name)

    return mapping


def relink_wage_rows(doc, mapping):
    """Relink copied override and snapshot rows to amended operation row names.

    mapping: old operation row name -> new operation row name.

    Raises a validation error when a copied wage row references an operation
    that has no matching amended operation.
    """

    for table in ("operation_wage_overrides", "operation_wage_snapshot"):
        for row in doc.get(table) or []:
            old_name = _row_field(row, "work_order_operation")
            if not old_name:
                continue

            if old_name in mapping:
                if hasattr(row, "work_order_operation"):
                    row.work_order_operation = mapping[old_name]
                else:
                    row["work_order_operation"] = mapping[old_name]
            elif old_name in operation_row_names(doc):
                # Already relinked (idempotent re-validation) or already points
                # at a current operation row.
                continue
            else:
                frappe.throw(
                    _(
                        "Wage configuration row references Work Order Operation "
                        "{0} which has no matching operation in the amended "
                        "Work Order."
                    ).format(frappe.bold(old_name))
                )
