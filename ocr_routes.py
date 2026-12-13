"""Read a supplier invoice into a draft for the Purchases screen."""
from fastapi import APIRouter, Depends, File, HTTPException, Response, UploadFile

from auth import get_current_user
from ocr_service import MAX_IMAGE_BYTES, InvoiceScanError, extract_purchase_preview

router = APIRouter(prefix="/ocr", tags=["Invoice scanning"])


@router.post("/purchase-preview")
def preview_purchase(response: Response, file: UploadFile = File(...),
                     user=Depends(get_current_user)):
    response.headers["Cache-Control"] = "no-store"
    try:
        content = file.file.read(MAX_IMAGE_BYTES + 1)
        if len(content) > MAX_IMAGE_BYTES:
            raise HTTPException(413, "Choose an invoice image of 10 MB or less.")
        return extract_purchase_preview(content)
    except InvoiceScanError as exc:
        raise HTTPException(exc.status_code, str(exc)) from exc
