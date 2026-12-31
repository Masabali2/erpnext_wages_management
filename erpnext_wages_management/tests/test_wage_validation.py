
import sys
import types
import unittest
from types import SimpleNamespace

# Provide a minimal Frappe mock when running outside a Frappe environment.
try:
    import frappe
except ModuleNotFoundError:
    frappe = types.ModuleType("frappe")
    frappe.__path__ = []
    sys.modules["frappe"] = frappe

if not hasattr(frappe, "throw"):
    frappe.throw = lambda message: (_ for _ in ()).throw(
        ValueError(message)
    )

frappe._ = lambda message: message
frappe.bold = lambda value: value


import erpnext_wages_management.manufacturing.workstation as workstation_module


# Mock frappe.utils.
frappe_utils = types.ModuleType("frappe.utils")
frappe_utils.flt = lambda value: float(value or 0)
sys.modules["frappe.utils"] = frappe_utils


# Mock frappe.db.
class FakeDB:

    component_types = {
        "Stitching": "Labour",
        "Cutting": "Labour",
        "Electricity": "Machine",
    }

    accounts = {
        "Stitching Expense - B": {
            "company": "Brimrix",
            "is_group": 0,
            "root_type": "Expense",
        },
        "Cutting Expense - B": {
            "company": "Brimrix",
            "is_group": 0,
            "root_type": "Expense",
        },
        "General Expense - B": {
            "company": "Brimrix",
            "is_group": 0,
            "root_type": "Expense",
        },
    }

    @classmethod
    def get_value(cls, doctype, name, fieldname=None, as_dict=False, **kwargs):
        if doctype == "Workstation Operating Component":
            if fieldname == "cost_type":
                return cls.component_types.get(name)
            return None

        if doctype == "Account":
            if as_dict:
                acc = cls.accounts.get(name)
                if acc:
                    return SimpleNamespace(**acc)
                return None
            return cls.accounts.get(name, {}).get(fieldname) if fieldname else None

        return None

    @staticmethod
    def sql(*args, **kwargs):
        return []


# Always use this test file's database mock.
frappe.db = FakeDB()
workstation_module.frappe.db = FakeDB()


from erpnext_wages_management.manufacturing.workstation import (
    validate_wage_configuration as validate_workstation,
)


class FakeDoc(SimpleNamespace):

    def get(self, fieldname):
        return getattr(self, fieldname, None)


def make_component(name="Stitching", rate=35):
    return SimpleNamespace(
        operating_component=name,
        wage_rate=rate,
    )


class TestWorkstationWageValidation(unittest.TestCase):

    def setUp(self):
        FakeDB.component_types = {
            "Stitching": "Labour",
            "Cutting": "Labour",
            "Electricity": "Machine",
        }

    def test_empty_configuration_is_allowed(self):
        doc = FakeDoc(labour_wage_components=[])

        validate_workstation(doc)

    def test_valid_labour_component_is_allowed(self):
        doc = FakeDoc(
            labour_wage_components=[
                make_component("Stitching", 35),
                make_component("Cutting", 15),
            ]
        )

        validate_workstation(doc)

    def test_missing_component_is_rejected(self):
        doc = FakeDoc(
            labour_wage_components=[
                make_component(None, 35)
            ]
        )

        with self.assertRaises(ValueError):
            validate_workstation(doc)

    def test_duplicate_component_is_rejected(self):
        doc = FakeDoc(
            labour_wage_components=[
                make_component("Stitching", 35),
                make_component("Stitching", 40),
            ]
        )

        with self.assertRaises(ValueError):
            validate_workstation(doc)

    def test_machine_component_is_rejected(self):
        doc = FakeDoc(
            labour_wage_components=[
                make_component("Electricity", 35)
            ]
        )

        with self.assertRaises(ValueError):
            validate_workstation(doc)

    def test_zero_rate_is_rejected(self):
        doc = FakeDoc(
            labour_wage_components=[
                make_component("Stitching", 0)
            ]
        )

        with self.assertRaises(ValueError):
            validate_workstation(doc)

    def test_negative_rate_is_rejected(self):
        doc = FakeDoc(
            labour_wage_components=[
                make_component("Stitching", -10)
            ]
        )

        with self.assertRaises(ValueError):
            validate_workstation(doc)


if __name__ == "__main__":
    unittest.main()
