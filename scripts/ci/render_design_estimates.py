"""Render design fixture with actual tenant templates and synthetic data only."""
from pathlib import Path
import json
import sys
import types
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from django.conf import settings

settings.configure(STATIC_URL="/static/", USE_TZ=False, USE_I18N=False, INSTALLED_APPS=[], DATABASES={})
import django
django.setup()
from django.template import Engine, Context, Library
from geoflow_ops.services import design_estimates as design

acl = types.ModuleType("design_ui_acl")
acl.register = Library()


@acl.register.simple_tag(takes_context=True)
def has_perm(context, value):
    return True


sys.modules["design_ui_acl"] = acl
root = Path.cwd()
engine = Engine(
    dirs=[str(root / "geoflow_ops/templates"), str(root / "control/templates")],
    libraries={
        "static": "django.templatetags.static",
        "humanize": "django.contrib.humanize.templatetags.humanize",
        "l10n": "django.templatetags.l10n",
        "acl_tags": "design_ui_acl",
        "workflow_tags": "design_ui_acl",
    },
)
raw = design.default_inputs()
raw.update(point_mode="none", project="검증용 사업", recipient="검증 기관")
raw["facilities"] = [
    {"kind":"water","exposed":".114"},
    {"kind":"sewer","detect":".114"},
    {"kind":"road","survey":".114"},
]
ctx = dict(
    heading="설계내역서", kind="design", design_inputs=raw, facilities=design.FACILITIES,
    point_terrain=design.PT, db_terrain=design.DB, rates=design.PRICES,
    cut_units=design.CUTS, default_cut=design.DEFAULT_CUT,
    rate_sets=[], request={"session": {}, "user": {"is_authenticated": False}},
    clients=[], companies=[],
)
out = Path("artifacts/project-policy/design")
out.mkdir(parents=True, exist_ok=True)
with patch("django.urls.reverse", return_value="/fixture/"):
    html = engine.get_template("geoflow_ops/estimates/design.html").render(Context(ctx))
(out / "index.html").write_text(html, encoding="utf-8")
snapshot, _ = design.build(raw)
report = snapshot["design"]
preview = engine.get_template("geoflow_ops/estimates/design_pages.html").render(Context({"report": report}))
result = {"sheets": report["sheets"], "total": report["total"], "html": preview}
(out / "result.json").write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
(out / "design-estimate.xlsx").write_bytes(design.workbook(snapshot))
print("Rendered GIS design fixture")
