"""Request validation shared by create and edit routes."""
from datetime import date
from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=150)]
ShortText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=150)]
Money = Annotated[Decimal, Field(ge=0, max_digits=10, decimal_places=2)]
PositiveId = Annotated[int, Field(gt=0)]


class InputModel(BaseModel):
    # Reject pharmacy_id (and other unexpected fields) instead of silently ignoring it.
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)


class PharmacyCreate(InputModel):
    pharmacy_name: Name
    address: Annotated[str, Field(max_length=1000)] | None = None
    city: Annotated[str, Field(max_length=100)] | None = None
    state: Annotated[str, Field(max_length=100)] | None = None
    latitude: Annotated[float, Field(ge=-90, le=90)] | None = None
    longitude: Annotated[float, Field(ge=-180, le=180)] | None = None

    @model_validator(mode='after')
    def coordinates_together(self):
        if (self.latitude is None) != (self.longitude is None):
            raise ValueError('Provide both latitude and longitude, or leave both blank')
        return self


class MedicineCreate(InputModel):
    medicine_name: Name
    generic_name: ShortText | None = None
    category: Annotated[str, Field(max_length=100)] | None = None
    manufacturer: ShortText | None = None
    mrp: Money | None = None
    reorder_level: Annotated[int, Field(ge=0, le=1000000)] = 10


class SupplierCreate(InputModel):
    supplier_name: Name
    contact_person: Annotated[str, Field(max_length=100)] | None = None
    phone: Annotated[str, Field(max_length=20)] | None = None
    email: Annotated[str, Field(max_length=150, pattern=r'^[^\s@]+@[^\s@]+\.[^\s@]+$')] | None = None
    address: Annotated[str, Field(max_length=1000)] | None = None


class BatchCreate(InputModel):
    medicine_id: PositiveId
    batch_number: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]
    manufacture_date: date | None = None
    expiry_date: date
    selling_price: Money

    @model_validator(mode='after')
    def date_order(self):
        if self.manufacture_date and self.manufacture_date > self.expiry_date:
            raise ValueError('Manufacture date must be on or before expiry date')
        return self


class PurchaseItemCreate(InputModel):
    batch_id: PositiveId
    quantity: Annotated[int, Field(gt=0, le=1000000)]
    unit_cost: Money


class PurchaseCreate(InputModel):
    supplier_id: PositiveId
    purchase_date: date | None = None
    invoice_number: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
    items: Annotated[list[PurchaseItemCreate], Field(min_length=1, max_length=100)]


class SaleItemCreate(InputModel):
    batch_id: PositiveId
    quantity: Annotated[int, Field(gt=0, le=1000000)]
    unit_price: Money


class SaleCreate(InputModel):
    items: Annotated[list[SaleItemCreate], Field(min_length=1, max_length=100)]
