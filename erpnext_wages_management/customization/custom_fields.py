
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields


WAGE_CUSTOM_FIELDS = {
    "Workstation Type": [
        {
            "fieldname": "labour_components_section",
            "label": "Labour Wage Defaults",
            "fieldtype": "Section Break",
            "insert_after": "workstation_costs",
        },
        {
            "fieldname": "labour_wage_components",
            "label": "Labour Components",
            "fieldtype": "Table",
            "options": "Workstation Wage Component",
            "insert_after": "labour_components_section",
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

    "Work Order Operation": [
        {
            "fieldname": "operation_wage_section",
            "label": "Labour Wage Override",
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
            "fieldname": "operation_labour_components",
            "label": "Operation Labour Components",
            "fieldtype": "Table",
            "options": "Work Order Operation Wage Component",
            "depends_on": "eval:doc.override_workstation_wage_settings",
            "insert_after": "override_workstation_wage_settings",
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
        "insert_after": "total_operating_cost",
    },
    {
        "fieldname": "planned_wages_cost",
        "label": "Planned Wages Cost",
        "fieldtype": "Currency",
        "read_only": 1,
        "insert_after": "wage_cost_section",
    },
    {
        "fieldname": "actual_wages_cost",
        "label": "Actual Wages Cost",
        "fieldtype": "Currency",
        "read_only": 1,
        "insert_after": "planned_wages_cost",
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
}


def create_wage_custom_fields():
    """Create or update the app's component-based wage custom fields."""
    create_custom_fields(WAGE_CUSTOM_FIELDS, update=True)
