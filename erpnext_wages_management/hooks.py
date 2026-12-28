app_name = "erpnext_wages_management"
app_title = "Brimrix Wages Management"
app_publisher = "Brimrix"
app_description = "Labour wage management for ERPNext manufacturing operations"
app_email = ""
app_license = "Proprietary"

# Keep this app's module out of the Desk navigation.
# Its functionality is integrated into ERPNext Manufacturing.
code_only_modules = {
    "Brimrix Wages Management": ["Manufacturing"]
}

after_install = "erpnext_wages_management.customization.custom_fields.create_wage_custom_fields"

after_migrate = "erpnext_wages_management.customization.custom_fields.create_wage_custom_fields"


doc_events = {
   
    "Workstation": {
        "before_save": "erpnext_wages_management.manufacturing.workstation.copy_labour_defaults_from_workstation_type",
        "validate": "erpnext_wages_management.manufacturing.workstation.validate_wage_configuration",
    },
    "Work Order Operation": {
        "validate": "erpnext_wages_management.manufacturing.work_order_operation.validate_wage_configuration",
    },
    "Job Card": {
        "validate": "erpnext_wages_management.manufacturing.job_card.capture_wage_configuration",
        "before_save": "erpnext_wages_management.manufacturing.job_card.calculate_wage_before_save",
        "before_submit": "erpnext_wages_management.manufacturing.job_card.calculate_wage_before_submit",
    },
}