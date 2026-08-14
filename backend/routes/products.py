import uuid
import logging
from datetime import datetime, timezone
from typing import List, Optional
from fastapi import APIRouter, HTTPException, Depends

from db import db
from models import (
    ProductTypeCreate, ProductTypeResponse,
    PhaseCreate, PhaseResponse,
    ProductCreate, ProductResponse,
)
from services.auth import get_current_user, require_admin

logger = logging.getLogger(__name__)
router = APIRouter()


# ==================== PRODUCT TYPE ENDPOINTS ====================

@router.post("/product-types", response_model=ProductTypeResponse)
async def create_product_type(product_type: ProductTypeCreate, user: dict = Depends(require_admin)):
    existing = await db.product_types.find_one({"name": {"$regex": f"^{product_type.name.strip()}$", "$options": "i"}})
    if existing:
        raise HTTPException(status_code=400, detail="Product type name already exists")

    type_doc = {
        "id": str(uuid.uuid4()),
        **product_type.model_dump(),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "created_by": user["id"]
    }
    await db.product_types.insert_one(type_doc)
    return ProductTypeResponse(**type_doc)


@router.get("/product-types", response_model=List[ProductTypeResponse])
async def get_product_types(user: dict = Depends(get_current_user)):
    types = await db.product_types.find({}, {"_id": 0}).to_list(100)
    return [ProductTypeResponse(**t) for t in types]


@router.get("/product-types/{type_id}", response_model=ProductTypeResponse)
async def get_product_type(type_id: str, user: dict = Depends(get_current_user)):
    product_type = await db.product_types.find_one({"id": type_id}, {"_id": 0})
    if not product_type:
        raise HTTPException(status_code=404, detail="Product type not found")
    return ProductTypeResponse(**product_type)


@router.put("/product-types/{type_id}", response_model=ProductTypeResponse)
async def update_product_type(type_id: str, product_type: ProductTypeCreate, user: dict = Depends(require_admin)):
    existing = await db.product_types.find_one({"id": type_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Product type not found")

    update_fields = product_type.model_dump()
    update_fields["status"] = existing.get("status", "draft")

    old_keys = {f.get("key") for f in (existing.get("default_test_input_fields") or [])}
    new_fields = update_fields.get("default_test_input_fields") or []
    removed_keys = old_keys - {f.get("key") for f in new_fields}

    await db.product_types.update_one({"id": type_id}, {"$set": update_fields})

    if removed_keys:
        await _prune_removed_field_references(type_id, removed_keys, new_fields)

    updated = await db.product_types.find_one({"id": type_id}, {"_id": 0})
    return ProductTypeResponse(**updated)


async def _prune_removed_field_references(type_id: str, removed_keys: set, current_fields: list):
    """When test-input fields are removed from a product type, strip stale references to them
    from products' field_option_config/qc_session_mappings/test_input_fields and from
    verification_steps' step_condition — nothing else ever cleans these up, so they'd otherwise
    linger forever and silently reference fields that no longer exist."""
    products = await db.products.find({"product_type_id": type_id}, {"_id": 0}).to_list(1000)
    for p in products:
        field_option_config = {k: v for k, v in (p.get("field_option_config") or {}).items() if k not in removed_keys}
        qc_session_mappings = {k: v for k, v in (p.get("qc_session_mappings") or {}).items() if v not in removed_keys}
        disabled_fields = [k for k in (p.get("disabled_fields") or []) if k not in removed_keys]
        await db.products.update_one(
            {"id": p["id"]},
            {"$set": {
                "field_option_config": field_option_config,
                "qc_session_mappings": qc_session_mappings,
                "disabled_fields": disabled_fields,
                "test_input_fields": current_fields,
            }}
        )

    product_ids = [p["id"] for p in products]
    if not product_ids:
        return

    steps = await db.verification_steps.find({"product_id": {"$in": product_ids}}, {"_id": 0}).to_list(1000)
    for s in steps:
        step_condition = s.get("step_condition")
        if not step_condition:
            continue
        conditions = step_condition.get("conditions")
        if conditions is None:
            # legacy shape: {"when_field": ..., "when_value": ...} directly on step_condition
            if step_condition.get("when_field") in removed_keys:
                await db.verification_steps.update_one({"id": s["id"]}, {"$set": {"step_condition": None}})
            continue
        kept = [c for c in conditions if c.get("when_field") not in removed_keys]
        if len(kept) == len(conditions):
            continue
        new_condition = {**step_condition, "conditions": kept} if kept else None
        await db.verification_steps.update_one({"id": s["id"]}, {"$set": {"step_condition": new_condition}})


@router.delete("/product-types/{type_id}")
async def delete_product_type(type_id: str, user: dict = Depends(require_admin)):
    products_using = await db.products.count_documents({"product_type_id": type_id})
    if products_using > 0:
        raise HTTPException(status_code=400, detail=f"Cannot delete: {products_using} products use this type")

    result = await db.product_types.delete_one({"id": type_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Product type not found")
    return {"message": "Product type deleted"}


async def _get_qc_template_coverage(type_id: str) -> dict:
    """Check which required step_result rows in a product type's template
    have at least one step mapped across all products of that type."""
    product_type = await db.product_types.find_one({"id": type_id}, {"_id": 0})
    if not product_type:
        return {"covered": [], "missing": [], "non_step_rows": [], "error": "Product type not found"}

    template = product_type.get("report_template")
    if not template or not template.get("sections"):
        return {"covered": [], "missing": [], "non_step_rows": [], "error": "No QC report template defined"}

    products = await db.products.find({"product_type_id": type_id}, {"_id": 0, "id": 1}).to_list(200)
    product_ids = [p["id"] for p in products]
    mapped_rows = set()
    if product_ids:
        steps = await db.verification_steps.find(
            {"product_id": {"$in": product_ids}},
            {"_id": 0, "qc_mapping": 1, "qc_mappings": 1}
        ).to_list(2000)
        for s in steps:
            # single mapping
            qm = s.get("qc_mapping")
            if isinstance(qm, dict) and qm.get("section_key") and qm.get("row_id"):
                mapped_rows.add((qm["section_key"], qm["row_id"]))
            # multiple mappings
            for qm in (s.get("qc_mappings") or []):
                if isinstance(qm, dict) and qm.get("section_key") and qm.get("row_id"):
                    mapped_rows.add((qm["section_key"], qm["row_id"]))

    covered, missing, non_step_rows = [], [], []
    for section in template.get("sections", []):
        for row in section.get("rows", []):
            row_ref = {
                "section_key": section["key"],
                "row_id": row["id"],
                "label": row.get("label", row["id"]),
                "required": row.get("required", False),
            }
            source = row.get("source", "step_result")
            if source != "step_result":
                non_step_rows.append(row_ref)
            elif (section["key"], row["id"]) in mapped_rows:
                covered.append(row_ref)
            else:
                missing.append(row_ref)

    return {"covered": covered, "missing": missing, "non_step_rows": non_step_rows}


@router.get("/product-types/{type_id}/coverage")
async def get_product_type_coverage(type_id: str, user: dict = Depends(require_admin)):
    """Return QC template coverage: which rows have mapped steps and which are missing."""
    coverage = await _get_qc_template_coverage(type_id)
    if coverage.get("error"):
        raise HTTPException(status_code=400, detail=coverage["error"])
    return coverage


# ==================== PHASE ENDPOINTS ====================

@router.post("/phases", response_model=PhaseResponse)
async def create_phase(phase: PhaseCreate, user: dict = Depends(require_admin)):
    existing = await db.phases.find_one({"code": phase.code})
    if existing:
        raise HTTPException(status_code=400, detail="Phase code already exists")

    phase_doc = {
        "id": str(uuid.uuid4()),
        **phase.model_dump(),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "created_by": user["id"]
    }
    await db.phases.insert_one(phase_doc)
    return PhaseResponse(**phase_doc)


@router.get("/phases", response_model=List[PhaseResponse])
async def get_phases(user: dict = Depends(get_current_user)):
    phases = await db.phases.find({}, {"_id": 0}).sort("order", 1).to_list(100)
    return [PhaseResponse(**p) for p in phases]


@router.get("/phases/{phase_id}", response_model=PhaseResponse)
async def get_phase(phase_id: str, user: dict = Depends(get_current_user)):
    phase = await db.phases.find_one({"id": phase_id}, {"_id": 0})
    if not phase:
        raise HTTPException(status_code=404, detail="Phase not found")
    return PhaseResponse(**phase)


@router.put("/phases/{phase_id}", response_model=PhaseResponse)
async def update_phase(phase_id: str, phase: PhaseCreate, user: dict = Depends(require_admin)):
    existing = await db.phases.find_one({"id": phase_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Phase not found")

    await db.phases.update_one({"id": phase_id}, {"$set": phase.model_dump()})
    updated = await db.phases.find_one({"id": phase_id}, {"_id": 0})
    return PhaseResponse(**updated)


@router.delete("/phases/{phase_id}")
async def delete_phase(phase_id: str, user: dict = Depends(require_admin)):
    steps_using = await db.verification_steps.count_documents({"phase_id": phase_id})
    if steps_using > 0:
        raise HTTPException(status_code=400, detail=f"Cannot delete: {steps_using} verification steps use this phase")

    result = await db.phases.delete_one({"id": phase_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Phase not found")
    return {"message": "Phase deleted"}


# ==================== PRODUCT ENDPOINTS ====================

@router.post("/products", response_model=ProductResponse)
async def create_product(product: ProductCreate, user: dict = Depends(require_admin)):
    product_type = await db.product_types.find_one({"id": product.product_type_id}, {"_id": 0})
    if not product_type:
        raise HTTPException(status_code=404, detail="Product type not found")

    product_doc = {
        "id": str(uuid.uuid4()),
        **product.model_dump(),
        "product_type": product_type["name"],
        "product_type_name": product_type["name"],
        "created_at": datetime.now(timezone.utc).isoformat(),
        "created_by": user["id"]
    }
    await db.products.insert_one(product_doc)
    return ProductResponse(**product_doc)


@router.get("/products", response_model=List[ProductResponse])
async def get_products(product_type_id: Optional[str] = None, user: dict = Depends(get_current_user)):
    query = {}
    if product_type_id:
        query["product_type_id"] = product_type_id
    products = await db.products.find(query, {"_id": 0}).to_list(100)

    for prod in products:
        if "product_type_name" not in prod or "product_type_icon" not in prod:
            pt = await db.product_types.find_one({"id": prod.get("product_type_id")}, {"_id": 0})
            prod["product_type_name"] = pt["name"] if pt else prod.get("product_type", "Unknown")
            prod["product_type_icon"] = pt["icon"] if pt else "droplets"

    return [ProductResponse(**p) for p in products]


@router.get("/products/{product_id}", response_model=ProductResponse)
async def get_product(product_id: str, user: dict = Depends(get_current_user)):
    product = await db.products.find_one({"id": product_id}, {"_id": 0})
    if not product:
        raise HTTPException(status_code=404, detail="Product not found")
    if "product_type_name" not in product:
        pt = await db.product_types.find_one({"id": product.get("product_type_id")}, {"_id": 0})
        product["product_type_name"] = pt["name"] if pt else product.get("product_type", "Unknown")
    return ProductResponse(**product)


@router.put("/products/{product_id}", response_model=ProductResponse)
async def update_product(product_id: str, product: ProductCreate, user: dict = Depends(require_admin)):
    existing = await db.products.find_one({"id": product_id})
    if not existing:
        raise HTTPException(status_code=404, detail="Product not found")

    product_type = await db.product_types.find_one({"id": product.product_type_id}, {"_id": 0})
    update_data = product.model_dump()
    if product_type:
        update_data["product_type"] = product_type["name"]
        update_data["product_type_name"] = product_type["name"]

    await db.products.update_one({"id": product_id}, {"$set": update_data})
    updated = await db.products.find_one({"id": product_id}, {"_id": 0})
    return ProductResponse(**updated)


@router.delete("/products/{product_id}")
async def delete_product(product_id: str, user: dict = Depends(require_admin)):
    result = await db.products.delete_one({"id": product_id})
    if result.deleted_count == 0:
        raise HTTPException(status_code=404, detail="Product not found")
    await db.verification_steps.delete_many({"product_id": product_id})
    return {"message": "Product deleted"}
