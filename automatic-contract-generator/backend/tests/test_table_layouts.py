"""Certificates and title deeds laid out as tables: labels are paired with values by position,
not by text order. Synthetic layouts and values only."""
import pymupdf
from conftest import new_draft


def _pdf(items):
    """items: (x, y, text, fontsize). Inserted in the given order, so the text order can differ
    from the visual order (as in real certificates)."""
    doc = pymupdf.open()
    p = doc.new_page(width=595, height=842)
    for x, y, t, fs in items:
        p.insert_text((x, y), t, fontsize=fs)
    return doc.tobytes()


def _read(c, pdf, doc_type):
    d = new_draft(c)
    r = c.post(f"/api/drafts/{d['id']}/documents", data={"doc_type": doc_type, "role": ""},
               files=[("files", ("doc.pdf", pdf, "application/pdf"))])
    assert r.status_code == 200, r.text
    out = {}
    for s in r.json()["draft"]["data"]["suggestions"]:
        out.setdefault(s["field"], []).append(s)
    return out


def _vals(got, f):
    return [s["value"] for s in got.get(f, []) if s["value"] not in (None, "")]


def test_title_deed_table_values_listed_before_labels(make_client):
    rows = [("Property Type:", "Unit"), ("Community:", "Sample Bay"), ("Plot No:", "123"),
            ("Building No:", "4"), ("Building Name:", "ABC 123 XYZ 456"), ("Property No:", "A07"),
            ("Floor No:", "B"), ("Area Sq Meter:", "88.25")]
    values = [(270, 200 + 22 * i, v, 9) for i, (_, v) in enumerate(rows)]
    labels = [(38, 200 + 22 * i, lab, 9) for i, (lab, _) in enumerate(rows)]
    items = [(250, 120, "SYNTHETIC TITLE DEED (TEST ONLY)", 12)] + values + labels  # values first in text order
    got = _read(make_client(), _pdf(items), "title_deed")
    assert _vals(got, "plot_no") == ["123"]
    assert _vals(got, "building_name") == ["ABC 123 XYZ 456"]  # digits in a building name are kept
    assert _vals(got, "property_no") == ["A07"]
    assert _vals(got, "location") == ["Sample Bay"]
    assert _vals(got, "area_sqm") == ["88.25"]


def test_certificate_two_columns_without_colons_and_a_wrapped_name(make_client):
    items = [
        (24, 60, "SYNTHETIC EJARI CERTIFICATE (TEST ONLY)", 12),
        (24, 140, "Owner Name", 9), (90, 140, "SAMPLE OWNER PROPERTIES TRADING", 9),
        (24, 215, "Start Date", 9), (146, 215, "01-02-2026", 9),
        (311, 215, "End Date", 9), (417, 215, "31-01-2027", 9),
        (24, 345, "Tenant Name", 9),
        # A long name over two lines, just above and below the label's row.
        (90, 341, "DUMMY TENANTSON OWNERLY", 8), (90, 350, "PROPERTY HOLDINGS", 8),
        (24, 365, "Tenant No", 9), (143, 365, "1000000000000001", 9),
        (24, 458, "Building Name/No", 9), (295, 458, "TOWER 7", 9),
        (311, 476, "Plot Number", 9), (426, 476, "123-4", 9),
        # A grid: headings in one row, values below. The headings are never a value.
        (30, 512, "Property No.(s) / Type / Usage / Size / DEWA Premises No. /", 9),
        (74, 531, "A07", 9), (163, 531, "Flat", 9), (477, 531, "123456789", 9),
    ]
    got = _read(make_client(), _pdf(items), "ejari")
    assert _vals(got, "owner_name") == ["SAMPLE OWNER PROPERTIES TRADING"]
    assert _vals(got, "tenant_name") == ["DUMMY TENANTSON OWNERLY PROPERTY HOLDINGS"]
    assert "2 lines" in got["tenant_name"][0]["note"]
    assert _vals(got, "start_date") == ["2026-02-01"] and _vals(got, "end_date") == ["2027-01-31"]
    assert _vals(got, "building_name") == ["TOWER 7"]
    assert _vals(got, "plot_no") == ["123-4"]
    for f, vs in got.items():
        for v in _vals(got, f):
            assert "Type" not in str(v) and "Usage" not in str(v), (f, v)


def test_a_label_on_the_next_line_is_never_taken_as_a_value(make_client):
    items = [(50, 60, "SYNTHETIC TITLE DEED (TEST ONLY)", 12),
             (50, 100, "Building Name:", 9), (50, 120, "Building No:", 9), (50, 140, "Plot No:", 9)]
    got = _read(make_client(), _pdf(items), "title_deed")
    assert not _vals(got, "building_name") and not _vals(got, "plot_no")


def test_number_fields_need_a_digit_and_leaders_are_stripped():
    from app.ocr.parsers import _clean_value, _strip_next_label

    assert _clean_value("dewa_premises_no", "Location Makani No as Rate") is None
    assert _clean_value("location", "_Sample District") == "Sample District"
    assert _strip_next_label("Example Tower A Location ________ Sample") == "Example Tower A"
    assert _clean_value("property_no", "(s) / Type / Usage / Size / DEWA Premises No. /") is None


def test_tilted_row_keeps_the_whole_value(make_client):
    """An unstraightened photo: the value's words drift up a full line height from the label."""
    items = [(50, 60, "SYNTHETIC EJARI CERTIFICATE (TEST ONLY)", 12),
             (40, 300, "Building", 10), (88, 299, "Name:", 10),
             (125, 295, "Example", 10), (170, 289, "Tower", 10), (205, 283, "North", 10), (240, 277, "A", 10),
             (40, 330, "Plot No:", 10), (125, 327, "0012-345", 10)]
    got = _read(make_client(), _pdf(items), "ejari")
    assert _vals(got, "building_name") == ["Example Tower North A"]
    assert "lines" not in got["building_name"][0]["note"]
    assert _vals(got, "plot_no") == ["0012-345"]


def _w(x, y, t, conf=0.95, wd=None):
    return [x, y, x + (wd or 14 * len(t)), y + 25, t, conf]


def _rows(words, doc_type="title_deed"):
    from app.ocr.parsers import LABELS, _match_rows

    return {s["field"]: s for s in _match_rows(words, LABELS[doc_type], 1, "doc", "ocr")}


def test_ocr_junk_from_other_script_is_left_out_and_the_value_flagged():
    """Arabic print read as short unsure Latin 'words' isn't glued onto values; when such marks
    sit on a value's line the value is flagged as possibly incomplete, never shown as certain."""
    words = [_w(100, 100, "Plot"), _w(170, 100, "No:"), _w(420, 100, "aaa", 0.55), _w(520, 100, "123"),
             _w(100, 160, "Building"), _w(230, 160, "Name:"), _w(520, 160, "Tower"), _w(620, 160, "B2", 0.9),
             _w(100, 220, "Property"), _w(230, 220, "Type:"), _w(520, 220, "New", 0.7), _w(590, 220, "Villa")]
    got = _rows(words)
    assert got["plot_no"]["value"] == "123"
    assert "Unclear marks" in got["plot_no"]["note"] and got["plot_no"]["low_confidence"]
    assert got["building_name"]["value"] == "Tower B2"  # short capitalised / digit words are kept
    assert got["property_type"]["value"] == "New Villa" and "Unclear" not in got["property_type"]["note"]


def test_one_word_label_needs_its_colon_or_leader():
    words = [_w(100, 100, "Owners"), _w(220, 100, "numbers"), _w(330, 100, "and"), _w(390, 100, "their"),
             _w(100, 130, "shares:"), _w(500, 103, "SAMPLE"), _w(620, 103, "OWNERLY"),
             _w(100, 200, "Community:"), _w(500, 200, "Sample"), _w(600, 200, "Bay"),
             _w(100, 260, "Location", wd=110), _w(230, 255, "_Sample_Gardens", 0.9)]
    got = _rows(words)
    assert "owner_name" not in got  # "Owners" alone is not the label here
    assert got["location"]["value"] == "Sample Bay"


def test_trailing_slash_is_not_part_of_a_value():
    from app.ocr.parsers import _clean_value

    assert _clean_value("building_name", "ABC 123 /") == "ABC 123"
