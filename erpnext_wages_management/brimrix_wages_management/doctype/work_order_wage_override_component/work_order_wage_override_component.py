
import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class WorkOrderWageOverrideComponent(Document):
    def validate(self):
        self.validate_work_order_operation()
        self.validate_operating_component()
        self.validate_wage_rate()

    def validate_work_order_operation(self):
        if not self.work_order_operation:
            frappe.throw(_("Work Order Operation is required."))

    def validate_operating_component(self):
        if not self.operating_component:
            frappe.throw(_("Labour Component is required."))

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

    def validate_wage_rate(self):
        if flt(self.wage_rate) <= 0:
            frappe.throw(_("Wage Rate Per Piece must be greater than zero."))
