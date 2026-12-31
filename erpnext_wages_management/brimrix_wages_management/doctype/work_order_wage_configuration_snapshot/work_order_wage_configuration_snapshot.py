
import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class WorkOrderWageConfigurationSnapshot(Document):
    def validate(self):
        self.validate_wage_type()
        self.validate_work_order_operation()
        self.validate_operating_component()
        self.validate_component_name()
        self.validate_wage_rate()
        self.validate_expense_account()
        self.validate_configuration_source()

    def validate_wage_type(self):
        if self.wage_type not in ("Component", "Direct"):
            frappe.throw(_("Invalid Wage Type."))

    def validate_work_order_operation(self):
        if not self.work_order_operation:
            frappe.throw(_("Work Order Operation is required."))

    def validate_operating_component(self):
        if self.wage_type == "Component" and not self.operating_component:
            frappe.throw(_("Labour Component is required for Component wages."))

        if self.operating_component:
            cost_type = frappe.db.get_value(
                "Workstation Operating Component",
                self.operating_component,
                "cost_type",
            )

            if cost_type != "Labour":
                frappe.throw(
                    _("Operating Component {0} must be classified as Labour.").format(
                        frappe.bold(self.operating_component)
                    )
                )

    def validate_component_name(self):
        if not self.component_name:
            frappe.throw(_("Component Name is required."))

    def validate_wage_rate(self):
        if flt(self.wage_rate) <= 0:
            frappe.throw(_("Wage Rate Per Piece must be greater than zero."))

    def validate_expense_account(self):
        if not self.expense_account:
            frappe.throw(_("Expense Account is required."))

        account = frappe.db.get_value(
            "Account",
            self.expense_account,
            ["company", "is_group", "root_type"],
            as_dict=True,
        )

        if not account:
            frappe.throw(_("Expense Account {0} does not exist.").format(
                frappe.bold(self.expense_account)
            ))

        if account.is_group:
            frappe.throw(
                _("Expense Account {0} must not be a Group Account.").format(
                    frappe.bold(self.expense_account)
                )
            )

        if account.root_type != "Expense":
            frappe.throw(
                _("Account {0} must have Expense as its Root Type.").format(
                    frappe.bold(self.expense_account)
                )
            )

    def validate_configuration_source(self):
        allowed_sources = (
            "Workstation",
            "Work Order Operation",
            "BOM Operation",
            "Components",
        )

        if self.configuration_source not in allowed_sources:
            frappe.throw(_("Invalid Wage Configuration Source."))

        if not self.source_document:
            frappe.throw(_("Source Document is required."))
