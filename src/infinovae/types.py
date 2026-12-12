"""The contract's named schemas, as ``TypedDict``s: ``from infinovae.types import Invoice``.

The types of one operation (its body, query and answer) are in the generated
module of its Infinovae module: ``from infinovae._generated.invoice import
InvoiceValidateBody``.
"""

from ._generated._schemas import *  # noqa: F403
from ._generated._schemas import __all__ as __all__  # noqa: PLC0414
