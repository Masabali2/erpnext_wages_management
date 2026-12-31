
import frappe
from frappe import _


def execute():
    """Delete the nested wage Table Custom Fields replaced by parent-level tables.

    Stops with a clear error if any nested wage rows still exist, so historical
    data is never silently destroyed by the migration.
    """

    nested_fields = [
        ("BOM Operation", "bom_labour_wage_components"),
        ("Work Order Operation", "operation_labour_components"),
        ("Work Order Operation", "bom_labour_wage_components"),
    ]

    for doctype, fieldname in nested_fields:
        child_table = frappe.db.get_value(
            "Custom Field",
            {"dt": doctype, "fieldname": fieldname},
            "options",
        )

        if child_table and frappe.db.exists(child_table):
            row_count = frappe.db.count(
                child_table,
                {"parenttype": doctype, "parentfield": fieldname},
            )

            if row_count:
                frappe.throw(
                    _(
                        "Cannot delete {0}.{1}: {2} nested wage row(s) still exist. "
                        "Archive or convert the nested rows before applying this patch."
                    ).format(
                        frappe.bold(doctype),
                        frappe.bold(fieldname),
                        row_count,
                    )
                )

        custom_field = frappe.db.get_value(
            "Custom Field",
            {"dt": doctype, "fieldname": fieldname},
            "name",
        )

        if custom_field:
            frappe.delete_doc("Custom Field", custom_field)
