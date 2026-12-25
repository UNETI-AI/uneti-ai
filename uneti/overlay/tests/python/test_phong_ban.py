"""Phòng ban và nhân viên (server/departments.py, system/plugins/phong-ban), qua đúng ứng dụng thật.

    python tests/run.py phong_ban      (không cần mạng, không gọi AI)

Phải đúng:
1. Mặc định là không: tài khoản không thuộc phòng nào không mở được gì, kể cả khi đã đăng nhập.
2. Người phòng này không thấy, không đọc, không ghi bộ não phòng khác, bộ não chung chỉ đọc, bộ não riêng chỉ của mình.
3. Trưởng phòng chỉ quản được nhân viên thường của phòng mình, không tự nâng quyền, không đổi quyền phòng.
4. Quyền riêng của một người không bao giờ vượt quyền của phòng, và hạ quyền phòng thì hạ theo ngay.
5. Khoá, chuyển phòng, xoá có hiệu lực ngay ở câu hỏi quyền kế tiếp.
6. Hạn mức lượt theo người và theo phòng chặn thật, ở đúng chỗ mọi lượt chat đi qua.
7. Đường dẫn mời dùng được để vào thật. Trang và menu chỉ hiện với chủ máy và trưởng phòng.
"""
from _paths import ROOT, SERVER  # noqa: E402,F401
import json
import os
import tempfile
from pathlib import Path

_TMP = Path(tempfile.mkdtemp(prefix="uneti-phongban-"))
for _b in ("DaoTao", "TaiChinh", "QuyChe", "RiengChuMay"):
    (_TMP / "brains" / _b).mkdir(parents=True)
os.environ["UNETI_STATE_DIR"] = str(_TMP / "state")
os.environ["BRAINS_DIR"] = str(_TMP / "brains")
os.environ["UNETI_REQUIRE_LOGIN"] = "1"
os.environ["UNETI_DEPARTMENTS"] = "on"
os.environ["UNETI_SKILL_SWEEP"] = "0"
os.environ["UNETI_FRESH"] = "1"      # as people run it: a change must show at once all the same

from fastapi.testclient import TestClient      # noqa: E402
import access           # noqa: E402
import accounts         # noqa: E402
import config as c      # noqa: E402
import departments as dep  # noqa: E402
import identity         # noqa: E402
import main             # noqa: E402
import own_sub_brain    # noqa: E402
import sub_brain        # noqa: E402

_fails = []


def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  {detail}" if detail and not cond else ""))
    if not cond:
        _fails.append(name)


OWNER = identity.owner("session")


def who(uid):
    return identity.user(uid, "session")


def client(user=None):
    cl = TestClient(main.app)
    if user is not None:
        cl.cookies.set("uneti_session", c.new_session("", "", **({"user": user} if user != "owner" else {})))
    return cl


def refused(fn, *a, code="forbidden", **k):
    try:
        fn(*a, **k)
        return False
    except dep.DepartmentError as e:
        return e.code == code


# ---- before the owner has a password ----
check("the plugin holds the permission slot", access.provider_active() and access.provider_name() == "phong-ban",
      access.provider_name())
d_tmp = dep.create_department(OWNER, "Tạm", "DaoTao")
check("no person can be added before the owner has a password",
      refused(dep.add_people, OWNER, d_tmp, [{"name": "Ai Đó"}], code="owner_has_no_password"))
dep.delete_department(OWNER, d_tmp)
cfg = c.read_settings()
cfg["auth"] = {"username": "admin", **dict(zip(("password_hash", "salt"), c.hash_password("matkhau123")))}
c.write_settings(cfg)

# ---- the owner sets up, through the page's own routes ----
own = client("owner")
do = lambda cl, **b: cl.post("/ext/phong-ban/do", json=b)       # noqa: E731
r = own.get("/ui/plugin-menu").json()
item = next((i for i in r["items"] if i["slug"] == "phong-ban"), {})
check("the menu item stands in the staff slot and nothing is locked", item.get("unlocks") == "staff" and r["locked"] == [], r)
check("the page opens for the owner", own.get("/ext/phong-ban/").status_code == 200)
A = do(own, action="department_new", name="Phòng Đào tạo", brain="DaoTao").json()["id"]
B = do(own, action="department_new", name="Phòng Tài chính", brain="TaiChinh").json()["id"]
check("two departments cannot share a brain",
      do(own, action="department_new", name="Phòng 3", brain="TaiChinh").json().get("code") == "brain_taken")
check("a brain path outside the list is refused",
      do(own, action="department_new", name="Phòng 3", brain="../state").json().get("code") == "bad_brain")
check("the shared store is set", do(own, action="common", brains=["QuyChe"]).json()["ok"])
r = do(own, action="add", dept=A, people=[{"name": "Nguyễn Văn An", "title": "Trưởng phòng"},
                                          {"name": "Trần Thị Bình", "email": "binh@truong.edu.vn"},
                                          {"name": "Trần Thị Bình"}]).json()
links = {x["id"]: x["path"] for x in r["links"]}
check("sign-in names come from the names, twins get a number", list(links) == ["nguyenvanan", "tranthibinh", "tranthibinh2"], r)
check("every new person gets a link", all(p.startswith("/invite#") for p in links.values()), r)
for n in ("Lê Đức", "Phạm Hà"):
    do(own, action="add", dept=B, people=[{"name": n}])
AN, BINH, BINH2, DUC, HA = "nguyenvanan", "tranthibinh", "tranthibinh2", "leduc", "phamha"
check("new accounts read Vietnamese", accounts.default_language(BINH) == "vi", accounts.default_language(BINH))

# ---- the invite link works for real ----
page = client()
tok = links[BINH].split("#", 1)[1]
r = page.post("/invite/redeem", json={"token": tok, "password": "matkhau-binh-1"})
if r.status_code == 404:                     # the route's name is the core's; find it rather than guess
    path = next(x.path for x in main.app.routes if "invite" in getattr(x, "path", "") and "POST" in (x.methods or ()))
    r = page.post(path, json={"token": tok, "password": "matkhau-binh-1"})
check("the person sets a password through the link", r.status_code == 200 and r.json().get("ok"), r.text[:200])
check("and signs in with it", accounts.sign_in(BINH, "matkhau-binh-1") == BINH)
for u in (AN, BINH2, DUC, HA):
    accounts.set_password(u, "matkhau-" + u)

# ---- heads ----
do(own, action="role", id=AN, role="head")
do(own, action="role", id=DUC, role="head")
an, binh, duc = client(AN), client(BINH), client(DUC)
d = an.get("/ext/phong-ban/data").json()
check("a head sees its own department only", [x["id"] for x in d["departments"]] == [A]
      and {p["id"] for p in d["people"]} == {AN, BINH, BINH2} and "brains" not in d and "strays" not in d, d)
check("nothing about the other department leaks to the head", "Tài chính" not in json.dumps(d, ensure_ascii=False)
      and DUC not in json.dumps(d), "")
d = binh.get("/ext/phong-ban/data").json()
check("staff get their own part of the page only", d.get("view") == "me" and "people" not in d and "departments" not in d
      and AN not in json.dumps(d), d)
check("and none of the commands over others", [do(binh, action="lock", id=BINH2, locked=True).status_code,
      do(binh, action="add", dept=A, people=[{"name": "X"}]).status_code, binh.get("/ext/phong-ban/usage").status_code] == [403] * 3)
check("nobody signed out gets them", client().get("/ext/phong-ban/data").status_code == 401)
check("the menu shows the item to everyone in a department",
      [bool(x.get("/ui/plugin-menu").json()["items"]) for x in (an, binh)] == [True, True])
check("a head adds staff to its department", do(an, action="add", dept=A, people=[{"name": "Vũ Mới"}]).json()["ok"])
check("a head cannot reach another department", all(x.status_code == 403 for x in (
    do(an, action="add", dept=B, people=[{"name": "Chui Vào"}]), do(an, action="invite", id=HA), do(an, action="lock", id=HA, locked=True),
    do(an, action="remove", id=HA), do(an, action="person", id=HA, name="x", rights={}), do(an, action="own_brain", id=HA))))
check("a head cannot do the owner's work", all(x.status_code == 403 for x in (
    do(an, action="role", id=BINH, role="head"), do(an, action="move", id=BINH, dept=B), do(an, action="department", dept=A, rights={"write": True}),
    do(an, action="department_new", name="X", brain="RiengChuMay"), do(an, action="department_delete", dept=A),
    do(an, action="common", brains=["RiengChuMay"]), do(an, action="adopt", id=BINH, dept=A))))
check("a head cannot change itself or another head", do(an, action="person", id=AN, rights={"write": True}).status_code == 403)
check("a head reaches no owner route", an.get("/settings").status_code == 403 and an.get("/brains").status_code == 403)
check("the page's commands refuse another site", own.post("/ext/phong-ban/do", json={"action": "department_delete", "dept": B},
                                                         headers={"origin": "https://evil.example"}).status_code == 403)

# ---- brains ----
check("no private brain before the first visit", not own_sub_brain.find(BINH))
from concurrent.futures import ThreadPoolExecutor  # noqa: E402
with ThreadPoolExecutor(4) as ex:        # the first page asks several things at once
    opened = list(ex.map(lambda _: Path(main._member_default_brain(BINH)).name, range(4)))
check("the first page opens on the private brain, whichever request comes first",
      len(set(opened)) == 1 and opened[0] != "DaoTao" and len(own_sub_brain.find(BINH)) == 1, opened)
for u in (AN, HA, DUC):
    main._member_brains_sync(u)
own_binh = own_sub_brain.find(BINH)[0]["folder"]
check("each person got a private brain under the department's", sub_brain.declared_parent(_TMP / "brains" / own_binh) == "DaoTao")
see = lambda u: {b for b in ("DaoTao", "TaiChinh", "QuyChe", "RiengChuMay", own_binh) if access.brain_allowed(u, b)}  # noqa: E731
check("staff open their department's, the shared and their own brain", see(BINH) == {"DaoTao", "QuyChe", own_binh}, see(BINH))
check("the head does not open a person's private brain", see(AN) == {"DaoTao", "QuyChe"}, see(AN))
check("the other department opens neither", see(HA) == {"TaiChinh", "QuyChe"}, see(HA))
check("staff only read, the head writes, nobody writes the shared store",
      [access.brain_writable(BINH, "DaoTao"), access.brain_writable(AN, "DaoTao"), access.brain_writable(AN, "QuyChe"),
       access.brain_writable(AN, "TaiChinh"), access.brain_writable(BINH, own_binh)] == [False, True, False, False, True])
names = {Path(b["path"]).name for b in binh.get("/me/brains").json()["brains"]}
check("the brain picker shows the same", names == {"DaoTao", "QuyChe", own_binh}, names)
accounts.create("lac", "Lạc")
accounts.set_password("lac", "matkhau-lac-1")
check("an account of no department opens nothing", see("lac") == set() and client("lac").get("/me/brains").status_code == 403)
check("and the owner is told", dep.snapshot(OWNER)["strays"] == ["lac"])

# ---- rights: the person's part never exceeds the department's ----
do(own, action="department", dept=A, rights={"background": "reminder", "share": True, "agents": "use", "turns_day": 10,
                                             "connections": {"gmail1": "safe"}, "channels": ["telegram"]})
do(an, action="person", id=BINH, rights={"write": True, "background": "loop", "agents": "edit", "turns_day": 999,
                                        "connections": {"gmail1": "full", "bank": "full"}, "models": ["*"], "channels": ["telegram", "zalo"]})
R = dep.rights_of(BINH)
check("a head cannot give more than the department has",
      (R["write"], R["background"], R["agents"], R["turns_day"], R["connections"], R["models"], R["channels"])
      == (False, "reminder", "use", 10, {"gmail1": "safe"}, [], ["telegram"]), R)
check("the core gets the same answers", (access.background_level(who(BINH)), access.connection_level(BINH, "gmail1"),
      access.connection_level(BINH, "bank"), access.channel_allowed(BINH, "zalo"), access.model_allowed(BINH, "openai", ""),
      access.share_allowed(who(BINH), "link")) == ("reminder", "safe", "", False, False, True))
do(an, action="person", id=BINH, rights={"connections": {"gmail1": ""}, "share": False})
check("a head takes a right away from one person only", access.connection_level(BINH, "gmail1") == ""
      and access.connection_level(BINH2, "gmail1") == "safe" and not access.share_allowed(who(BINH), "link"))
do(own, action="department", dept=A, rights={"connections": {}, "background": ""})
check("lowering the department lowers everyone at once", access.connection_level(BINH2, "gmail1") == ""
      and access.background_level(who(AN)) == "")
check("assistants of another department are closed", access.agent_allowed(who(BINH), "agent", "use", "DaoTao")
      and not access.agent_allowed(who(BINH), "agent", "use", "TaiChinh") and not access.agent_allowed(who(BINH), "agent", "edit", "DaoTao"))

# ---- the daily limits, at the gate every turn passes ----
do(own, action="department", dept=A, rights={"turns_day": 3})
got = [bool(dep.turn_refusal(BINH)) for _ in range(5)]
check("the person's limit stops the fourth question", got == [False] * 3 + [True] * 2, got)
check("another person still asks", dep.turn_refusal(BINH2) == "")
do(own, action="department", dept=A, pool_day=5)
got = [bool(dep.turn_refusal(BINH2)) for _ in range(2)]
check("the department's pool stops everyone in it", got == [False, True] and bool(dep.turn_refusal(AN)) and dep.turn_refusal(HA) == "", got)
# With an engine that is ready, the only thing left to stop a turn is the limit: over it for one, not for the other.
_keep = main._member_account_refusal, main.member_chat.engine_refusal
main._member_account_refusal = main.member_chat.engine_refusal = lambda *a, **k: ""
before = dep.turns_today()["people"].get(HA, 0)
why = [main._member_engine(u, c.read_settings())[5] for u in (BINH, HA)]
main._member_account_refusal, main.member_chat.engine_refusal = _keep
check("the core's turn gate asks, and counts the turn it lets through", "3" in why[0] and why[1] == ""
      and dep.turns_today()["people"].get(HA, 0) == before + 1, why)
do(own, action="department", dept=A, pool_day=0, rights={"turns_day": 0, "usd_day": 0.5})
dep._usd_today = lambda uid: 0.6
check("the money limit stops too", bool(dep.turn_refusal(BINH)))
do(own, action="department", dept=A, rights={"usd_day": 0})
check("a new chat opens on the person's own brain, or the department's", Path(main._member_default_brain(BINH)).name == own_binh
      and Path(main._member_default_brain(AN)).name in ("DaoTao", own_sub_brain.find(AN)[0]["folder"]))

# ---- lock, move, remove ----
do(an, action="lock", id=BINH, locked=True)
check("a locked person is out at once", binh.get("/me/brains").status_code in (401, 403) and see(BINH) == set()
      and accounts.sign_in(BINH, "matkhau-binh-1") == "")
do(an, action="lock", id=BINH, locked=False)
check("and back when unlocked", accounts.sign_in(BINH, "matkhau-binh-1") == BINH and "DaoTao" in see(BINH))
do(own, action="move", id=BINH, dept=B)
check("moved: the old department closes, the new one opens", see(BINH) == {"TaiChinh", "QuyChe", own_binh}, see(BINH))
root = _TMP / "brains" / own_binh
check("the private brain now reads the new department's brain, not the old", sub_brain.readable_parent(root, BINH).name == "TaiChinh")
check("the old head lost the person, the new head has it", do(an, action="lock", id=BINH, locked=True).status_code == 403
      and do(duc, action="person", id=BINH, title="Kế toán").json()["ok"])
do(own, action="role", id=DUC, role="member")
check("a head who steps down loses the department's page at once", duc.get("/ext/phong-ban/data").json().get("view") == "me")
do(own, action="role", id=DUC, role="head")
r = do(duc, action="remove", id=BINH)
check("removed, with its work handed to the head", r.json().get("ok") and r.json()["to"] == DUC and accounts.get(BINH) is None, r.text)
check("the private brain stays, closed to everyone", root.is_dir() and not access.brain_allowed(DUC, own_binh))
r = do(own, action="add", dept=A, people=[{"name": "Trần Thị Bình"}]).json()["links"][0]["id"]
check("a later person of the same sign-in name gets none of it", r == BINH and not access.brain_allowed(BINH, own_binh))
check("a department with people is not deleted", do(own, action="department_delete", dept=A).json().get("code") == "not_empty")

# ---- the store ----
dep.forget()
check("everything survives a restart", dep.rights_of(AN)["head"] and dep.rights_of(HA)["dept"] == B)
good = dep.path().read_text(encoding="utf-8")
dep.path().write_text("{broken", encoding="utf-8")
dep.forget()
check("a damaged file opens nothing and is not written over", see(AN) == set()
      and refused(dep.create_department, OWNER, "Mới", "RiengChuMay", code="unreadable") and dep.path().read_text(encoding="utf-8") == "{broken")
dep.path().write_text(good, encoding="utf-8")
dep.forget()
check("and works again once restored", "DaoTao" in see(AN))

print(f"\n{len(_fails)} lỗi" if _fails else "\nTất cả đạt")
raise SystemExit(1 if _fails else 0)
