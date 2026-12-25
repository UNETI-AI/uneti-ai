"""Phòng ban và nhân viên: màn hình quản lý và nhà cấp quyền. Mọi quy tắc nằm ở server/departments.py; ở đây chỉ nối
chúng vào lõi và trả dữ liệu cho trang.

Trang mở được cho chủ máy và trưởng phòng (departments.HEAD_PATHS). Mỗi lệnh đều được departments.py kiểm lại theo
người đang đăng nhập, không tin gì màn hình gửi lên ngoài nội dung lệnh."""
import asyncio
import json
import os
from pathlib import Path

from fastapi.responses import HTMLResponse, JSONResponse

import departments as dep
import identity
import localefmt

HERE = Path(__file__).resolve().parent
MAX_BODY = 512 * 1024


def _refused(e):
    return JSONResponse({"ok": False, "error": e.text, "code": e.code}, status_code=403 if e.code == "forbidden" else 400)


async def _page(request, ctx):
    return HTMLResponse(await asyncio.to_thread((HERE / "page.html").read_text, encoding="utf-8"),
                        headers={"Cache-Control": "no-store"})


async def _data(request, ctx):
    try:
        return await asyncio.to_thread(dep.snapshot, identity.of(request))
    except dep.DepartmentError as e:
        return _refused(e)


async def _usage(request, ctx):
    try:
        return await asyncio.to_thread(dep.usage, identity.of(request), request.query_params.get("days") or 7,
                                       ctx.usage_for)
    except dep.DepartmentError as e:
        return _refused(e)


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
        dep.delete_department(who, did)
    elif act == "common":
        dep.set_common(who, b.get("brains"))
    else:
        raise dep.DepartmentError("bad_action", "Không có lệnh này.", "No such command.")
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
    try:
        return {"ok": True, **(await asyncio.to_thread(_run, ctx, identity.of(request), body) or {})}
    except dep.DepartmentError as e:
        return _refused(e)


def register(ctx):
    if os.environ.get("UNETI_DEPARTMENTS", "").strip().lower() == "off":
        return           # the tests of the original app bring their own permission provider, and there is one slot
    ctx.register_permission_provider(dep.answer, kinds=dep.KINDS)
    ctx.register_http("", _page)
    ctx.register_http("data", _data)
    ctx.register_http("usage", _usage)
    ctx.register_http("do", _do, methods=("POST",))
