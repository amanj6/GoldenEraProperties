"""Versioned coordinate map for the supplied blank Dubai tenancy form.

Measured from the PDF's own vector drawing (the dashed value lines and the
usage circles), not from a scan, in PDF points with origin top-left
(PyMuPDF coordinates). The map is only valid for the exact file whose SHA-256
is recorded below. Any other template is refused until it is re-measured and a
new map version is added. The older scanned G14 layout is a different form and
must never use these coordinates.
"""
from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path

TEMPLATE_DIR = Path(__file__).resolve().parent / "template"


@dataclass(frozen=True)
class Box:
    page: int
    x0: float  # left end of the dashed line
    x1: float  # right end of the dashed line
    line_y: float  # y of the dashed line (text baseline sits just above it)

    @property
    def width(self) -> float:
        return self.x1 - self.x0


@dataclass(frozen=True)
class TemplateMap:
    version: str
    filename: str
    sha256: str
    pages: int
    page_size: tuple[float, float]
    rotation: int
    fields: dict[str, Box]
    usage_circles: dict[str, tuple[float, float, float, float]]
    additional_terms: list[Box]
    max_font: float = 9.0
    min_font: float = 6.5


DUBAI_TENANCY_V1 = TemplateMap(
    version="dubai-tenancy-v1",
    filename="dubai_tenancy_v1.pdf",
    sha256="470d39860c2ec3d6b4e8c4a720597bbc60f9775d5195e64be11c80b12e2cb079",
    pages=3,
    page_size=(596.0, 842.0),
    rotation=0,
    fields={
        "contract_date": Box(0, 46.7, 124.7, 119.2),
        "owner_name": Box(0, 90.5, 524.5, 178.4),
        "lessor_name": Box(0, 91.5, 521.5, 200.4),
        "lessor_eid": Box(0, 108.5, 486.5, 224.9),
        "lessor_licence_no": Box(0, 82.5, 248.5, 245.9),
        "lessor_licensing_authority": Box(0, 380.5, 510.5, 245.9),
        "lessor_email": Box(0, 88.5, 486.5, 271.9),
        "lessor_phone": Box(0, 91.5, 505.5, 292.9),
        "tenant_name": Box(0, 90.5, 516.5, 348.4),
        "tenant_eid": Box(0, 111.5, 481.5, 371.4),
        "tenant_licence_no": Box(0, 80.5, 246.5, 394.6),
        "tenant_licensing_authority": Box(0, 380.5, 510.5, 394.6),
        "tenant_email": Box(0, 90.5, 480.5, 418.4),
        "tenant_phone": Box(0, 92.5, 498.5, 440.4),
        "plot_no": Box(0, 67.5, 249.5, 521.6),
        "makani_no": Box(0, 350.5, 524.5, 521.6),
        "building_name": Box(0, 91.5, 249.5, 544.6),
        "property_no": Box(0, 354.5, 524.5, 544.6),
        "property_type": Box(0, 88.5, 254.5, 567.6),
        "area_sqm": Box(0, 376.5, 486.5, 567.6),
        "location": Box(0, 70.5, 260.5, 590.6),
        "dewa_premises_no": Box(0, 384.5, 502.5, 590.6),
        "start_date": Box(0, 93.5, 167.5, 647.6),
        "end_date": Box(0, 176.5, 250.5, 647.6),
        "contract_value": Box(0, 361.5, 519.5, 647.6),
        "annual_rent": Box(0, 81.5, 239.5, 672.6),
        "security_deposit": Box(0, 397.5, 519.5, 672.6),
        "payment_mode": Box(0, 102.5, 512.5, 693.4),
    },
    usage_circles={
        "industrial": (148.0, 490.5, 157.0, 499.5),
        "commercial": (255.0, 490.5, 264.0, 499.5),
        "residential": (368.0, 490.5, 377.0, 499.5),
    },
    additional_terms=[Box(2, 54.5, 544.5, y) for y in (358.6, 383.6, 408.6, 433.6, 458.6)],
)

# Areas that must stay blank on every original page (signatures and signature dates).
SIGNATURE_AREAS = {
    0: [(28.1, 740.1, 293.8, 810.8), (301.1, 740.1, 566.8, 810.8)],
    2: [(28.1, 709.7, 293.9, 780.3), (301.1, 709.7, 566.8, 780.3)],
}

MAPS = {DUBAI_TENANCY_V1.version: DUBAI_TENANCY_V1}
CURRENT = DUBAI_TENANCY_V1


class TemplateMismatch(Exception):
    pass


def template_bytes(tmap: TemplateMap = CURRENT) -> bytes:
    """Load the clean blank template and refuse it unless it is the verified file."""
    import pymupdf

    path = TEMPLATE_DIR / tmap.filename
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest != tmap.sha256:
        raise TemplateMismatch(
            f"The tenancy template file has changed (SHA-256 {digest[:12]}…). Field positions were "
            f"measured for {tmap.sha256[:12]}…; re-measure and add a new map version before use."
        )
    doc = pymupdf.open(stream=data, filetype="pdf")
    try:
        if doc.page_count != tmap.pages:
            raise TemplateMismatch("Template page count differs from the verified map.")
        for p in doc:
            if p.rotation != tmap.rotation or (round(p.rect.width), round(p.rect.height)) != tuple(
                round(v) for v in tmap.page_size
            ):
                raise TemplateMismatch("Template page size or rotation differs from the verified map.")
    finally:
        doc.close()
    return data
