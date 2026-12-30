
from erpnext_wages_management.services.wage_validation import (
    validate_labour_components,
)


def validate_wage_configuration(doc, method=None):
    """Validate BOM-specific labour wage configuration."""

    # When disabled, Workstation defaults remain the fallback.
    if not doc.use_bom_labour_wage_configuration:
        return

    # An enabled BOM configuration must contain its complete component list.
    validate_labour_components(
        doc.get("bom_labour_wage_components") or [],
        require_components=True,
    )
