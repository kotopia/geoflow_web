from decimal import Decimal as D
from types import SimpleNamespace
from unittest.mock import patch, MagicMock
from uuid import uuid4

from django.core.exceptions import PermissionDenied
from django.http import Http404
from django.test import RequestFactory, SimpleTestCase
from django.template.loader import get_template

from . import views_estimates as view
from .services.estimate import ITEMS, PRICES, calculate


def sample(**changes):
    data = {
        k: f.initial
        for k, f in view.EstimateForm().fields.items()
        if f.initial is not None and not callable(f.initial)
    }
    data.update(
        mode="design",
        facility="water",
        date="2026-12-31",
        title="산식 대조",
        exposed="0.114",
    )
    data.update(changes)
    return data


def computed(**changes):
    form = view.EstimateForm(sample(**changes))
    assert form.is_valid(), form.errors
    return calculate(form.cleaned_data, {k: form.cleaned_data[k] for k in PRICES})


class EstimateTest(SimpleTestCase):
    def test_zone_two_workbook(self):
        d = computed()["design"]
        self.assertEqual(
            [r["price"] for r in d["rows"]], [479742, 12479699, 410092, 246387, 1166126]
        )
        self.assertEqual(
            [r["total"] for r in d["rows"]], [959484, 1422685, 46750, 28087, 1166126]
        )
        self.assertEqual(d["totals"], [16000, 3581325, 25807])
        self.assertEqual(
            [v for _, v in d["summary"]],
            [
                3623132,
                3939457,
                1504156,
                9066745,
                D("906674.5"),
                9973419,
                9973000,
                107070,
            ],
        )
        self.assertEqual(d["amount"], 10000000)
        self.assertEqual(
            [n for _, n in d["review"]["rows"]],
            [41022, 0, 45124, 11198, 0, 0, 97340, 9730],
        )
        self.assertEqual(
            [x[1] for x in d["rows"][1]["labor"]],
            list(map(D, ["4.79", "17.87", "23.95", "6.08", "0"])),
        )

    def test_quote_only_sample_and_truncation(self):
        keys = ("points", "exposed", "position", "structure", "map", "review")
        args = {"qty_" + k: 1 for k in keys}
        args.update({"price_" + k: 10000 for k in keys})
        args.update(mode="direct", qty_points=18, price_points=300000)
        result = computed(**args)
        self.assertIsNone(result["design"])
        self.assertEqual(result["amount"], 5450000)
        args["price_map"] = 19999
        self.assertEqual(computed(**args)["amount"], 5450000)

    def test_snapshot_rate_change_reaches_final_but_not_quote(self):
        prices = {"price_" + k: 1000000 for k in ITEMS}
        before = computed(**prices)
        after = computed(year=2027, senior=420000, **prices)
        self.assertNotEqual(before["design"]["amount"], after["design"]["amount"])
        self.assertEqual(before["quote"], after["quote"])
        self.assertEqual(computed()["design"]["amount"], 10000000)

    def test_draft_and_quantity_source(self):
        result = computed(qty_points=999, qty_structure=999, exposed="1.25")
        self.assertEqual(
            [r["qty"] for r in result["quote"]],
            [3, D("1.25"), D("1.25"), D("1.25"), 1, 1],
        )
        self.assertFalse(result["complete"])
        self.assertIsNone(result["amount"])

    def test_buried_review_and_equipment(self):
        mixed = computed(survey="0.5", detect="1.2")["design"]
        self.assertTrue(mixed["rows"][3]["machines"])
        self.assertFalse(mixed["rows"][2]["machines"])
        self.assertEqual(
            mixed["review"]["rows"][1][1], 289265 + 251596 + 215609 + 235899
        )
        self.assertEqual(mixed["rows"][4]["qty"], D("1.814"))

    def test_invalid(self):
        for bad in [
            dict(pt0=1),
            dict(db1=99),
            dict(spacing=0),
            dict(senior=""),
            dict(exposed=0),
            dict(price_map=-1),
            dict(mode="direct"),
            dict(area="NaN"),
            dict(mode="direct", qty_points="1.5"),
        ]:
            with self.subTest(bad=bad):
                self.assertFalse(view.EstimateForm(sample(**bad)).is_valid())

    def test_templates(self):
        for page in ("list", "editor", "document", "_result", "_design"):
            get_template(view.TEMPLATE + page + ".html")

    def test_authorization_before_read(self):
        req = RequestFactory().get("/")
        req.user = SimpleNamespace(is_authenticated=True)
        req.session = {"tenant_db_alias": "tenant"}
        with patch.object(view, "require_tenant_context", return_value="tenant"):
            for code in ("contracts.view", "contracts.create", "directory.view"):
                req._gf_perms_cache = {
                    "contracts.view",
                    "contracts.create",
                    "directory.view",
                } - {code}
                with self.assertRaises(PermissionDenied):
                    view.listing(req)

    def test_draft_cannot_print(self):
        req = RequestFactory().get("/")
        req.user = SimpleNamespace(is_authenticated=True)
        with patch.object(
            view, "org_scope", return_value=("tenant", [], None)
        ), patch.object(view, "load_estimate", return_value=({}, computed(), 1)):
            with self.assertRaises(Http404):
                view.document(req, uuid4(), uuid4(), "quote")

    def test_scope_and_stale_write(self):
        owner = [uuid4(), uuid4(), uuid4()]
        pk = uuid4()
        conn = MagicMock()
        cur = conn.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value = None
        cur.rowcount = 0
        with patch.object(view, "connections", {"t": conn}), patch.object(
            view.transaction, "atomic"
        ):
            with self.assertRaises(Http404):
                view.load_estimate("t", owner, pk)
            self.assertEqual(cur.execute.call_args.args[1], [*owner, pk])
            self.assertIsNone(
                view.save("t", owner, pk, dict(revision=3, register=True), {}, {})
            )
            self.assertEqual(cur.execute.call_args.args[1][-5:], [*owner, pk, 3])
            self.assertEqual(cur.execute.call_count, 2)
