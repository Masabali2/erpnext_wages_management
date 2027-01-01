
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


WAGE_CUSTOM_FIELDS = {
    "Workstation Type": [
        {
            "fieldname": "labour_components_section",
            "label": "Labour Wage Defaults",
            "fieldtype": "Section Break",
            "insert_after": "workstation_type",
        },
        {
            "fieldname": "labour_wage_components",
            "label": "Labour Components",
            "fieldtype": "Table",
            "options": "Workstation Wage Component",
            "insert_after": "labour_components_section",
        },
        {
            "fieldname": "net_wages_cost",
            "label": "Net Wages Cost",
            "fieldtype": "Currency",
            "read_only": 1,
            "insert_after": "labour_wage_components",
        },
    ],

    "Workstation Operating Component": [
        {
            "fieldname": "cost_type",
            "label": "Cost Type",
            "fieldtype": "Select",
            "options": "Machine\nLabour",
            "default": "Machine",
            "reqd": 1,
            "insert_after": "component_name",
        },
    ],

    "Workstation": [
        {
            "fieldname": "labour_components_section",
            "label": "Labour Wage Configuration",
            "fieldtype": "Section Break",
            "insert_after": "workstation_costs",
        },
        {
            "fieldname": "net_wages_cost",
            "label": "Net Wages Cost",
            "fieldtype": "Currency",
            "read_only": 1,
            "insert_after": "hour_rate",
        },
        {
            "fieldname": "labour_wage_components",
            "label": "Labour Components",
            "fieldtype": "Table",
            "options": "Workstation Wage Component",
            "insert_after": "labour_components_section",
        },
    ],

    "BOM Operation": [
        {
            "fieldname": "bom_labour_wage_section",
            "label": "Wage Cost",
            "fieldtype": "Section Break",
            "insert_after": "base_operating_cost",
        },
        {
            "fieldname": "use_direct_bom_wage_cost",
            "label": "Use Wage cost",
            "fieldtype": "Check",
            "default": "0",
            "insert_after": "bom_labour_wage_section",
        },
        {
            "fieldname": "bom_wage_rate",
            "label": "Wage Rate Per Piece",
            "fieldtype": "Currency",
            "depends_on": "eval:doc.use_direct_bom_wage_cost",
            "insert_after": "use_direct_bom_wage_cost",
        },
        {
            "fieldname": "bom_wage_component",
            "label": "Labour Component",
            "fieldtype": "Link",
            "options": "Workstation Operating Component",
            "depends_on": "eval:doc.use_direct_bom_wage_cost",
            "insert_after": "bom_wage_rate",
        },
        {
            "fieldname": "use_bom_labour_wage_configuration",
            "label": "Use BOM Labour Wage Configuration",
            "fieldtype": "Check",
            "default": "0",
            "hidden": 1,
            "insert_after": "bom_wage_rate",
        },
        {
            "fieldname": "planned_wages_cost",
            "label": "Planned Wages Cost",
            "fieldtype": "Currency",
            "read_only": 1,
            "in_list_view": 0,
            "insert_after": "use_bom_labour_wage_configuration",
        },
    ],

    "BOM": [
        {
            "fieldname": "planned_wages_cost",
            "label": "Planned Wages Cost",
            "fieldtype": "Currency",
            "read_only": 1,
            "insert_after": "total_cost",
        },
    ],

    "Work Order Operation": [
        {
            "fieldname": "operation_wage_section",
            "label": "Labour Wage Configuration",
            "fieldtype": "Section Break",
            "insert_after": "planned_operating_cost",
        },
        {
            "fieldname": "override_workstation_wage_settings",
            "label": "Override Workstation Labour Components",
            "fieldtype": "Check",
            "default": "0",
            "insert_after": "operation_wage_section",
        },
        {
            "fieldname": "bom_wage_configuration_captured",
            "label": "BOM Wage Configuration Captured",
            "fieldtype": "Check",
            "default": "0",
            "hidden": 1,
            "read_only": 1,
            "insert_after": "override_workstation_wage_settings",
        },
        {
            "fieldname": "bom_wage_configuration_type",
            "label": "BOM Wage Configuration Type",
            "fieldtype": "Select",
            "options": "Disabled\nDirect\nWorkstation\nComponents\nWork Order Operation",
            "default": "Disabled",
            "hidden": 1,
            "read_only": 1,
            "insert_after": "bom_wage_configuration_captured",
        },
        {
            "fieldname": "bom_direct_wage_rate",
            "label": "Captured BOM Wage Rate",
            "fieldtype": "Currency",
            "hidden": 1,
            "read_only": 1,
            "insert_after": "bom_wage_configuration_type",
        },
        {
            "fieldname": "bom_direct_wage_component",
            "label": "Captured BOM Labour Component",
            "fieldtype": "Link",
            "options": "Workstation Operating Component",
            "hidden": 1,
            "read_only": 1,
            "insert_after": "bom_direct_wage_rate",
        },
        {
            "fieldname": "bom_direct_component_name",
            "label": "Captured BOM Component Name",
            "fieldtype": "Data",
            "hidden": 1,
            "read_only": 1,
            "insert_after": "bom_direct_wage_component",
        },
        {
            "fieldname": "bom_direct_expense_account",
            "label": "Captured BOM Wage Expense Account",
            "fieldtype": "Link",
            "options": "Account",
            "hidden": 1,
            "read_only": 1,
            "insert_after": "bom_direct_wage_rate",
        },
        {
            "fieldname": "bom_wage_configuration_enabled",
            "label": "BOM Wage Configuration Enabled",
            "fieldtype": "Check",
            "default": "0",
            "hidden": 1,
            "read_only": 1,
            "insert_after": "bom_direct_expense_account",
        },
        {
            "fieldname": "planned_wages_cost",
            "label": "Planned Wages Cost",
            "fieldtype": "Currency",
            "read_only": 1,
            "in_list_view": 0,
            "insert_after": "bom_wage_configuration_enabled",
        },
    ],

    "Landed Cost Taxes and Charges": [
        {
            "fieldname": "has_labour_wage_cost",
            "label": "Has Labour Wage Cost",
            "fieldtype": "Check",
            "default": "0",
            "hidden": 1,
            "read_only": 1,
            "insert_after": "has_operating_cost",
        },
    ],

    "Work Order": [
        {
            "fieldname": "wage_cost_section",
            "label": "Labour Wages Cost",
            "fieldtype": "Section Break",
            "insert_after": "lead_time",
        },
        {
            "fieldname": "planned_wages_cost",
            "label": "Planned Wages Cost",
            "fieldtype": "Currency",
            "read_only": 1,
            "insert_after": "wage_cost_section",
        },
        {
            "fieldname": "sub_assembly_planned_wages_cost",
            "label": "Sub-Assembly Planned Wages Cost",
            "fieldtype": "Currency",
            "read_only": 1,
            "insert_after": "planned_wages_cost",
        },
        {
            "fieldname": "actual_wages_cost",
            "label": "Actual Wages Cost",
            "fieldtype": "Currency",
            "read_only": 1,
            "insert_after": "sub_assembly_planned_wages_cost",
        },
        {
            "fieldname": "sub_assembly_actual_wages_cost",
            "label": "Sub-Assembly Actual Wages Cost",
            "fieldtype": "Currency",
            "read_only": 1,
            "insert_after": "actual_wages_cost",
        },
        {
            "fieldname": "operation_wage_overrides",
            "label": "Operation Wage Overrides",
            "fieldtype": "Table",
            "options": "Work Order Wage Override Component",
            "insert_after": "actual_wages_cost",
        },
        {
            "fieldname": "operation_wage_snapshot",
            "label": "Operation Wage Snapshot",
            "fieldtype": "Table",
            "options": "Work Order Wage Configuration Snapshot",
            "read_only": 1,
            "insert_after": "operation_wage_overrides",
        },
    ],

    "Job Card": [
        {
            "fieldname": "labour_wage_section",
            "label": "Labour Wage Snapshot",
            "fieldtype": "Section Break",
            "insert_after": "hour_rate",
        },
        {
            "fieldname": "wage_calculation_enabled",
            "label": "Wage Calculation Enabled",
            "fieldtype": "Check",
            "read_only": 1,
            "insert_after": "labour_wage_section",
        },
        {
            "fieldname": "wage_configuration_captured",
            "label": "Wage Configuration Captured",
            "fieldtype": "Check",
            "default": "0",
            "hidden": 1,
            "read_only": 1,
            "insert_after": "wage_calculation_enabled",
        },
        {
            "fieldname": "wage_component_snapshot",
            "label": "Labour Component Snapshot",
            "fieldtype": "Table",
            "options": "Job Card Wage Component Snapshot",
            "read_only": 1,
            "insert_after": "wage_configuration_captured",
        },
        {
            "fieldname": "wage_configuration_source",
            "label": "Wage Configuration Source",
            "fieldtype": "Data",
            "read_only": 1,
            "insert_after": "wage_component_snapshot",
        },
        {
            "fieldname": "wage_quantity",
            "label": "Wage Quantity",
            "fieldtype": "Float",
            "read_only": 1,
            "insert_after": "wage_configuration_source",
        },
        {
            "fieldname": "total_labour_wage",
            "label": "Total Labour Wage",
            "fieldtype": "Currency",
            "read_only": 1,
            "insert_after": "wage_quantity",
        },
        {
            "fieldname": "wage_calculation_details",
            "label": "Wage Calculation Details",
            "fieldtype": "Small Text",
            "read_only": 1,
            "insert_after": "total_labour_wage",
        },
    ],

    "Production Plan Item": [
        {
            "fieldname": "disable_automatic_multi_level_bom",
            "label": "Disable Automatic Multi-Level BOM",
            "fieldtype": "Check",
            "default": "0",
            "insert_after": "include_exploded_items",
            "description": "Prevent automatic enabling of exploded Sub-Assembly operations for this item.",
        },
    ],
}


def create_wage_custom_fields():
    """Create or update the app's component-based wage custom fields."""

    create_custom_fields(WAGE_CUSTOM_FIELDS, update=True)
