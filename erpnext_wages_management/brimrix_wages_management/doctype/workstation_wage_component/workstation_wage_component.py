
import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class WorkstationWageComponent(Document):
    def validate(self):
        self.validate_operating_component()
        self.validate_wage_rate()

    def validate_operating_component(self):
        if not self.operating_component:
            frappe.throw(_("Labour Component is required."))

        cost_type = frappe.db.get_value(
            "Workstation Operating Component",
            self.operating_component,
            "cost_type",
        )

        if not cost_type:
            frappe.throw(
                _("Operating Component {0} does not have a Cost Type configured.").format(
                    frappe.bold(self.operating_component)
                )
            )

        if cost_type != "Labour":
            frappe.throw(
                _("Operating Component {0} is classified as {1}, not Labour.").format(
                    frappe.bold(self.operating_component),
                    frappe.bold(cost_type),
                )
            )

    def validate_wage_rate(self):
        if flt(self.wage_rate) <= 0:
            frappe.throw(_("Wage Rate Per Piece must be greater than zero."))
