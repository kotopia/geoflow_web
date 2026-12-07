"""Project the finance category tree without changing the flat reference-code namespace."""

from uuid import uuid4

from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import HttpResponseBadRequest
from django.shortcuts import redirect
from django.urls import reverse

from control.gf_authz.permissions import gf_has_role
from .finance_access import can_edit_finance, require_finance_access
from .ledger_reporting import category_rules

FIELD = "finance.transaction_category"


def prepare_tree(request, alias, nodes):
    root = next((n for n in nodes if n["field_ref"] == FIELD), None)
    if not root:
        return nodes
    children = [n for n in nodes if n["parent_id"] == root["id"]]
    groups = {n["name"]: n for n in children if n["node_type"] == "group"}
    if not groups:
        return nodes
    if not (can_edit_finance(request) and gf_has_role(request, "tenant_admin")):
        return [n for n in nodes if n is not root and n["parent_id"] != root["id"]]
    root.update(fin_kind="root", immutable=True)
    rules = {r["id"]: r for r in category_rules(alias)}
    for group in groups.values():
        group.update(fin_kind="group", locked=True)
    for n in children:
        rule = rules.get(n["id"])
        if rule and rule["group"] in groups:
            n.update(
                parent_id=groups[rule["group"]]["id"],
                fin_kind="detail",
                keywords=rule["keywords"],
                treatment=rule["treatment"],
            )
    return nodes


def set_treatment(cur, category, treatment):
    if treatment:
        cur.execute(
            """INSERT INTO fin.category_reporting(category_id,treatment) VALUES(%s,%s)
            ON CONFLICT(category_id) DO UPDATE SET treatment=EXCLUDED.treatment""",
            [category, treatment],
        )
    else:
        cur.execute(
            "DELETE FROM fin.category_reporting WHERE category_id=%s", [category]
        )


def save_if_category(
    request, cur, node_id, parent_id, name, description, order, active
):
    # Called inside the settings transaction, including for crafted generic submissions.
    cur.execute(
        """SELECT r.id FROM ops.settings_nodes r
        JOIN ops.settings_nodes n ON n.id=r.id OR n.parent_id=r.id
        WHERE r.field_ref=%s AND n.id IN (%s,%s) LIMIT 1""",
        [FIELD, node_id, parent_id],
    )
    root = cur.fetchone()
    if not root:
        return None
    root = root[0]
    require_finance_access(request, write=True)
    if not gf_has_role(request, "tenant_admin"):
        raise PermissionDenied
    cur.execute("SELECT id FROM ops.settings_nodes WHERE id=%s FOR UPDATE", [root])
    cur.execute(
        "SELECT id,node_type,name FROM ops.settings_nodes WHERE parent_id=%s", [root]
    )
    children = {uid: (kind, label) for uid, kind, label in cur.fetchall()}
    if node_id and node_id not in children:
        return HttpResponseBadRequest(
            "다른 환경설정 항목을 거래 분류로 이동할 수 없습니다."
        )
    group = parent_id == root
    kind = "group" if group else "value"
    if not group and children.get(parent_id, ("",))[0] != "group":
        return HttpResponseBadRequest("상위 대분류를 선택하세요.")
    if request.POST.get("node_type") != kind or (
        node_id and children[node_id][0] != kind
    ):
        return HttpResponseBadRequest("대분류와 세부분류의 유형을 확인하세요.")
    if len(name) > 200 or any(
        uid != node_id and k == kind and label.strip().casefold() == name.casefold()
        for uid, (k, label) in children.items()
    ):
        return HttpResponseBadRequest("분류 이름은 200자 이내로 중복 없이 입력하세요.")
    treatment = request.POST.get("treatment")
    if not group and treatment not in ("income", "expense", "exclude", ""):
        return HttpResponseBadRequest("집계 기준을 확인하세요.")
    if node_id:
        cur.execute(
            """UPDATE ops.settings_nodes SET name=%s,description=%s,ord=%s,active=%s,
                       updated_at=now() WHERE id=%s""",
            [name, description, order, group or active, node_id],
        )
        if group:
            cur.execute(
                """UPDATE fin.category_detail d SET group_name=%s FROM ops.settings_nodes v
                         WHERE d.category_id=v.id AND v.parent_id=%s AND d.group_name=%s""",
                [name, root, children[node_id][1]],
            )
    else:
        cur.execute(
            """INSERT INTO ops.settings_nodes(parent_id,code,name,node_type,description,ord,active,locked)
                       VALUES(%s,%s,%s,%s,%s,%s,%s,true) RETURNING id""",
            [
                root,
                "fin_" + uuid4().hex,
                name,
                kind,
                description,
                order,
                group or active,
            ],
        )
        node_id = cur.fetchone()[0]
    if not group:
        cur.execute(
            """INSERT INTO fin.category_detail(category_id,group_name,keywords) VALUES(%s,%s,%s)
                       ON CONFLICT(category_id) DO UPDATE SET group_name=excluded.group_name,
                       keywords=excluded.keywords""",
            [node_id, children[parent_id][1], request.POST.get("keywords", "").strip()],
        )
        set_treatment(cur, node_id, treatment)
    messages.success(request, "입출금 분류를 저장했습니다.")
    return redirect(reverse("tenant:settings_page") + "?category=" + str(node_id))
