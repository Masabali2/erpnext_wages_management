
import sys
import types
import unittest


# ---------------------------------------------------------
# Minimal Frappe utilities mock
# ---------------------------------------------------------

try:
    from frappe.utils import flt
except ModuleNotFoundError:
    if "frappe" not in sys.modules:
        frappe = types.ModuleType("frappe")
        frappe.__path__ = []
        sys.modules["frappe"] = frappe

    frappe_utils = types.ModuleType("frappe.utils")
    frappe_utils.flt = lambda value: float(value or 0)
    sys.modules["frappe.utils"] = frappe_utils


from erpnext_wages_management.services.wage_calculation import (
    calculate_labour_wage,
)


# ---------------------------------------------------------
# Component-based wage calculation tests
# ---------------------------------------------------------

class TestComponentWageCalculation(unittest.TestCase):

    def test_multiple_labour_components(self):
        configuration = {
            "enabled": True,
            "components": [
                {"operating_component": "Stitching", "wage_rate": 35},
                {"operating_component": "Cutting", "wage_rate": 15},
                {
                    "operating_component": "Quality Inspection",
                    "wage_rate": 10,
                },
            ],
        }

        result = calculate_labour_wage(
            configuration,
            completed_qty=500,
        )

        self.assertTrue(result["enabled"])
        self.assertEqual(result["quantity"], 500)
        self.assertEqual(result["total_labour_wage"], 30000)
        self.assertEqual(len(result["components"]), 3)

    def test_individual_component_wage_calculation(self):
        configuration = {
            "enabled": True,
            "components": [
                {"operating_component": "Stitching", "wage_rate": 35},
                {"operating_component": "Cutting", "wage_rate": 15},
            ],
        }

        result = calculate_labour_wage(
            configuration,
            completed_qty=200,
        )

        self.assertEqual(result["components"][0]["total_wage"], 7000)
        self.assertEqual(result["components"][1]["total_wage"], 3000)
        self.assertEqual(result["total_labour_wage"], 10000)

    def test_decimal_component_wage_rate(self):
        result = calculate_labour_wage(
            {
                "enabled": True,
                "components": [
                    {
                        "operating_component": "Stitching",
                        "wage_rate": 12.50,
                    },
                ],
            },
            completed_qty=100,
        )

        self.assertEqual(result["total_labour_wage"], 1250)

    def test_invalid_component_is_skipped(self):
        result = calculate_labour_wage(
            {
                "enabled": True,
                "components": [
                    {"operating_component": "Stitching", "wage_rate": 35},
                    {"operating_component": "Cutting", "wage_rate": 0},
                    {"operating_component": None, "wage_rate": 20},
                ],
            },
            completed_qty=100,
        )

        self.assertEqual(len(result["components"]), 1)
        self.assertEqual(result["total_labour_wage"], 3500)

    def test_empty_component_list(self):
        result = calculate_labour_wage(
            {
                "enabled": True,
                "components": [],
            },
            completed_qty=500,
        )

        self.assertFalse(result["enabled"])
        self.assertEqual(result["total_labour_wage"], 0)
        self.assertEqual(result["components"], [])


# ---------------------------------------------------------
# Direct BOM wage calculation tests
# ---------------------------------------------------------

class TestDirectWageCalculation(unittest.TestCase):

    def test_direct_wage_calculation(self):
        result = calculate_labour_wage(
            {
                "enabled": True,
                "wage_type": "Direct",
                "direct_wage_rate": 70,
                "components": [],
            },
            completed_qty=500,
        )

        self.assertTrue(result["enabled"])
        self.assertEqual(result["quantity"], 500)
        self.assertEqual(result["total_labour_wage"], 35000)
        self.assertEqual(len(result["components"]), 1)

        self.assertEqual(
            result["components"][0]["wage_type"],
            "Direct",
        )
        self.assertEqual(
            result["components"][0]["wage_rate"],
            70,
        )
        self.assertEqual(
            result["components"][0]["quantity"],
            500,
        )
        self.assertEqual(
            result["components"][0]["total_wage"],
            35000,
        )

    def test_direct_wage_with_optional_component(self):
        # The calculation service uses the direct rate only.
        # Component identity and account are stored in the snapshot.
        result = calculate_labour_wage(
            {
                "enabled": True,
                "wage_type": "Direct",
                "direct_wage_rate": 80,
                "operating_component": "Stitching",
                "components": [],
            },
            completed_qty=250,
        )

        self.assertEqual(result["total_labour_wage"], 20000)
        self.assertEqual(result["components"][0]["wage_rate"], 80)

    def test_direct_wage_without_component(self):
        result = calculate_labour_wage(
            {
                "enabled": True,
                "wage_type": "Direct",
                "direct_wage_rate": 80,
                "operating_component": None,
                "components": [],
            },
            completed_qty=250,
        )

        self.assertTrue(result["enabled"])
        self.assertEqual(result["total_labour_wage"], 20000)

    def test_direct_wage_does_not_combine_component_rates(self):
        result = calculate_labour_wage(
            {
                "enabled": True,
                "wage_type": "Direct",
                "direct_wage_rate": 70,
                "components": [
                    {
                        "operating_component": "Stitching",
                        "wage_rate": 35,
                    },
                ],
            },
            completed_qty=100,
        )

        self.assertEqual(result["total_labour_wage"], 7000)
        self.assertEqual(len(result["components"]), 1)
        self.assertEqual(
            result["components"][0]["wage_type"],
            "Direct",
        )

    def test_direct_wage_with_decimal_rate(self):
        result = calculate_labour_wage(
            {
                "enabled": True,
                "wage_type": "Direct",
                "direct_wage_rate": 12.50,
                "components": [],
            },
            completed_qty=100,
        )

        self.assertEqual(result["total_labour_wage"], 1250)

    def test_direct_wage_with_zero_rate_is_disabled(self):
        result = calculate_labour_wage(
            {
                "enabled": True,
                "wage_type": "Direct",
                "direct_wage_rate": 0,
                "components": [],
            },
            completed_qty=100,
        )

        self.assertFalse(result["enabled"])
        self.assertEqual(result["total_labour_wage"], 0)
        self.assertEqual(result["components"], [])

    def test_direct_wage_with_negative_rate_is_disabled(self):
        result = calculate_labour_wage(
            {
                "enabled": True,
                "wage_type": "Direct",
                "direct_wage_rate": -10,
                "components": [],
            },
            completed_qty=100,
        )

        self.assertFalse(result["enabled"])
        self.assertEqual(result["total_labour_wage"], 0)

    def test_direct_wage_with_zero_quantity(self):
        result = calculate_labour_wage(
            {
                "enabled": True,
                "wage_type": "Direct",
                "direct_wage_rate": 70,
                "components": [],
            },
            completed_qty=0,
        )

        self.assertTrue(result["enabled"])
        self.assertEqual(result["quantity"], 0)
        self.assertEqual(result["total_labour_wage"], 0)

    def test_direct_wage_with_negative_quantity(self):
        result = calculate_labour_wage(
            {
                "enabled": True,
                "wage_type": "Direct",
                "direct_wage_rate": 70,
                "components": [],
            },
            completed_qty=-100,
        )

        self.assertEqual(result["quantity"], 0)
        self.assertEqual(result["total_labour_wage"], 0)


# ---------------------------------------------------------
# General validation and quantity tests
# ---------------------------------------------------------

class TestWageCalculationGeneral(unittest.TestCase):

    def test_disabled_configuration(self):
        result = calculate_labour_wage(
            {
                "enabled": False,
                "components": [],
            },
            completed_qty=500,
        )

        self.assertFalse(result["enabled"])
        self.assertEqual(result["total_labour_wage"], 0)
        self.assertEqual(result["components"], [])

    def test_zero_completed_quantity(self):
        result = calculate_labour_wage(
            {
                "enabled": True,
                "components": [
                    {
                        "operating_component": "Stitching",
                        "wage_rate": 35,
                    },
                ],
            },
            completed_qty=0,
        )

        self.assertEqual(result["quantity"], 0)
        self.assertEqual(result["total_labour_wage"], 0)

    def test_negative_quantity_is_clamped_to_zero(self):
        result = calculate_labour_wage(
            {
                "enabled": True,
                "components": [
                    {
                        "operating_component": "Stitching",
                        "wage_rate": 35,
                    },
                ],
            },
            completed_qty=-100,
        )

        self.assertEqual(result["quantity"], 0)
        self.assertEqual(result["total_labour_wage"], 0)

    def test_none_configuration(self):
        result = calculate_labour_wage(
            None,
            completed_qty=100,
        )

        self.assertFalse(result["enabled"])
        self.assertEqual(result["total_labour_wage"], 0)
        self.assertEqual(result["components"], [])


if __name__ == "__main__":
    unittest.main()
