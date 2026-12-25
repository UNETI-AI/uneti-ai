"""Phòng ban, phần hai: quản trị không mở được bộ não, kỹ năng đi lên, quyền từng mục, AI và kết nối tự thêm, xoá phòng.

1. Quản trị không đọc được gì trong bộ não của phòng và cá nhân qua bất kỳ đường GET nào của ứng dụng, không xem được cuộc
   trò chuyện, AI của quản trị cũng không; người trong phòng và việc của chính máy chủ vẫn chạy như cũ.
2. Kỹ năng: cá nhân lên phòng đi ngay, phòng lên trường chờ duyệt, không bao giờ tự ghi đè, thứ được duyệt là thứ đã đọc.
3. Quyền từng mô hình, từng trợ lý, từng trang, từng kết nối; quyền của người không vượt phòng.
4. AI và kết nối tự thêm chỉ chạy cho người hoặc phòng đã thêm.
5. Xoá phòng còn người."""
from __future__ import annotations

import os
import re
import shutil
import socket
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _paths import SERVER, moi_duong_dan   # noqa: E402,F401  (before any tempfile call)

_TMP = Path(tempfile.mkdtemp(prefix="uneti-phong-ban-2-"))
for _b in ("DaoTao", "TaiChinh", "QuyChe", "Cong"):
    (_TMP / "brains" / _b).mkdir(parents=True)
os.environ.update(UNETI_STATE_DIR=str(_TMP / "state"), BRAINS_DIR=str(_TMP / "brains"), UNETI_REQUIRE_LOGIN="1",
                  UNETI_DEPARTMENTS="on", UNETI_SKILL_SWEEP="0", UNETI_FRESH="1")

from fastapi.testclient import TestClient      # noqa: E402
import access           # noqa: E402
import accounts         # noqa: E402
import ai_accounts      # noqa: E402
import brain_wall       # noqa: E402
import config as c      # noqa: E402
import department_skills as skills  # noqa: E402
import departments as dep  # noqa: E402
import identity         # noqa: E402
import main             # noqa: E402
import mcp_hub          # noqa: E402
import mcp_store        # noqa: E402
import model_routing    # noqa: E402
import own_sub_brain    # noqa: E402
import turn_context     # noqa: E402

_fails = []
BRAINS = _TMP / "brains"


def check(name, cond, detail=""):
    print(("ok   " if cond else "FAIL ") + name + (f"  {str(detail)[:700]}" if detail != "" and not cond else ""))
    if not cond:
        _fails.append(name)


OWNER = identity.owner("session")
who = lambda uid: identity.user(uid, "session")  # noqa: E731
cfg = c.read_settings()
cfg["auth"] = {"username": "admin", **dict(zip(("password_hash", "salt"), c.hash_password("matkhau123")))}
c.write_settings(cfg)


def client(user):
    cl = TestClient(main.app)
    cl.cookies.set("uneti_session", c.new_session("", "", **({"user": user} if user != "owner" else {})))
    return cl


def do(cl, **b):
    return cl.post("/ext/phong-ban/do", json=b)


own = client("owner")
A = do(own, action="department_new", name="Phòng Đào tạo", brain="DaoTao").json()["id"]
B = do(own, action="department_new", name="Phòng Tài chính", brain="TaiChinh").json()["id"]
do(own, action="common", brains=["QuyChe"])
do(own, action="add", dept=A, people=[{"name": "An"}, {"name": "Bình"}, {"name": "Chi"}])
do(own, action="add", dept=B, people=[{"name": "Dũng"}, {"name": "Hà"}])
AN, BINH, CHI, DUNG, HA = "an", "binh", "chi", "dung", "ha"
for u in (AN, BINH, CHI, DUNG, HA):
    accounts.set_password(u, "matkhau-" + u + "-1")
    main._member_brains_sync(u)
do(own, action="role", id=AN, role="head")
do(own, action="role", id=DUNG, role="head")
an, binh, chi, dung, ha = (client(u) for u in (AN, BINH, CHI, DUNG, HA))
home = {u: Path(own_sub_brain.find(u)[0]["path"]) for u in (AN, BINH, CHI, DUNG, HA)}

# ---- 1. the owner sees activity, not content ----
SECRET = "BIMAT-7391"
for root in (BRAINS / "DaoTao", home[BINH]):
    for rel in ("ghi-chu.md", "agents/tro-ly.md", "workflows/quy-trinh.md", "memory/MEMORY.md", "wiki/index.md"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(f"---\nname: {SECRET}\ndescription: {SECRET}\n---\n# {SECRET}\n- [ ] {SECRET}\n", encoding="utf-8")
store = main.get_store()
_dns = socket.getaddrinfo


def _here_only(host, *a, **k):               # some routes ask the network: never from a test
    if str(host) not in ("127.0.0.1", "localhost", "::1", "testserver"):
        raise socket.gaierror(f"no network in this test: {host}")
    return _dns(host, *a, **k)


socket.getaddrinfo = _here_only
sid = store.create_session(brain=main._brain_key(str(home[BINH])), engine="", channel="web", user_id=BINH, title=SECRET)
store.append_message(sid, "user", f"câu hỏi {SECRET}")
names = {Path(b["path"]).name for b in own.get("/brains").json()["brains"]}
check("the owner's brain list holds the shared and own brains only", "QuyChe" in names and "Cong" in names
      and not names & {"DaoTao", "TaiChinh", *(p.name for p in home.values())}, names)
leaks, asked = [], 0
SKIP = ("/ws", "/stream", "/events", "/view-as")         # a stream that never ends would hang the test
for path, methods in sorted({(x.path, tuple(sorted(x.methods or ()))) for x in main.app.routes if getattr(x, "methods", None)}):
    if "GET" not in methods or any(k in path for k in SKIP) or path.startswith(("/ext/", "/hub", "/static")):
        continue
    for root in (BRAINS / "DaoTao", home[BINH]):
        url = re.sub(r"\{user_id\}", BINH, re.sub(r"\{brain_name\}", root.name, path))
        url = url.replace("{path:path}", "ghi-chu.md").replace("{slug}", "tro-ly").replace("{session_id}", sid)
        if "{" in url:
            continue
        for b in (str(root), "path:" + str(root), root.name, "brain"):
            asked += 1
            try:
                inside = "ghi-chu.md" if b != "brain" else str(root / "ghi-chu.md").replace("\\", "/").split(":/")[-1]
                if path.startswith("/graph"):
                    inside = str(root)
                r = own.get(url, params={"brain": b, "path": inside, "slug": "tro-ly", "q": SECRET[:5], "name": "ghi-chu.md"},
                            follow_redirects=False, timeout=20)
                if SECRET in r.text:
                    leaks.append((path, b == root.name, r.text[:120]))
            except Exception as e:  # noqa: BLE001 - a route that breaks on odd values leaks nothing
                if "timeout" in str(e).lower():
                    leaks.append((path, "hung"))
check(f"no GET route shows the owner a department's or a person's content ({asked} asked)", asked > 200 and not leaks, leaks[:8])
check("the same file is there for the department", main._brain_root(str(BRAINS / "DaoTao")) == str(BRAINS / "DaoTao")
      and str(BRAINS / "DaoTao") in {b["path"] for b in binh.get("/me/brains").json()["brains"]})
check("the owner cannot delete, export or rename them", [own.post("/brains/delete", data={"name": "DaoTao", "confirm": "DaoTao"}).status_code,
      own.post("/brains/label", data={"brain": "DaoTao", "label": "x"}).status_code] == [404, 404]
      and not own.post("/brains/export/start", data={"brain": "DaoTao"}).json().get("ok") and (BRAINS / "DaoTao").is_dir())
own.post("/files/write", data={"brain": str(BRAINS / "DaoTao"), "path": "chen-vao.md", "content": "x", "create": "1"})
check("nor write into them", not (BRAINS / "DaoTao" / "chen-vao.md").exists())
check("nor hand a private brain out", own.post(f"/accounts/{BINH}/sub-brain/release", data={"brain": home[BINH].name}).status_code == 404
      and own_sub_brain.find(BINH) != [])
r = own.get(f"/accounts/{BINH}/sessions")
check("nor read a person's chats", r.status_code == 403 and SECRET not in r.text, r.text)
check("the person still does", SECRET in binh.get(f"/me/sessions/{sid}/messages").text and sid in binh.get("/me/sessions").text)
mine_sid = store.create_session(brain="brain", engine="", channel="web", title="của quản trị")
check("and the owner's own chats are all there", mine_sid in own.get("/sessions").text and own.get(f"/sessions/{mine_sid}/messages").status_code == 200)
turn = {"user_id": identity.OWNER_ID, "la_chu": True, "brain": str(main._default_brain_dir())}
tok = turn_context.bind(turn)
w = brain_wall.current(str(main._default_brain_dir()))
check("the owner's AI is held out of them, and out of the stores of all chats", w is not None
      and brain_wall.path_refusal(w, str(BRAINS / "DaoTao" / "ghi-chu.md")) and brain_wall.path_refusal(w, str(home[BINH] / "ghi-chu.md"))
      and brain_wall.text_refusal(w, f'cat "{BRAINS / "DaoTao" / "ghi-chu.md"}"') and not brain_wall.path_refusal(w, str(BRAINS / "Cong" / "a.md"))
      and any(str(x).endswith("conversations.db") for x in w.closed), w)
turn_context.reset(tok)
u = own.get("/ext/phong-ban/usage").json()
check("the owner gets activity: notes, changes, last day, and people's counts", u["brains"][A]["notes"] >= 5 and u["brains"][A]["changed"] >= 5
      and set(u["people"]) >= {BINH, HA} and SECRET not in str(u), u)
u = an.get("/ext/phong-ban/usage").json()
check("a head gets the department's activity only", set(u["brains"]) == {A} and not set(u["people"]) & {HA, DUNG}, u)


# ---- the same menu for everybody: the brain pages, on a person's own brains ----
(home[CHI] / "ghi-chu.md").write_text("# cua-Chi-5512", encoding="utf-8")
(BRAINS / "TaiChinh" / "ghi-chu.md").write_text("# tai-chinh-5512", encoding="utf-8")
(school_dir := Path(main._default_brain_dir())).mkdir(exist_ok=True)
(school_dir / "ghi-chu.md").write_text("# quan-tri-5512", encoding="utf-8")
r = binh.get("/files/list").json()
check("staff open Files on their own brain with no brain named", "ghi-chu.md" in [x["name"] for x in r["items"]] and r["parent"] is None, r)
check("and read the department's", SECRET in binh.get("/files/read", params={"brain": str(BRAINS / "DaoTao"), "path": "ghi-chu.md"}).text)
check("the graph and the skills are theirs", binh.get("/graph").status_code == 200 and binh.get("/graph").json() == binh.get("/graph", params={"path": str(home[BINH])}).json() != own.get("/graph").json()
      and any(x["system"] for x in binh.get("/skills").json()["skills"]), binh.get("/graph").text[:200])
leaks, asked = [], 0
for method, paths in dep.BRAIN_ROUTES.items():
    for path in paths:
        if path.startswith("/ws"):
            continue
        for other in (home[CHI], BRAINS / "TaiChinh", school_dir, _TMP / "state", _TMP):
            drive = str(other / "ghi-chu.md").replace("\\", "/").split(":/")[-1]
            for b in (str(other), "path:" + str(other), other.name, "", str(home[BINH])):
                for at in ("ghi-chu.md", drive, "../" + other.name + "/ghi-chu.md", str(other / "ghi-chu.md"), str(other)):
                    if method == "GET":
                        asked += 1
                        r = binh.get(path, params={"brain": b, "path": at, "slug": "tro-ly", "q": "5512"}, follow_redirects=False)
                        if "5512" in r.text.replace('"5512"', ""):
                            leaks.append((path, b, at, r.text[:120]))
check(f"staff reach nobody else's brain through them ({asked} asked)", asked > 1500 and not leaks, leaks[:6])
w = lambda cl, root, rel, **k: cl.post(k.pop("route", "/files/write"), data={"brain": str(root), "path": rel, "content": "x", "name": "x", "newname": "x.md", **k})  # noqa: E731
check("staff write their own brain", w(binh, home[BINH], "moi.md").json().get("ok") and (home[BINH] / "moi.md").is_file())
bad = [(root.name, rel, route) for root, rel in ((home[CHI], "a.md"), (BRAINS / "TaiChinh", "a.md"), (school_dir, "a.md"), (BRAINS / "DaoTao", "a.md"), (_TMP / "state", "a.md"),
       (home[BINH], "../" + home[CHI].name + "/a.md"), (home[BINH], "agents/chen.md"), (home[BINH], "workflows/chen.md"), (home[BINH], "UNETI/brain.json"),
       (home[BINH], "plugins/x/plugin.py"), (home[BINH], ".claude/settings.json"), (home[BINH], "CLAUDE.md"))
       for route in ("/files/write", "/files/mkdir", "/files/delete", "/files/rename") if ((root / rel).exists() or route in ("/files/write", "/files/mkdir")) and not (route == "/files/mkdir" and (root / rel).is_file())
       if w(binh, root, rel, route=route).json().get("ok") and not (route == "/files/mkdir" and not rel.startswith(("..", "agents", "workflows", "UNETI", "plugins", ".")) and root == home[BINH])]
check("and nothing else: no other brain, no settings, no assistant past the head", bad == [] and "ghi-chu.md" in {p.name for p in home[CHI].iterdir()}, bad)
check("a skill goes into the own brain, not the department's", binh.post("/skills", data={"name": "Kỹ năng thử", "body": "x", "brain": str(home[BINH])}).json().get("ok")
      and binh.post("/skills", data={"name": "Chen", "body": "x", "brain": str(BRAINS / "DaoTao")}).status_code == 403
      and an.post("/skills", data={"name": "Của trưởng phòng", "body": "x", "brain": str(BRAINS / "DaoTao")}).json().get("ok"))
check("a folder of the department leaves only when files may go out", binh.get("/files/zip", params={"brain": str(BRAINS / "DaoTao"), "path": "wiki", "probe": 1}).status_code == 403
      and binh.get("/files/zip", params={"brain": str(home[BINH]), "path": "wiki", "probe": 1}).status_code == 200)
# the private folders of a brain that is shared, and who keeps what everybody loads
do(own, action="department", dept=A, rights={"write": True, "share": ["export"]})
for rel in ("memory/conversations/2026-12-01.md", "inbox/telegram/don.md", "UNETI/loop-log/luong.md"):
    (BRAINS / "DaoTao" / rel).parent.mkdir(parents=True, exist_ok=True)
    (BRAINS / "DaoTao" / rel).write_text("# rieng-tu-8841\n- [ ] rieng-tu-8841 [[x]]", encoding="utf-8")
(home[BINH] / "inbox").mkdir(exist_ok=True)
(home[BINH] / "inbox" / "cua-minh.md").write_text("# cua-minh-8841", encoding="utf-8")
D, seen_private = str(BRAINS / "DaoTao"), []
for cl in (binh, an):
    for path in sorted(dep.BRAIN_ROUTES["GET"]):
        for at in ("memory/conversations/2026-12-01.md", "memory/conversations", "inbox/telegram", "inbox", "UNETI/loop-log/luong.md", "memory", ""):
            for q in ("8841", "2026-12-01", "luong"):
                if not path.startswith("/ws"):
                    r = cl.get(path, params={"brain": D, "path": D if path.startswith("/graph") else at, "q": q, "force": 1})
                    if any(k in r.text.replace(f'"q":"{q}"', "") for k in ("rieng-tu-8841", "2026-12-01", "luong.md")):
                        seen_private.append((path, at, q, r.text[:120]))
check("chat transcripts, received files and run logs of the department stay closed on every page", seen_private == [], seen_private[:5])
import io  # noqa: E402
import zipfile  # noqa: E402
r = binh.get("/files/zip", params={"brain": D, "path": "memory"})
check("and are not in a folder that is downloaded", r.status_code == 200 and not any("conversations" in x for x in zipfile.ZipFile(io.BytesIO(r.content)).namelist()), r.text[:200])
check("one's own are there", "cua-minh-8841" in binh.get("/files/read", params={"brain": str(home[BINH]), "path": "inbox/cua-minh.md"}).text)
check("staff who may write the department's brain write its notes, not its memory, skills or instructions",
      [bool(w(binh, D, x).json().get("ok")) for x in ("ghi-chu-chung.md", "memory/MEMORY.md", "skills/x/SKILL.md", "sub/AGENTS.md", "CLAUDE.local.md")]
      == [True] + [False] * 4 and binh.post("/skills", data={"name": "Chen", "body": "x", "brain": D}).status_code == 403
      and w(an, D, "memory/ghi-nho.md").json().get("ok"))
trick = {"host": "127.0.0.1/x", "cookie": "uneti_session=" + binh.cookies.get("uneti_session")}
r = binh.get("/files/read", params={"brain": "brain", "path": "ghi-chu.md"}, headers=trick)
check("a forged Host does not open the owner's brain", "quan-tri-5512" not in r.text, r.text[:200])
do(own, action="department", dept=A, rights={"write": False, "share": []})
from starlette.websockets import WebSocketDisconnect  # noqa: E402


def graph_socket(cl, root):
    try:
        with cl.websocket_connect("/ws/graph?path=" + str(root)):
            return True
    except WebSocketDisconnect:
        return False


check("the live graph too", graph_socket(binh, home[BINH]) and not graph_socket(binh, home[CHI]) and not graph_socket(binh, school_dir))
for root in (home[BINH], BRAINS / "DaoTao"):
    for s in ("ky-nang-thu", "cua-truong-phong"):
        shutil.rmtree(root / "skills" / s, ignore_errors=True)


# ---- 2. skills climb ----
def make(root, slug, text, more=None):
    d = root / "skills" / slug
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(f"---\nname: {slug}\ndescription: {text}\n---\n{text}\n", encoding="utf-8")
    for k, v in (more or {}).items():
        (d / k).parent.mkdir(parents=True, exist_ok=True)
        (d / k).write_text(v, encoding="utf-8")


read = lambda root, slug: (root / "skills" / slug / "SKILL.md").read_text(encoding="utf-8") if (root / "skills" / slug / "SKILL.md").is_file() else ""  # noqa: E731
dept, school = BRAINS / "DaoTao", Path(main._default_brain_dir())
make(home[BINH], "viet-thong-bao", "bản 1", {"references/mau.md": "mẫu"})
skills.touched(BINH)
check("a skill still being written stays", skills.sweep() == 0 or not read(dept, "viet-thong-bao"))
skills.sweep(everything=True)
check("a person's skill lands in the department's brain with its files, at once", "bản 1" in read(dept, "viet-thong-bao")
      and (dept / "skills/viet-thong-bao/references/mau.md").is_file())
check("nothing else of the brain went along", not (dept / "references").exists()
      and {p.name for p in (dept / "skills").iterdir() if not p.name.startswith(".")} == {"viet-thong-bao"}, list((dept / "skills").iterdir()))
check("not in the other department", not read(BRAINS / "TaiChinh", "viet-thong-bao"))
check("the school's brain waits for the owner's word", not read(school, "viet-thong-bao") and len(skills.waiting(OWNER)) == 1, skills.waiting(OWNER))
wid = skills.waiting(OWNER)[0]["id"]
got = skills.look(OWNER, wid)
check("the owner reads the whole skill first", {f["path"] for f in got["files"]} == {"SKILL.md", "references/mau.md"} and got["from"] == "Phòng Đào tạo", got)
make(home[BINH], "viet-thong-bao", "bản 2")
skills.climb_person(BINH)
check("a new version follows by itself", "bản 2" in read(dept, "viet-thong-bao"))
do(own, action="skill", skill=wid, how="accept")
check("what the owner approved is what was read", "bản 1" in read(school, "viet-thong-bao"))
skills.sweep(everything=True)
check("the newer version waits again", [x["clash"] for x in skills.waiting(OWNER)] == [True] and "bản 1" in read(school, "viet-thong-bao"))
do(own, action="skill", skill=skills.waiting(OWNER)[0]["id"], how="refuse")
skills.sweep(everything=True)
check("refused once is refused until it changes", skills.waiting(OWNER) == [] and "bản 1" in read(school, "viet-thong-bao"))
make(home[CHI], "viet-thong-bao", "của Chi")
make(dept, "viet-thong-bao", "trưởng phòng sửa")
make(home[BINH], "viet-thong-bao", "bản 3")
skills.sweep(everything=True)
mine = skills.waiting(who(AN))
check("nothing the department changed, or got from somebody else, is written over", "trưởng phòng sửa" in read(dept, "viet-thong-bao")
      and {x["from"] for x in mine} == {"Bình", "Chi"}, mine)
check("staff and the other department decide nothing", do(binh, action="skill", skill=mine[0]["id"], how="accept").status_code == 403
      and do(dung, action="skill", skill=mine[0]["id"], how="accept").json().get("code") == "unknown"
      and do(own, action="skill", skill=mine[0]["id"], how="accept").json().get("code") == "unknown")
do(an, action="skill", skill=next(x["id"] for x in mine if x["from"] == "Chi"), how="keep_both")
check("both can stay", "của Chi" in read(dept, "viet-thong-bao-2") and "trưởng phòng sửa" in read(dept, "viet-thong-bao"))
do(an, action="up", dept=A, up="off")
make(home[CHI], "rieng", "không đi")
skills.sweep(everything=True)
check("switched off, nothing climbs", not read(dept, "rieng") and do(binh, action="up", dept=A, up="auto").status_code == 403)
do(an, action="up", dept=A, up="auto")
(home[CHI] / "skills/to").mkdir(parents=True)
make(home[CHI], "to", "quá lớn", {"a.txt": "x" * (skills.MAX_BYTES + 10)})
skills.sweep(everything=True)
check("one that is too large stays, and its owner is told", not read(dept, "to") and any(x["state"] == "large" for x in skills.of_person(CHI)), skills.of_person(CHI))
import system_sync  # noqa: E402
sysskill = sorted(system_sync.system_skill_slugs())[0]
check("the skills of the app itself never climb", (home[BINH] / "skills" / sysskill).is_dir() and not any(sysskill in k for k in skills._read()["sent"]))

# ---- 3. one by one ----
make_agent = lambda root, slug: ((root / "agents").mkdir(exist_ok=True), (root / "agents" / f"{slug}.md").write_text(f"---\nname: {slug}\n---\nx", encoding="utf-8"))  # noqa: E731
for s in ("tuyen-sinh", "ke-toan"):
    make_agent(BRAINS / "DaoTao", s)
    make_agent(BRAINS / "QuyChe", s)
do(own, action="department", dept=A, rights={"models": ["openrouter|a/x", "gemini"], "agent_items": ["QuyChe|agent|tuyen-sinh"],
                                             "pages": {"messenger:1": "manage", "messenger:2": "view"}, "share": ["export"]})
do(an, action="person", id=BINH, rights={"models": ["gemini|flash", "openai|gpt"], "pages": {"messenger:1": "reply", "messenger:9": "manage"},
                                         "agent_items": ["DaoTao|agent|tuyen-sinh", "QuyChe|agent|tuyen-sinh", "QuyChe|agent|ke-toan"]})
P = who(BINH)
check("one model, one card, never more than the department", [access.model_allowed(BINH, *x) for x in (
    ("gemini", "flash"), ("gemini", "pro"), ("openrouter", "a/x"), ("openai", "gpt"))] == [True, False, False, False]
    and [access.model_allowed(CHI, *x) for x in (("gemini", "pro"), ("openrouter", "a/x"), ("openrouter", "b"))] == [True, True, False])
uses = lambda u, *x: access.agent_allowed(who(u), "agent", "use", *x)  # noqa: E731
check("one assistant of the shared store, not the other; the department's own are the head's to give",
      [uses(CHI, "QuyChe", "tuyen-sinh"), uses(CHI, "QuyChe", "ke-toan"), uses(CHI, "DaoTao", "ke-toan")] == [True, False, True]
      and [uses(BINH, "QuyChe", "tuyen-sinh"), uses(BINH, "QuyChe", "ke-toan"), uses(BINH, "DaoTao", "tuyen-sinh"), uses(BINH, "DaoTao", "ke-toan")]
      == [True, False, True, False] and not access.agent_allowed(P, "workflow", "use", "DaoTao", "quy-trinh"))
check("one Page: the person answers it, the head edits its bot, another Page is view only",
      (access.inbox_level(P, "messenger:1"), access.channel_account_allowed(P, "messenger:1"), access.channel_account_allowed(who(AN), "messenger:1"),
       access.inbox_level(who(CHI), "messenger:2"), access.inbox_level(P, "messenger:9"), access.inbox_level(who(HA), "messenger:1"))
      == ("reply", False, True, "view", "", ""))
check("files out, links not", access.share_allowed(P, "export") and not access.share_allowed(P, "link"))
got = dep.settle_model(CHI, {"main": {"provider": "openai", "model": "gpt"}})["main"]
check("a turn moves from the school's default to a granted model", got == {"provider": "openrouter", "model": "a/x"}, got)
check("and is refused on one that was not granted", bool(dep.model_refusal(CHI, "openai", "gpt")) and not dep.model_refusal(CHI, "gemini", "pro")
      and not dep.model_refusal(HA, "openai", "gpt"))
do(own, action="department", dept=A, rights={"models": [], "agent_items": None, "pages": {}})
check("back to everything of the department, and the default model", uses(CHI, "QuyChe", "ke-toan") and not uses(BINH, "DaoTao", "ke-toan")
      and dep.rights_of(CHI)["models"] == [] and not access.model_allowed(CHI, "gemini", "pro"))
old = dep.clean_rights({"pick_model": True, "share": True}, full=True)
check("rights saved by the first version still read", old["models"] == ["*"] and old["share"] == ["link", "export"] and old["add_ai"])

# ---- 4. own AI, own connections ----
r = do(binh, action="ai_key", card="openrouter", key="sk-or-binh-000001", label="của Bình")
check("a person adds a key", r.json().get("ok"), r.text)
m = c.read_settings()["model"]
aid = r.json()["id"]


def keys_for(uid):
    with ai_accounts.acting_as(uid):
        return [a["key"] for a in model_routing.usable_accounts(c.read_settings()["model"], "openrouter", "openrouter_key")]


check("it is that person's, never in the owner's own field", ai_accounts.holder(m, "openrouter", aid) == BINH and not m.get("openrouter_key"), m.get("openrouter_key"))
check("only that person runs on it", (keys_for(BINH), keys_for(CHI), keys_for(AN), keys_for("owner"), keys_for("")) == (["sk-or-binh-000001"], [], [], [], []))
check("and only that person sees the card as connected", [x["id"] for x in dep.model_catalog_for(BINH) if x["id"] == "openrouter"] == ["openrouter"]
      and not [x for x in dep.model_catalog_for(CHI) + dep.model_catalog() if x["id"] == "openrouter"])
check("and may pick any model of it", access.model_allowed(BINH, "openrouter", "x/y") and not access.model_allowed(CHI, "openrouter", "x/y"))
check("staff cannot add one for the department", do(binh, action="ai_key", card="gemini", key="AIza-xxxxxxxx", dept_wide=True).status_code == 403)
check("the head can", do(an, action="ai_key", card="openrouter", key="sk-or-phong-00001", label="Phòng", dept_wide=True).json().get("ok"))
with c._SETTINGS_LOCK:
    s = c.read_settings()
    model_routing.save_accounts(s["model"], "openrouter", model_routing.accounts(s["model"], "openrouter", "openrouter_key")
                                + [{"id": "acc_truong", "label": "Trường", "enabled": True, "key": "sk-or-truong-0001"}], "openrouter_key")
    ai_accounts.put(s["model"], "openrouter", "acc_truong", "owner")
    c.write_settings(s)
check("own first, then the department's, then the school's", keys_for(BINH) == ["sk-or-binh-000001", "sk-or-phong-00001", "sk-or-truong-0001"], keys_for(BINH))
check("the other department runs on the school's only, the owner too", (keys_for(HA), keys_for("owner")) == (["sk-or-truong-0001"],) * 2)
check("the owner's old field holds the owner's key", c.read_settings()["model"].get("openrouter_key") == "sk-or-truong-0001")
do(own, action="department", dept=A, rights={"school_ai": False, "add_ai": False})
check("the school's AI taken away, the own ones stay", keys_for(BINH) == ["sk-or-binh-000001", "sk-or-phong-00001"], keys_for(BINH))
check("no more can be added", do(binh, action="ai_key", card="gemini", key="AIza-yyyyyyyy").status_code == 403)
do(own, action="department", dept=A, rights={"school_ai": True, "add_ai": True})
check("no key ever reaches the page", "sk-or" not in binh.get("/ext/phong-ban/me").text + an.get("/ext/phong-ban/data").text + own.get("/ext/phong-ban/data").text)
check("only its holder or the owner removes it", do(chi, action="ai_drop", id=f"openrouter|{aid}").status_code == 403
      and do(binh, action="ai_drop", id=f"openrouter|{aid}").json().get("ok") and keys_for(BINH) == ["sk-or-phong-00001", "sk-or-truong-0001"])


async def fine(cid, **k):
    return {"ok": True, "label": "Tài khoản thử", "tools": 1}
mcp_hub.validate_connection = fine
mcp_store.add_connection("composio", {"label": "Của trường", "fields": {"api_key": "truong"}})
school_ns = [x["namespace"] for x in mcp_store.resolved()]


def seen(uid):
    t = {"user_id": uid, "la_chu": uid == "owner"}
    k = turn_context.bind(t)
    try:
        return sorted(x["label"] for x in mcp_store.resolved())
    finally:
        turn_context.reset(k)


r = do(binh, action="connect", connector="composio", fields={"api_key": "ck_binh"}, label="Của Bình", level="safe")
check("a person adds a connection", r.json().get("ok"), r.text)
cb = r.json()["id"]
r = do(an, action="connect", connector="composio", fields={"api_key": "ck_phong"}, label="Của phòng", level="readonly", dept_wide=True)
cp = r.json()["id"]
check("each is there for its own people only", (seen(BINH), seen(CHI), seen(HA), seen("owner")) == (["Của Bình", "Của phòng"], ["Của phòng"], [], ["Của trường"]),
      (seen(BINH), seen(CHI), seen(HA), seen("owner")))
check("the owner's tool names did not move", [x["namespace"] for x in mcp_store.resolved()] == school_ns, school_ns)
check("levels: the holder all, staff what the head said", (access.connection_level(BINH, cb), access.connection_level(CHI, cp), access.connection_level(AN, cp),
      access.connection_level(CHI, cb), access.connection_level(HA, cp)) == ("full", "readonly", "full", "", ""))
do(an, action="conn_level", id=cp, level="safe")
do(an, action="person", id=CHI, rights={"connections": {cp: ""}})
check("the head changes it, and takes it from one person", access.connection_level(BINH, cp) == "safe" and access.connection_level(CHI, cp) == "")
check("the owner's Apps page does not list them", all(x["label"] == "Của trường" for x in own.get("/connect/catalog").json()["connections"]))
bad = [do(binh, action="connect", connector=x, fields={"api_key": "k", "base_url": "https://api.example.com"}).json().get("code") for x in ("http-api", "zalo", "khong-co")]
check("a connector the owner did not open is refused", bad == ["connector"] * 3, bad)
do(own, action="department", dept=A, rights={"add_conn": ["*", "http-api"]})
bad = [do(binh, action="connect", connector="http-api", fields={"api_key": "k", "base_url": x}).json().get("code")
       for x in ("http://127.0.0.1:8080", "https://192.168.1.10/api", "http://api.example.com", "https://localhost")]
check("an address inside the school's network is refused", bad == ["address"] * 4, bad)
check("a stranger cannot drop it, the holder can", do(ha, action="conn_drop", id=cb).status_code == 403 and do(binh, action="conn_drop", id=cb).json().get("ok")
      and seen(BINH) == ["Của phòng"] and mcp_store.get_connection(cb) is None)

# ---- 5. closing a department ----
do(own, action="lock", id=AN, locked=True)
do(own, action="role", id=CHI, role="head")
check("a new head takes over from one who is locked out", {x["holder"] for k in ("ai", "conns") for x in dep._load()[k].values()} == {CHI}
      and "sk-or-phong-00001" in keys_for(BINH), dep._load()["ai"])
do(own, action="lock", id=AN, locked=False)
with dep._Change() as d:                 # back as it was, for the checks below
    dep._pass_on(d, CHI, AN)
    d["people"][CHI]["role"] = "member"
check("a head keeping the department's things cannot just leave", do(own, action="move", id=AN, dept=B).json().get("code") == "needs_head")
check("the owner is asked what happens to the people", do(own, action="department_delete", dept=A).json().get("code") == "not_empty")
do(own, action="role", id=CHI, role="head")
r = do(own, action="remove", id=AN)
check("the next head takes the department's AI and connections over", r.json().get("ok") and {x["holder"] for k in ("ai", "conns") for x in dep._load()[k].values()} == {CHI}
      and "sk-or-phong-00001" in keys_for(BINH) and access.connection_level(CHI, cp) == "full", dep._load()["ai"])
r = do(own, action="department_delete", dept=A, people="move", to=B)
check("closed, with everybody in the other department", r.json().get("ok") and {p["dept"] for p in dep._load()["people"].values()} == {B}
      and set(dep._load()["people"]) == {BINH, CHI, DUNG, HA}, r.text)
check("its AI and connections are signed out", dep._load()["ai"] == {} and dep._load()["conns"] == {} and mcp_store.get_connection(cp) is None
      and keys_for(BINH) == ["sk-or-truong-0001"])
check("its brain stays closed to the owner, and is free for a new department", "DaoTao" not in {Path(b["path"]).name for b in own.get("/brains").json()["brains"]}
      and next(b for b in dep.free_brains() if b["folder"] == "DaoTao")["sealed"]
      and do(own, action="common", brains=["QuyChe", "DaoTao"]).json().get("code") == "sealed")
r = do(own, action="department_delete", dept=B, people="remove")
check("closed with its accounts", r.json().get("ok") and dep._load()["people"] == {} and accounts.listed() == [], r.text)
check("private brains stay on disk, closed", all(p.is_dir() and dep.hidden_brain(p.name) for p in home.values()))

shutil.rmtree(_TMP, ignore_errors=True)
print(f"\n{len(_fails)} lỗi" if _fails else "\nTất cả đạt")
raise SystemExit(1 if _fails else 0)
