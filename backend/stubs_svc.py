"""外部空桩：卫星品位桥与海关舱单。"""
from __future__ import annotations

from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/api/stubs", tags=["stubs"])


@router.get("")
def list_stubs():
    return [
        {
            "name": "satellite_grade_bridge",
            "title": "卫星快检品位桥",
            "status": "stub",
            "note": "遥感快检品位未对接，调用一律 501",
        },
        {
            "name": "customs_manifest_bridge",
            "title": "海关舱单桥",
            "status": "stub",
            "note": "海关发运舱单回写未实现，调用一律 501",
        },
    ]


@router.post("/satellite_grade_bridge/push")
def satellite_grade_bridge():
    raise HTTPException(501, "satellite_grade_bridge 空桩未实现")


@router.post("/customs_manifest_bridge/submit")
def customs_manifest_bridge():
    raise HTTPException(501, "customs_manifest_bridge 空桩未实现")