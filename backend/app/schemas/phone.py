"""The phone-number rules of the API. Flutter mirrors them in phone_number_field.dart.

Mobile: 05 and 8 digits. Landline: a Palestinian area code (02, 04, 08, 09) and
7 digits. Nothing is trimmed or converted: a number is valid as sent or refused.
"""

import re
from typing import Annotated

from pydantic import AfterValidator, Field
from pydantic_core import PydanticCustomError


MOBILE_PATTERN = r"^05[0-9]{8}$"
LANDLINE_PATTERN = r"^0[2489][0-9]{7}$"

MOBILE_MESSAGE = (
    "رقم المحمول يجب أن يبدأ بـ 05 ويتكون من 10 أرقام فقط، مثال: 0591234567"
)
LANDLINE_MESSAGE = (
    "رقم الهاتف الأرضي يجب أن يبدأ بـ 02 أو 04 أو 08 أو 09 "
    "ويتكون من 9 أرقام فقط، مثال: 022345678"
)
MOBILE_OR_LANDLINE_MESSAGE = (
    "أدخل رقم محمول من 10 أرقام يبدأ بـ 05، أو رقمًا أرضيًا من 9 أرقام "
    "يبدأ بـ 02 أو 04 أو 08 أو 09، مثال: 0591234567 أو 022345678"
)


def _phone_type(pattern: str, message: str, example: str):
    compiled = re.compile(pattern)

    def validate(value: str) -> str:
        if not compiled.fullmatch(value):
            raise PydanticCustomError("phone_number_invalid", message)
        return value

    return Annotated[
        str,
        AfterValidator(validate),
        Field(json_schema_extra={"pattern": pattern, "example": example}),
    ]


MobilePhone = _phone_type(MOBILE_PATTERN, MOBILE_MESSAGE, "0591234567")
LandlinePhone = _phone_type(LANDLINE_PATTERN, LANDLINE_MESSAGE, "022345678")
MobileOrLandlinePhone = _phone_type(
    f"{MOBILE_PATTERN}|{LANDLINE_PATTERN}", MOBILE_OR_LANDLINE_MESSAGE, "022345678"
)
