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