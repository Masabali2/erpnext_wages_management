from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


WAGE_METHOD_OPTIONS = "Per Piece\nPer Hour"


WAGE_CUSTOM_FIELDS = {
    "Workstation": [
        {
            "fieldname": "wage_configuration_section",
            "label": "Labour Wage Configuration",
            "fieldtype": "Section Break",
            "insert_after": "workstation_costs",
        },
        {
            "fieldname": "enable_wage_calculation",
            "label": "Enable Wage Calculation",
            "fieldtype": "Check",
            "default": "0",
            "insert_after": "wage_configuration_section",
        },
        {
            "fieldname": "default_wage_method",
            "label": "Default Wage Method",
            "fieldtype": "Select",
            "options": WAGE_METHOD_OPTIONS,
            "depends_on": "eval:doc.enable_wage_calculation",
            "insert_after": "enable_wage_calculation",
        },
        {
            "fieldname": "default_wage_rate",
            "label": "Default Wage Rate",
            "fieldtype": "Currency",
            "depends_on": "eval:doc.enable_wage_calculation",
            "insert_after": "default_wage_method",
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
            "label": "Override Workstation Wage Settings",
            "fieldtype": "Check",
            "default": "0",
            "insert_after": "operation_wage_section",
        },
        {
            "fieldname": "wage_method",
            "label": "Wage Method",
            "fieldtype": "Select",
            "options": WAGE_METHOD_OPTIONS,
            "depends_on": "eval:doc.override_workstation_wage_settings",
            "insert_after": "override_workstation_wage_settings",
        },
        {
            "fieldname": "wage_rate",
            "label": "Wage Rate",
            "fieldtype": "Currency",
            "depends_on": "eval:doc.override_workstation_wage_settings",
            "insert_after": "wage_method",
        },
    ],

    "Job Card": [
        {
            "fieldname": "labour_wage_section",
            "label": "Labour Wage Details",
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
            "fieldname": "wage_method",
            "label": "Wage Method",
            "fieldtype": "Select",
            "options": WAGE_METHOD_OPTIONS,
            "read_only": 1,
            "insert_after": "wage_calculation_enabled",
        },
        {
            "fieldname": "wage_rate",
            "label": "Wage Rate",
            "fieldtype": "Currency",
            "read_only": 1,
            "insert_after": "wage_method",
        },
        {
            "fieldname": "wage_quantity",
            "label": "Wage Quantity",
            "fieldtype": "Float",
            "read_only": 1,
            "insert_after": "wage_rate",
        },
        {
            "fieldname": "total_labour_wage",
            "label": "Total Labour Wage",
            "fieldtype": "Currency",
            "read_only": 1,
            "insert_after": "wage_quantity",
        },
        {
            "fieldname": "wage_configuration_source",
            "label": "Wage Configuration Source",
            "fieldtype": "Select",
            "options": "Workstation\nWork Order Operation",
            "read_only": 1,
            "insert_after": "total_labour_wage",
        },
        {
            "fieldname": "wage_calculation_details",
            "label": "Wage Calculation Details",
            "fieldtype": "Small Text",
            "read_only": 1,
            "insert_after": "wage_configuration_source",
        },
    ],
}


def create_wage_custom_fields():
    """Create or update the app's manufacturing wage custom fields."""
    create_custom_fields(WAGE_CUSTOM_FIELDS, update=True)
