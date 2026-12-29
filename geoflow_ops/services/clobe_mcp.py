"""Allowlisted Codex MCP queries. No prompts, model turns, or finance writes."""

import json
import os
import subprocess
import tempfile
from contextlib import contextmanager
from datetime import datetime
from threading import Timer
from zoneinfo import ZoneInfo

from .clobe import digits, key, money


class Unavailable(Exception):
    pass


def binding(alias, org):
    try:
        item = json.loads(os.environ.get("GEOFLOW_CLOBE_BINDINGS", "{}"))[alias][org]
        if (
            item["company"]
            and isinstance(item["company"], str)
            and item["company"].strip() == item["company"]
            and isinstance(item.get("accounts"), dict)
            and all(type(v) is int and v > 0 for v in item["accounts"].values())
            and len(set(item["accounts"].values())) == len(item["accounts"])
        ):
            return item
    except (KeyError, ValueError, TypeError):
        pass
    return None


@contextmanager
def session(timeout=20):
    # The operator configures a dedicated Codex profile containing only Clobe.
    # Never inherit the web process's database credentials or cloud environment.
    home = os.environ.get("GEOFLOW_CLOBE_HOME", "")
    binary = os.environ.get("GEOFLOW_CLOBE_CLI", "")
    if not os.path.isabs(home) or not os.path.isabs(binary):
        raise Unavailable
    env = dict(
        CODEX_HOME=home, HOME=home, PATH="/usr/local/bin:/usr/bin:/bin", LANG="C.UTF-8"
    )
    with tempfile.TemporaryDirectory() as cwd:
        proc = subprocess.Popen(
            [binary, "app-server"],
            cwd=cwd,
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
        )
        timer = Timer(timeout, proc.kill)
        timer.start()
        serial = 0

        def rpc(method, params, notify=False):
            nonlocal serial
            serial += 1
            msg = dict(method=method, params=params)
            if not notify:
                msg["id"] = serial
            print(json.dumps(msg), file=proc.stdin, flush=True)
            if notify:
                return
            for line in proc.stdout:
                response = json.loads(line)
                if "method" in response:
                    if "id" in response:
                        raise Unavailable
                    continue
                if response.get("id") == serial and "result" in response:
                    return response["result"]
                raise Unavailable
            raise Unavailable

        try:
            rpc(
                "initialize",
                dict(
                    clientInfo=dict(name="geoflow", version="1"),
                    capabilities=dict(experimentalApi=True),
                ),
            )
            rpc("initialized", {}, True)
            thread = rpc(
                "thread/start", dict(ephemeral=True, sandbox="read-only", cwd=cwd)
            )["thread"]["id"]

            inventory = rpc(
                "mcpServerStatus/list",
                dict(threadId=thread, serverName="clobe", detail="toolsAndAuthOnly"),
            )
            servers = [item for item in inventory["data"] if item["name"] == "clobe"]
            if len(servers) != 1:
                raise Unavailable
            tools = servers[0]["tools"]

            def query(name, args):
                if name not in {
                    "get_my_context",
                    "get_labels",
                    "get_labeled_transactions",
                    "get_tax_invoices",
                    "preview_tax_invoice_bank_links",
                }:
                    raise Unavailable
                schema = tools[name]["inputSchema"]
                params = (
                    {"input": args} if "input" in schema.get("properties", {}) else args
                )
                result = rpc(
                    "mcpServer/tool/call",
                    dict(
                        threadId=thread,
                        server="clobe",
                        tool=name,
                        arguments=params,
                    ),
                )
                if result.get("isError"):
                    raise Unavailable
                data = result.get("structuredContent")
                if data is None:
                    data = json.loads(result["content"][0]["text"])
                if not isinstance(data, dict):
                    raise Unavailable
                return data.get("data", data)

            yield query
        finally:
            timer.cancel()
            proc.kill()
            proc.wait()
            proc.stdout.close()
            proc.stdin.close()


def records(data, *aliases):
    for key in ("content", *aliases):
        if key in data:
            values = data[key]
            if isinstance(values, list) and all(isinstance(x, dict) for x in values):
                return values
            break
    raise Unavailable


def pages(query, company, start, end, kind=None, **filters):
    bank = kind is None
    args = dict(
        companyId=company,
        startDate=str(start),
        endDate=str(end),
        size=100,
        compact=False,
        **filters,
    )
    if not bank:
        args["type"] = kind
    cursors = set()
    total = None
    count = 0
    for page in range(500):
        if bank:
            data = query("get_labeled_transactions", args.copy())
            items = records(data, "transactions", "items")
        else:
            data = query("get_tax_invoices", dict(args, page=page))
            items = records(data, "taxInvoices", "items", "invoices")
            if data.get("page", page) != page:
                raise Unavailable
        if "content" in data and type(data.get("hasNext")) is not bool:
            raise Unavailable
        if "totalElements" in data:
            if total is None:
                total = data["totalElements"]
            if type(total) is not int or total != data["totalElements"]:
                raise Unavailable
        count += len(items)
        yield from items
        cursor = data.get("nextCursor")
        if not data.get("hasNext", bool(cursor)):
            if total is not None and count != total:
                raise Unavailable
            return
        if not items:
            raise Unavailable
        if bank:
            if not cursor or cursor in cursors:
                raise Unavailable
            cursors.add(cursor)
            args["cursor"] = cursor
    raise Unavailable


def bank_match(query, config, source):
    company = config["company"]
    account = config["accounts"].get(source["aid"])
    if type(account) != int or account <= 0 or not source["fp"]:
        raise Unavailable
    verify_company(query, company, source["biz"])
    day = str(source["day"])
    found = []
    for item in pages(query, company, day, day, accountId=account):
        if item["accountId"] != account:
            continue
        dt = datetime.fromisoformat(item["transactionAt"])
        if dt.tzinfo:
            dt = dt.astimezone(ZoneInfo("Asia/Seoul")).replace(tzinfo=None)
        plus, minus = money(item["inAmount"]), money(item["outAmount"])
        if str(dt.date()) != day or (plus, minus) != source["amounts"]:
            continue
        if (
            key(
                source["org"],
                "bank",
                source["aid"],
                str(dt),
                plus,
                minus,
                money(item["afterBalance"]),
            )
            == source["fp"]
        ):
            found.append(item)
    if len(found) != 1:
        raise Unavailable
    hit = found[0]
    if (
        "memo" not in hit
        or not isinstance(hit["memo"], (str, type(None)))
        or type(hit["transactionId"]) != int
    ):
        raise Unavailable
    return hit


def preview_link(query, company, hit, invoice):
    label = hit.get("labelId")
    if (
        not label
        or hit.get("hasEvidence") is not False
        or hit.get("linkedTaxInvoiceId")
    ):
        raise Unavailable
    amount = int(invoice["amount"])
    if not invoice["approval"] or amount <= 0 or money(hit["labelAmount"]) != amount:
        raise Unavailable
    day = str(invoice["day"])
    matches = [
        x
        for x in pages(query, company, day, day, invoice["kind"])
        if x["id"] == invoice["approval"]
        and x["type"] == invoice["kind"]
        and money(x["totalAmount"]) == amount
        and money(x["unmappedAmount"]) == amount
    ]
    if len(matches) != 1:
        raise Unavailable
    link = dict(
        bankTransactionId=hit["transactionId"],
        labelId=label,
        taxInvoiceId=matches[0]["id"],
        type=invoice["kind"],
        amount=amount,
    )
    result = query(
        "preview_tax_invoice_bank_links", dict(companyId=company, links=[link])
    )
    if (
        result["newLinkCount"] != 1
        or result["alreadyLinkedCount"] != 0
        or result["newLinkTotal"] != amount
        or len(result["items"]) != 1
        or result["items"][0]["invoiceRemainingAfter"] != 0
        or result["items"][0]["bankUnlinkedAfter"] != 0
    ):
        raise Unavailable


def verify_company(query, company, biz):
    biz = digits(biz)
    companies = query("get_my_context", {})["companies"]
    if (
        len(biz) != 10
        or sum(
            c["companyId"] == company and digits(c["businessRegNo"]) == biz
            for c in companies
        )
        != 1
    ):
        raise Unavailable


def readiness(config):
    """Report prerequisites only. A configured CLI is not proof of OAuth."""
    binary = os.environ.get("GEOFLOW_CLOBE_CLI", "")
    home = os.environ.get("GEOFLOW_CLOBE_HOME", "")
    if not (
        os.path.isabs(binary) and os.path.isfile(binary) and os.access(binary, os.X_OK)
    ):
        return "서버 Codex 실행 파일 설정 필요"
    if not (
        os.path.isabs(home) and os.access(os.path.join(home, "config.toml"), os.R_OK)
    ):
        return "서버 전용 클로브 프로필 설정 필요"
    if not config:
        return "귀속회사 연결 설정 필요"
    return ""


def read_categories(query, company):
    """Only return account names. Do not retain raw MCP output in the session."""
    groups = {}
    seen = set()
    children = 0
    for page in range(50):
        data = query(
            "get_labels", dict(companyId=company, type="CATEGORY", size=100, page=page)
        )
        labels = data["categoryLabels"]
        if not isinstance(labels, list) or type(data["hasNext"]) is not bool:
            raise Unavailable
        for item in labels:
            uid = item["categoryId"]
            if type(uid) != int or uid in seen:
                raise Unavailable
            seen.add(uid)
            path = [
                v
                for v in (
                    item.get("category1"),
                    item.get("category2"),
                    item.get("category3"),
                )
                if v
            ]
            if not path or not all(isinstance(v, str) for v in path):
                raise Unavailable
            parent = " / ".join(path[:-1]) or "기본 계정"
            groups.setdefault(parent, []).append(path[-1])
            children += len(item.get("companyDetailedCategories") or [])
        if not data["hasNext"]:
            if not seen or data.get("totalElements", len(seen)) != len(seen):
                raise Unavailable
            return groups, len(seen), children
        if not labels:
            raise Unavailable
    raise Unavailable


def diagnose(config, biz, sample=None):
    """Two distinct Codex processes, no model turn or database updates."""
    result = dict(phase="첫 번째 Codex 실행", verified=0, account=False, groups={})
    try:
        for attempt in (1, 2):
            result["phase"] = f"Codex 실행 및 MCP 초기화 ({attempt}/2)"
            with session(timeout=11) as query:
                result["phase"] = f"인증 및 귀속회사 확인 ({attempt}/2)"
                verify_company(query, config["company"], biz)
                result["verified"] = attempt
                if attempt == 1:
                    result["phase"] = "계정 목록 조회"
                    groups, count, children = read_categories(query, config["company"])
                    result.update(groups=groups, count=count, children=children)
                elif sample:
                    result["phase"] = "계좌와 거래 원본 대조"
                    bank_match(query, config, sample)
                    result["account"] = True
        result["phase"] = ""
    except (
        Unavailable,
        OSError,
        KeyError,
        TypeError,
        ValueError,
        IndexError,
        AttributeError,
        OverflowError,
    ):
        # Do not expose tool output, financial identifiers, auth prompts or paths.
        pass
    return result
