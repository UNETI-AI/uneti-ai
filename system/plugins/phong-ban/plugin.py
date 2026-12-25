"""Phòng ban và nhân viên: màn hình quản lý và nhà cấp quyền. Mọi quy tắc nằm ở server/departments.py và
server/department_skills.py; ở đây chỉ nối chúng vào lõi và trả dữ liệu cho trang.

Trang mở được cho chủ máy và mọi người có phòng (departments.PATHS): trưởng phòng thấy phòng mình, nhân viên chỉ thấy phần
của mình. Mỗi lệnh đều được kiểm lại theo người đang đăng nhập, không tin gì màn hình gửi lên ngoài nội dung lệnh."""
import asyncio
import json
import os
from pathlib import Path

from fastapi.responses import HTMLResponse, JSONResponse, Response

import department_skills as skills
import departments as dep
import identity
import localefmt

HERE = Path(__file__).resolve().parent
MAX_BODY = 512 * 1024


def _refused(e):
    return JSONResponse({"ok": False, "error": e.text, "code": e.code}, status_code=403 if e.code == "forbidden" else 400)


def _as_server(fn, *a):
    """Run the store's own work as the server's. `departments` takes the person as an argument and checks it itself, while
    the core's helpers below it ask who is acting, and would hide the departments' brains from the owner's request."""
    token = identity.bind_connection(identity.NOBODY)
    try:
        return fn(*a)
    finally:
        identity.reset_connection(token)


async def _off(fn, *a):
    return await asyncio.to_thread(_as_server, fn, *a)


async def _page(request, ctx):
    return HTMLResponse(await asyncio.to_thread((HERE / "page.html").read_text, encoding="utf-8"),
                        headers={"Cache-Control": "no-store"})


async def _ai_js(request, ctx):
    # The core offers a place for this on the Models and Account pages. This copy draws it all on its own page.
    return Response("window.JBAI={load:function(){return Promise.resolve({supported:false})},accounts:function(){return {}}};",
                    media_type="application/javascript")


def _view(who):
    """The whole page's data for the owner and heads, the person's own part for anyone else."""
    if who.is_owner or (dep.rights_of(who.user_id) or {}).get("head"):
        out = dep.snapshot(who)
        out["waiting"] = skills.waiting(who)
        if not who.is_owner:
            out["skills"] = skills.of_department(out["departments"][0]["id"])
            out["drafts"] = _drafts(who)
        return out
    return _mine(who)


def _mine(who):
    return {**dep.mine(who), "skills": skills.of_person(who.user_id)}


async def _data(request, ctx):
    try:
        return await _off(_view, identity.of(request))
    except dep.DepartmentError as e:
        return _refused(e)


async def _me(request, ctx):
    try:
        return await _off(_mine, identity.of(request))
    except dep.DepartmentError as e:
        return _refused(e)


async def _usage(request, ctx):
    try:
        return await _off(dep.usage, identity.of(request), request.query_params.get("days") or 7, ctx.usage_for)
    except dep.DepartmentError as e:
        return _refused(e)


# ---- assistants people drafted: the head reads and approves them, the owner cannot open that brain -------------------------

def _dept_brain(who):
    did = dep.scope(who)
    if not did:
        raise dep.DepartmentError("forbidden", "Việc này của trưởng phòng.", "This is for the head of the department.")
    name = dep._load()["departments"][did]["brain"]
    return name, dep._brains_dir() / name


def _drafts(who):
    import account_agents
    name, root = _dept_brain(who)
    return account_agents.pending(name, root)


def _approve(who, b):
    import account_agents
    name, root = _dept_brain(who)
    why = account_agents.approve(name, root, str(b.get("what") or ""), str(b.get("slug") or ""), str(b.get("hash") or ""))
    if why:
        raise dep.DepartmentError(why, "Bản nháp này vừa đổi hoặc không còn. Tải lại trang rồi xem lại.",
                                  "This draft changed or is gone. Reload the page and read it again.")


# ---- commands ---------------------------------------------------------------------------------------------------------

def _link(ctx, uid, reset):
    """A one-time link for the person to set its own password, or why there is none. The page adds its own address."""
    try:
        got = ctx.create_invite(uid, reset=reset)
        return {"id": uid, "path": got["url_path"], "expires": got["expires"]}
    except Exception as e:  # noqa: BLE001 - invites.InviteError and anything else: said, never hidden
        code = getattr(e, "code", type(e).__name__)
        print(f"[phong-ban] invite of {uid}: {code}")
        return {"id": uid, "path": "", "error": str(code)}


def _run(ctx, who, b):
    act = str(b.get("action") or "")
    uid, did = str(b.get("id") or ""), str(b.get("dept") or "")
    if act == "add":
        ids = dep.add_people(who, did, b.get("people"))
        return {"links": [_link(ctx, i, False) for i in ids]}
    if act == "invite":
        dep.may_invite(who, uid)
        rec = ctx.accounts().get(uid) or {}
        return {"links": [_link(ctx, uid, bool(rec.get("has_password")))]}
    if act == "person":
        dep.update_person(who, uid, b.get("name"), b.get("title"), b.get("email"), b.get("rights"))
    elif act == "lock":
        dep.set_locked(who, uid, b.get("locked") is True)
    elif act == "remove":
        return dep.remove_person(who, uid, ctx.hand_over)
    elif act == "own_brain":
        dep.give_own_brain(who, uid)
    elif act == "role":
        dep.set_role(who, uid, b.get("role"))
    elif act == "move":
        dep.move_person(who, uid, did)
    elif act == "adopt":
        dep.adopt(who, uid, did)
    elif act == "department_new":
        return {"id": dep.create_department(who, b.get("name"), b.get("brain"), b.get("rights"), b.get("pool_day"))}
    elif act == "department":
        dep.update_department(who, did, b.get("name"), b.get("rights"), b.get("pool_day"))
    elif act == "department_delete":
        left = {}
        # A person's own AI and connections are named by each removal; they are signed out with the department's.
        def one(u, to):
            for k, v in dep.held_by(u).items():
                left.setdefault(k, []).extend(v)
            return ctx.hand_over(u, to)
        held = dep.delete_department(who, did, str(b.get("people") or ""), str(b.get("to") or ""), one)
        return {"held": {k: held.get(k, []) + left.get(k, []) for k in ("ai", "conns")}}
    elif act == "common":
        dep.set_common(who, b.get("brains"))
    elif act == "school":
        dep.set_school(who, b.get("brain"), b.get("up"))
    elif act == "up":
        dep.set_up(who, did, b.get("up"))
        skills.sweep(everything=False)
    elif act == "skill_look":
        return {"skill": skills.look(who, b.get("skill"))}
    elif act == "skill":
        skills.decide(who, b.get("skill"), str(b.get("how") or ""))
    elif act == "draft":
        _approve(who, b)
    elif act == "ai_key":
        return {"id": dep.add_ai_key(who, str(b.get("card") or ""), b.get("key"), b.get("label"), b.get("dept_wide") is True)}
    elif act == "ai_drop":
        card, _, account = uid.partition("|")
        dep.remove_ai(who, card, account)
    elif act == "conn_level":
        dep.set_connection_level(who, uid, b.get("level"))
    else:
        raise dep.DepartmentError("bad_action", "Không có lệnh này.", "No such command.")
    return {}


async def _sign_out(held) -> None:
    """Take away what a closed department or a removed person had signed in. What fails is said in the log: it is already
    nobody's, so no turn runs on it."""
    import ai_accounts
    import purge
    for key in (held or {}).get("ai") or []:
        card, _, account = key.partition("|")
        if not await asyncio.to_thread(ai_accounts.remove, card, account):
            print(f"[phong-ban] AI account {card} of a closed account is still signed in")
        await asyncio.to_thread(dep.ai_removed, card, account)
    for cid in (held or {}).get("conns") or []:
        got = await purge.purge_connection(cid)
        if not got.get("ok"):
            print(f"[phong-ban] connection {cid} of a closed account is still there: {got.get('error')}")
        await asyncio.to_thread(dep.forget_connection, cid)


# ---- own connections ----------------------------------------------------------------------------------------------------

def _shown_fields(con):
    return [{"key": f.get("key"), "label": f.get("label") or f.get("key"), "placeholder": f.get("placeholder") or "",
             "optional": bool(f.get("optional")), "multiline": bool(f.get("multiline"))}
            for f in ((con or {}).get("auth") or {}).get("fields") or [] if f.get("key")]


def _school_client(con):
    """A connection of the school whose sign-in app this connector can borrow (Google asks for one), or ""."""
    import mcp_catalog
    import mcp_store
    family = mcp_catalog.key_family(con)
    if not family:
        return ""
    for c in mcp_store.list_connections():
        if mcp_catalog.key_family(mcp_catalog.get(c.get("connector_id"))) == family:
            have = mcp_store.connection_secrets(c["id"])
            if have.get("client_id") and have.get("client_secret"):
                return c["id"]
    return ""


def _connectors(who):
    import mcp_catalog
    r = dep.rights_of(who.user_id)
    out = []
    for c in dep.connector_catalog():
        if not r or not dep._may_connect(r["add_conn"], c["id"]):
            continue
        con = mcp_catalog.get(c["id"]) or {}
        auth = con.get("auth") or {}
        borrowed = bool(auth.get("type") == "oauth" and _school_client(con))
        out.append({"id": c["id"], "name": c["name"], "about": con.get("description") or "", "type": auth.get("type"),
                    "guide": auth.get("guide") or "", "guide_url": auth.get("guide_url") or "", "risk": con.get("risk") or "",
                    "fields": [f for f in _shown_fields(con) if not (borrowed and f["key"] in ("client_id", "client_secret"))]})
    return out


_ADDRESS = ("base_url", "publication_url", "url", "server_url", "docs_url")


async def _public_addresses(fields) -> bool:
    """Every address a person typed is a public one: the server never calls a machine of the school's own network for them."""
    import oauth_mcp
    for k, v in fields.items():
        if (k in _ADDRESS or str(v).lower().startswith(("http://", "https://"))) and str(v).strip():
            if not await oauth_mcp._public_https_url(str(v).strip()):
                return False
    return True


async def _connect(request, who, b):
    """Add an own connection. With a key it is tried at once and kept only when it works; a web sign-in answers with the
    address to open, and the core's own callback finishes it."""
    import cred_exchange
    import mcp_catalog
    import mcp_hub
    import mcp_store
    import oauth_mcp
    import web_security
    con_id = str(b.get("connector") or "")
    dept = await asyncio.to_thread(dep.may_add_connection, who, con_id, b.get("dept_wide") is True)
    con = mcp_catalog.get(con_id) or {}
    asked = {f["key"] for f in _shown_fields(con)}
    raw = b.get("fields") if isinstance(b.get("fields"), dict) else {}
    fields = {k: str(v)[:20000] for k, v in raw.items() if k in asked and v}
    if not await _public_addresses(fields):
        raise dep.DepartmentError("address", "Địa chỉ phải bắt đầu bằng https:// và nằm trên Internet, không phải máy trong mạng trường.",
                                  "The address must start with https:// and be on the public Internet.")
    oauth = (con.get("auth") or {}).get("type") == "oauth"
    fields = await asyncio.to_thread(lambda: mcp_store.reuse_client_fields(con, fields, _school_client(con) if oauth else ""))
    if not oauth:
        fields, why = await asyncio.to_thread(cred_exchange.run, con, fields)
        if why:
            raise dep.DepartmentError("connect", why, why)
    label = str(b.get("label") or "").strip()[:60]
    level = b.get("level") if b.get("level") in dep.LEVELS[1:] else "readonly"
    cid, why = await asyncio.to_thread(mcp_store.add_connection, con_id, {
        "label": label, "fields": fields, "auth": "oauth" if oauth else None, "holder": who.user_id, "dept": dept, "perm": "full"})
    if why:
        raise dep.DepartmentError("connect", why, why)
    try:
        if oauth:
            redirect = web_security.external_base(
                request.url.scheme, request.url.netloc, request.headers.get("x-forwarded-proto", ""),
                request.headers.get("x-forwarded-host", "")) + "/connect/oauth/callback"
            got = await oauth_mcp.start_auth(cid, redirect)
            if not got.get("ok") or not got.get("url"):
                raise dep.DepartmentError("connect", got.get("error") or "Không mở được trang đăng nhập.",
                                          got.get("error") or "Could not open the sign-in page.")
            await asyncio.to_thread(dep.hold_connection, who, cid, dept, level)
            return {"id": cid, "url": got["url"]}
        got = await mcp_hub.validate_connection(cid)
        if not got.get("ok"):
            raise dep.DepartmentError("connect", got.get("error") or "Không kết nối được. Kiểm tra lại khoá.",
                                      got.get("error") or "Could not connect. Check the key.")
        if got.get("label") and not label:
            await asyncio.to_thread(mcp_store.update_connection, cid, {"label": got["label"]})
        await asyncio.to_thread(dep.hold_connection, who, cid, dept, level)
        return {"id": cid}
    except BaseException:
        oauth_mcp.forget(cid)
        await asyncio.to_thread(mcp_store.delete_connection, cid)
        raise


async def _drop_connection(who, cid):
    import purge
    await asyncio.to_thread(dep.may_drop_connection, who, cid)
    got = await purge.purge_connection(cid)
    if not got.get("ok"):
        raise dep.DepartmentError("connect", got.get("error") or "Chưa gỡ được.", got.get("error") or "Could not remove it.")
    await asyncio.to_thread(dep.forget_connection, cid)
    return {}


async def _do(request, ctx):
    try:
        if int(request.headers.get("content-length") or 0) > MAX_BODY:
            raise ValueError
        body = json.loads(await request.body() or b"{}")
        if not isinstance(body, dict):
            raise ValueError
    except (ValueError, RecursionError):
        return JSONResponse({"ok": False, "error": localefmt.chu("Dữ liệu gửi lên không đúng.", "Bad request.")}, 400)
    who = identity.of(request)
    act = body.get("action")
    try:
        if act == "connect":
            return {"ok": True, **await _connect(request, who, body)}
        if act == "conn_drop":
            return {"ok": True, **await _drop_connection(who, str(body.get("id") or ""))}
        if act == "connectors":
            return {"ok": True, "connectors": await _off(_connectors, who)}
        out = await _off(_run, ctx, who, body) or {}
        await _sign_out(out.pop("held", None))
        return {"ok": True, **out}
    except dep.DepartmentError as e:
        return _refused(e)


def register(ctx):
    if os.environ.get("UNETI_DEPARTMENTS", "").strip().lower() == "off":
        return           # the tests of the original app bring their own permission provider, and there is one slot
    ctx.register_permission_provider(dep.answer, kinds=dep.KINDS)
    ctx.on_ai_account(dep.ai_added, dep.ai_removed)
    ctx.register_http("", _page)
    ctx.register_http("ai.js", _ai_js)
    ctx.register_http("data", _data)
    ctx.register_http("me", _me)
    ctx.register_http("usage", _usage)
    ctx.register_http("do", _do, methods=("POST",))
    skills.start()
