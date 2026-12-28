
import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import flt


class JobCardWageComponentSnapshot(Document):
    def validate(self):
        self.validate_operating_component()
        self.validate_component_name()
        self.validate_wage_rate()
        self.validate_configuration_source()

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
                _("Snapshot component {0} must be classified as Labour.").format(
                    frappe.bold(self.operating_component)
                )
            )

    def validate_component_name(self):
        if not self.component_name:
            frappe.throw(_("Component Name Snapshot is required."))

    def validate_wage_rate(self):
        if flt(self.wage_rate) <= 0:
            frappe.throw(_("Wage Rate Per Piece must be greater than zero."))

    def validate_configuration_source(self):
        allowed_sources = ("Workstation", "Work Order Operation")

        if self.configuration_source not in allowed_sources:
            frappe.throw(_("Invalid Wage Configuration Source."))

        if not self.source_document:
            frappe.throw(_("Source Document is required."))
