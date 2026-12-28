
from frappe.utils import flt


def calculate_labour_wage(
    wage_configuration,
    completed_qty=0,
):
    """
    Calculate individual labour component wages using completed quantity.
    Machine operating costs are calculated separately by ERPNext.
    """

    result = {
        "enabled": False,
        "quantity": flt(completed_qty),
        "total_labour_wage": 0,
        "components": [],
        "details": "Wage calculation is disabled.",
    }

    if not wage_configuration or not wage_configuration.get("enabled"):
        return result

    quantity = max(0, flt(completed_qty))
    total_labour_wage = 0
    component_results = []

    for component in wage_configuration.get("components") or []:
        component_name = component.get("operating_component")
        rate = flt(component.get("wage_rate"))

        if not component_name or rate <= 0:
            continue

        component_total = quantity * rate
        total_labour_wage += component_total

        component_results.append({
            "operating_component": component_name,
            "wage_rate": rate,
            "quantity": quantity,
            "total_wage": component_total,
        })

    return {
        "enabled": bool(component_results),
        "quantity": quantity,
        "total_labour_wage": total_labour_wage,
        "components": component_results,
        "details": (
            f"{len(component_results)} labour components × "
            f"{quantity} pieces = {total_labour_wage}"
        ),
    }
