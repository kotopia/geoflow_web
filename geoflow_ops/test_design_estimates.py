"""Reference design arithmetic and immutable formula-export regressions."""
import copy
import json
from io import BytesIO
from unittest.mock import patch
from types import SimpleNamespace
from uuid import uuid4

from django.core.exceptions import PermissionDenied, ValidationError
from django.http import HttpResponse, QueryDict
from django.template.loader import get_template
from django.test import SimpleTestCase, RequestFactory
from openpyxl import load_workbook

from .services import design_estimates as design, estimates
from . import views_estimates as views


def sample(kind="water"):
    data = design.default_inputs()
    data.update(project="Sample", recipient="Recipient", point_length=".114")
    data["facilities"][0].update(kind=kind, exposed=".114")
    return data


def mixed():
    data = sample()
    water = data["facilities"][0]
    water["joint_count"] = 2
    sewer = dict(copy.deepcopy(water), kind="sewer", exposed="0", detect=".114")
    road = dict(copy.deepcopy(water), kind="road", exposed="0", survey=".114", joint_count=1)
    data.update(facilities=[water, sewer, road])
    return data


class DesignTests(SimpleTestCase):
    def test_cut_units_and_saved_workbook(self):
        data = sample()
        data.pop("cut_unit")
        self.assertEqual(design.build(data)[0]["total"], 9900000)
        for unit, amount in [(1000,9973000), (10000,9970000), (100000,9900000), (1000000,9000000)]:
            snapshot, _ = design.build(dict(data, cut_unit=str(unit)))
            self.assertEqual(snapshot["total"], amount)
            self.assertEqual(snapshot["design"]["inputs"]["cut_unit"], unit)
            sheet = load_workbook(BytesIO(design.workbook(snapshot)))["총괄내역서"]
            self.assertTrue(sheet.cell(sheet.max_row-1, 2).value.endswith(f",{1-len(str(unit))})"))
        for invalid in [0, 5000, "1.5", None, "NaN"]:
            with self.assertRaises(ValidationError):
                design.build(dict(data, cut_unit=invalid))

    def test_report_uses_selected_terrain_and_fixed_rows(self):
        snap, _ = design.build(dict(sample(), project="<script>test</script>"))
        report = snap["design"]
        pages = report["pages"]
        self.assertEqual(len(pages), 13)
        units = [p for p in pages if p["section"] == "일위대가"]
        self.assertEqual(len(units), 5)
        for page in units:
            self.assertEqual(len(page["grid"]), 16)
            self.assertFalse(any(page["grid"][14]))
            self.assertEqual(page["grid"][15][0], "합계")
        html = get_template("geoflow_ops/estimates/design_pages.html").render({"report":report})
        self.assertNotIn("<script>", html)
        for label in ("시가지 100%", "정보처리기사", "유지관리비", "5,699,090"):
            self.assertIn(label, html)
        self.assertNotIn("산악지", html)
        self.assertNotIn("지하매설물탐지기", html)
        self.assertIn("지하매설물탐지기", str(design.build(mixed())[0]["design"]["pages"]))

    def test_print_headings_subtotals_and_applied_rates(self):
        report = design.build(sample())[0]["design"]
        pages = report["pages"]
        html = get_template("geoflow_ops/estimates/design_pages.html").render({"report": report})
        self.assertEqual(html.count("Sample"), 1)
        self.assertEqual(pages[0]["subtotal"][4:11:2], ["16,000", "3,581,325", "25,807", "3,623,132"])
        blocks = pages[-2]["blocks"]
        self.assertEqual(len(blocks), 3)
        rates = {row[0]: row[2:] for block in blocks for row in block["rows"]}
        applied = 0
        for i, unit in enumerate(pages[1:6], 1):
            self.assertEqual(unit["subtitle"], pages[i+5]["subtitle"])
            self.assertIn("건설표준품셈", pages[i+5]["reference"])
            for row in unit["grid"]:
                if row[2] == "인":
                    price, refs = rates[row[0]]
                    self.assertNotEqual(row[1], "0")
                    self.assertEqual(row[5], price)
                    self.assertIn(str(i), refs.split(", "))
                    applied += 1
        self.assertEqual(applied, 19)

    def test_print_custom_rates_and_percentages(self):
        data = dict(sample(), year=2027, rate_source="직접 입력", overhead="115", fee="21.5")
        data["rates"]["engineer"] = 250000
        pages = design.build(data)[0]["design"]["pages"]
        for block in pages[-2]["blocks"]:
            self.assertEqual(block["source"], "2027년 · 직접 입력")
        self.assertEqual(pages[-2]["blocks"][1]["rows"][0][2], "250,000")
        self.assertEqual([row[1] for row in pages[0]["fees"][:2]], ["115", "21.5"])

    def test_original_reference_and_all_facilities(self):
        for kind, total in (("water",9900000),("sewer",8500000),("gas",9700000),
                            ("power",9000000),("telecom",9000000)):
            with self.subTest(kind=kind):
                snapshot, graph = design.build(sample(kind))
                self.assertEqual(snapshot["total"],total)
                if kind=="water":
                    rows={r[0]:r[1] for r in graph.sheets["총괄내역서"] if len(r)==3}
                    self.assertEqual(rows["직접비 소계"],"3623132")
                    self.assertEqual(rows["제경비"],"3939457")
                    self.assertEqual(rows["기술료"],"1504156")
                    self.assertNotIn("성과심사비",rows)

    def test_multi_facility_and_shared_cost_once(self):
        snapshot, graph=design.build(mixed())
        self.assertEqual(snapshot["total"],13600000)
        names = [row[0] for row in graph.sheets["총괄내역서"]]
        for name in ("4급 기준점 설치·측량","도로 및 지하시설물도 제작편집","제경비"):
            self.assertEqual(names.count(name),1)
        self.assertIn("도로 선형 조사",names)
        self.assertIn("하수도 관로 조사/탐사",names)
        basis = {row[0]:row[1] for row in graph.sheets["DB_대가산출근거"]}
        self.assertEqual(basis["상수도 공동구축 위치측량 보정 연장"],"1067")
        self.assertEqual(basis["하수도 공동구축 위치측량 보정 연장"],"708")

    def test_source_snapshot_copy_and_legacy_reconciliation(self):
        snapshot,_=design.build(sample())
        data=QueryDict(mutable=True)
        for key in ("item","unit","qty","price"):
            data.setlist(key,[str(row[key]) for row in snapshot["rows"]])
        data.update(vat=snapshot["vat"],adjustment=str(snapshot["adjustment"]))
        self.assertEqual(estimates.calculate(data)["total"],snapshot["total"])
        doc=copy.deepcopy(snapshot)
        # Immutable exports deliberately do not recalculate against a future rate table.
        with patch.object(design,"build",side_effect=AssertionError("must not rebuild")):
            w=load_workbook(BytesIO(design.workbook(doc)))
        self.assertEqual(w.sheetnames,list(design.SHEETS))
        self.assertTrue(w["총괄내역서"].cell(w["총괄내역서"].max_row,2).value.startswith("="))
        self.assertGreater(sum(c.data_type=="f" for s in w for row in s for c in row),100)
        for s in w:
            self.assertFalse(any(c.data_type=="e" for row in s for c in row))

    def test_gis_only_without_review_points_or_joint(self):
        data=mixed()
        data.pop("point_length")
        for f in data["facilities"]:
            f.pop("joint_count")
        doc, graph=design.build(data)
        self.assertEqual(doc["total"],11100000)
        self.assertEqual(graph.sheets["기준점_산출근거"][1][1],"0")
        self.assertNotIn("4급 기준점 설치·측량",[r["item"] for r in doc["rows"]])
        self.assertNotIn("현지검측",str(graph.sheets))
        self.assertNotIn("하수도 노출관로",str(graph.sheets))
        self.assertNotIn("도로 관로 조사",str(graph.sheets))
        self.assertEqual(str(graph.sheets["사업물량"]).count("GIS 구축"),1)
        self.assertTrue(all(f["joint_count"]==1 for f in doc["design"]["inputs"]["facilities"]))
        book=load_workbook(BytesIO(design.workbook(doc)))
        self.assertIn("IF(",book["기준점_산출근거"]["B2"].value)
        self.assertIn("미산정",str(graph.sheets["갑지"]))
        data.update(point_length="",review_length="",review_buried="",review_road="")
        data["facilities"][0]["joint_count"]=""
        self.assertEqual(design.build(data)[0]["total"],doc["total"])
        data["map_terrain"]=[100,0,0,0,0,0]
        self.assertNotEqual(design.build(data)[0]["total"],doc["total"])

    def test_landscape_modes_and_linked_workbook(self):
        raw = dict(sample(), point_mode="auto", point_source="water",
                   map_terrain=[0,"50.01","9.99",0,40,0],
                   facilities=[dict(kind="water", survey=1, exposed="1.2")])
        doc, graph = design.build(raw)
        self.assertEqual(doc["design"]["inputs"]["point_length"], "2.2")
        self.assertEqual(graph.sheets["기준점_산출근거"][1][1], "4")
        book = load_workbook(BytesIO(design.workbook(doc)))
        cells = {a.value:b for a,b,*_ in book["사업물량"].rows}
        self.assertIn(cells["시설물 총연장"].coordinate, cells["기준점 측량 연장"].value)
        raw.update(point_mode="manual", point_count=7, spacing="")
        doc, graph = design.build(raw)
        self.assertEqual(graph.sheets["기준점_산출근거"][1][1], "7")
        self.assertEqual(design.build(doc["design"]["inputs"])[0]["total"], doc["total"])
        raw.update(point_mode="none", point_terrain=[])
        doc, graph = design.build(raw)
        self.assertNotIn("기준점", str(graph.sheets))
        self.assertNotIn("기준점_산출근거", load_workbook(BytesIO(design.workbook(doc))).sheetnames)

    def test_other_basis_and_ratio_validation(self):
        other = dict(kind="other", name="크린넷", survey=1)
        with self.assertRaises(ValidationError):
            design.build(dict(sample(), facilities=[other]))
        other["basis"] = "heat"
        self.assertIn("크린넷", str(design.build(dict(sample(), facilities=[other]))[1].sheets))
        for change in (dict(point_mode="manual", point_count="1.5"),
                       dict(point_mode="auto", point_source="road"),
                       dict(map_terrain=["0.001","99.999",0,0,0,0]),
                       dict(point_terrain=[0,"99.99",0,0,0])):
            with self.assertRaises(ValidationError):
                design.build(dict(sample(), **change))

    def test_invalid_inputs(self):
        invalid = [
            dict(point_length="-1"),dict(point_length=".2"),dict(year=2027),
            dict(area="NaN"),dict(spacing="0"),dict(point_terrain=[0,90,0,0,0]),
            dict(facilities=[sample()["facilities"][0]]*2),
            dict(map_terrain=[0]*6),dict(overhead="-1"),
        ]
        for values in invalid:
            with self.subTest(values=values),self.assertRaises(ValidationError):
                design.build(dict(sample(),**values))
        data=mixed();data["facilities"][0]["joint_count"]=4
        with self.assertRaises(ValidationError):design.build(data)
        data=mixed();data["facilities"][2]["detect"]=".1"
        with self.assertRaises(ValidationError):design.build(data)

    def test_new_rate_source_changes_without_mutating_original(self):
        data=sample(); data.update(year=2027,rate_source="test rate sheet")
        data["rates"]["senior"]=500000
        updated,_=design.build(data)
        self.assertNotEqual(updated["total"],9900000)
        self.assertEqual(updated["design"]["inputs"]["year"],2027)
        self.assertEqual(design.build(sample())[0]["total"],9900000)

    def test_unsafe_text_is_not_formula_and_preview_ignores_posted_total(self):
        data=sample();data["project"]="=1+1"
        payload=QueryDict(mutable=True);payload.update(design_data=json.dumps(data),total="1")
        snapshot=estimates.calculate_gis(payload)
        w=load_workbook(BytesIO(design.workbook(snapshot)))
        self.assertEqual(w["갑지"]["B2"].data_type,"s")
        self.assertEqual(w["갑지"]["B2"].value,"=1+1")
        self.assertEqual(snapshot["total"],9900000)
        with self.assertRaises(ValidationError):
            estimates.pricing(dict(payload,pricing="gis"),"quote")

    def test_preview_authorization_before_calculation(self):
        req=RequestFactory().post("/",{"action":"preview_gis"})
        req.user=SimpleNamespace(is_authenticated=True)
        with patch.object(views,"access",side_effect=PermissionDenied),patch.object(estimates,"calculate_gis") as calc:
            with self.assertRaises(PermissionDenied):views.workspace(req)
            calc.assert_not_called()
        with patch.object(views,"access",return_value="tenant"),patch.object(views,"gf_has_perm",return_value=False):
            with self.assertRaises(PermissionDenied):views.workspace(req)
        with patch.object(views,"access",return_value="tenant"),patch.object(views,"gf_has_perm",return_value=True), \
                patch.object(views,"get_object_or_404",return_value=SimpleNamespace(contract_id=uuid4())):
            with self.assertRaises(PermissionDenied):views.workspace(req,uuid4())

    def test_new_design_get_invokes_workspace_and_selects_gis_template(self):
        req = RequestFactory().get("/estimates/new/", {"kind": "design"})
        req.user = SimpleNamespace(is_authenticated=True)
        with patch.object(views, "access", return_value="tenant"), \
                patch.object(views, "gf_has_perm", return_value=True), \
                patch.object(views.Partner.objects, "using"), \
                patch.object(views.MyOrgUnit.objects, "using"), \
                patch.object(views, "rate_sets", return_value=[]) as rates, \
                patch.object(views, "render", return_value=HttpResponse()) as render:
            response = views.workspace(req)
        self.assertEqual(response.status_code, 200)
        rates.assert_called_once_with("tenant")
        render.assert_called_once()
        _, template, context = render.call_args.args
        self.assertEqual(template, "geoflow_ops/estimates/design.html")
        self.assertEqual(context["design_inputs"], design.default_inputs())
        self.assertEqual(context["facilities"], design.FACILITIES)

    def test_templates_compile(self):
        for name in ("design","design_paper","detail","layout","panel"):
            get_template("geoflow_ops/estimates/"+name+".html")
