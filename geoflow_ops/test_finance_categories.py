from unittest.mock import MagicMock, patch
from uuid import uuid4

from django.core.exceptions import PermissionDenied
from django.test import SimpleTestCase

from .services import finance_categories as categories
from .test_finance_permissions import request_for


class CategoryTreeTests(SimpleTestCase):
    def setUp(self):
        self.root, self.group, self.child = uuid4(), uuid4(), uuid4()
        self.nodes = [
            dict(
                id=str(self.root),
                parent_id="",
                field_ref=categories.FIELD,
                node_type="category",
            ),
            dict(
                id=str(self.group),
                parent_id=str(self.root),
                name="현장경비",
                field_ref="",
                node_type="group",
            ),
            dict(
                id=str(self.child),
                parent_id=str(self.root),
                name="숙박비",
                field_ref="",
                node_type="value",
            ),
        ]
        self.request = request_for(
            {"finance.view", "finance.edit"}, roles={"tenant_admin"}
        )
        self.cur = MagicMock()
        self.cur.fetchone.return_value = (self.root,)
        self.cur.fetchall.return_value = [
            (self.group, "group", "현장경비"),
            (self.child, "value", "숙박비"),
        ]

    def test_group_projection_retains_reference_id(self):
        with patch.object(
            categories,
            "category_rules",
            return_value=[
                dict(
                    id=str(self.child),
                    group="현장경비",
                    keywords="숙소",
                    treatment="expense",
                )
            ],
        ):
            tree = categories.prepare_tree(self.request, "tenant-test", self.nodes)
        self.assertEqual(tree[2]["parent_id"], str(self.group))
        self.assertEqual(tree[2]["id"], str(self.child))
        self.assertEqual(tree[2]["keywords"], "숙소")

    def test_no_edit_access(self):
        req = request_for({"finance.view"}, roles={"tenant_admin"})
        self.assertEqual(categories.prepare_tree(req, "tenant-test", self.nodes), [])
        with patch(
            "geoflow_ops.services.entity_access.current_db_alias",
            return_value="tenant-test",
        ):
            with self.assertRaises(PermissionDenied):
                categories.save_if_category(
                    req, self.cur, None, self.root, "시험", None, 0, True
                )

    def test_generic_post_cannot_move_another_node_or_create_third_level(self):
        self.request.POST = {"node_type": "value", "treatment": "expense"}
        with patch(
            "geoflow_ops.services.entity_access.current_db_alias",
            return_value="tenant-test",
        ):
            for uid, parent, name in [
                (uuid4(), self.group, "이동"),
                (None, self.child, "하위"),
                (None, self.group, "숙박비"),
                (None, self.root, "직속값"),
            ]:
                res = categories.save_if_category(
                    self.request, self.cur, uid, parent, name, None, 0, True
                )
                self.assertEqual(res.status_code, 400)
        self.assertTrue(
            all(
                call.args[0].strip().startswith("SELECT")
                for call in self.cur.execute.call_args_list
            )
        )

    def test_other_settings_unchanged(self):
        self.cur.fetchone.return_value = None
        self.assertIsNone(
            categories.save_if_category(
                self.request, self.cur, None, uuid4(), "일반", None, 0, True
            )
        )
