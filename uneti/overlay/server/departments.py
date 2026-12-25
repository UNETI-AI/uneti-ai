"""Phòng ban và nhân viên: nhiều người của một trường dùng chung một máy UNETI AI.

Phần này do UNETI viết, mở và miễn phí, dựng trên các điểm mở rộng công khai của lõi (access.py, accounts.py,
invites.py, own_sub_brain.py, handover.py). Không có giới hạn số phòng hay số người.

Ba cấp:
- chủ máy: lập phòng, chọn bộ não và quyền tối đa của phòng, chỉ định trưởng phòng, chuyển người giữa các phòng;
- trưởng phòng: thêm, mời, khoá, xoá nhân viên của ĐÚNG phòng mình, chia quyền cho từng người trong mức phòng được cấp;
- nhân viên: chat với bộ não của phòng và bộ não riêng của mình.

Quy tắc giữ an toàn:
- Mặc định là KHÔNG. Tài khoản không nằm trong phòng nào thì không mở được gì (`answer`).
- Quyền của một người = phần NHỎ HƠN giữa quyền của phòng và quyền riêng của người đó (`rights_of`), tính lại mỗi lần
  hỏi. Chủ máy hạ quyền của phòng thì mọi người trong phòng hạ theo ngay, kể cả người đã được chia mức cao hơn.
- Trưởng phòng chỉ chạm được vào nhân viên thường của phòng mình: không sửa trưởng phòng khác, không sửa chính mình,
  không đổi quyền tối đa của phòng. Mọi hàm đổi dữ liệu đều nhận `actor` và tự kiểm ở đây, không tin màn hình.
- Bộ não riêng của một người chỉ người đó mở được. Bộ não của phòng chỉ người trong phòng mở được. Chủ máy chỉ thấy mức
  hoạt động (số lượt, lần dùng gần nhất, số ghi chú), không mở được nội dung (`hidden_from_owner`, `owner_wall`). Đây là
  rào của ứng dụng: người giữ máy chủ vẫn đọc được ổ đĩa, nên trang hướng dẫn nói rõ điều đó.
- Tài khoản AI và kết nối do phòng hoặc cá nhân tự thêm chỉ chạy cho phòng hoặc người đó, không bao giờ cho chủ máy, cho
  bot hay cho phòng khác (`answer`, `sees_connection`).

Dữ liệu ở STATE_DIR/.departments.json, bộ đếm lượt trong ngày ở STATE_DIR/.departments-usage.json. Một tiến trình giữ
một bản trong bộ nhớ, vì câu hỏi quyền được hỏi nhiều lần trong mỗi lượt. Tệp đọc không được thì không ai có quyền gì
và không ghi đè lên tệp đó.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import sys
import threading
import time
import unicodedata
from contextvars import ContextVar
from pathlib import Path

import identity
import localefmt

HEAD, MEMBER = "head", "member"
SLUG = "phong-ban"                       # the plugin that serves the screen
PAGE = f"/ext/{SLUG}"
# Everyone in a department opens the page: a head sees the department, others only their own part (`snapshot`).
PATHS = frozenset((PAGE, PAGE + "/", PAGE + "/data", PAGE + "/do", PAGE + "/usage", PAGE + "/me", PAGE + "/ai.js"))
# The declared kinds this provider answers, by name.
KINDS = ["background", "share", "spend", "agent", "inbox", "channel_account", "ai_account"]

BACKGROUND = ("", "reminder", "loop")
AGENTS = ("", "use", "edit")
LEVELS = ("", "readonly", "safe", "full")
CHANNELS = ("telegram", "zalo")
PAGE_LEVELS = ("", "view", "reply", "manage")           # one connected Page or nick: read, answer, edit its bot
SHARES = ("link", "export")
AI_MAX, CONN_MAX = 5, 10                 # own AI accounts and own connections of one person
AI_MAX_DEPT, CONN_MAX_DEPT = 10, 20
MAX_TURNS = 100000
MAX_USD = 10000.0
NAME_MAX, TITLE_MAX, EMAIL_MAX = 60, 80, 120
LOG_MAX = 500
BULK_MAX = 100                           # people in one paste; paste again for more

# What a new department may do. Every person starts with exactly this, and may only be given less.
DEFAULT_RIGHTS = {
    "write": False,          # staff may write into the department's brain (heads always may)
    "own_brain": True,       # each new person gets a private brain under the department's
    "turns_day": 50,         # questions a day for one person, 0 = no limit
    "usd_day": 0.0,          # USD of API keys a day for one person, 0 = no limit
    "school_ai": True,       # may use the AI accounts the owner connected
    "models": [],            # school models: [] the owner's default only, "*" any, else "card" or "card|model"
    "background": "",        # own reminders / loops
    "share": [],             # "link" a chat by link, "export" files
    "agents": "use",         # assistants and workflows of the department's brain and the shared store
    "agent_items": None,     # which of them: None all, else ["brain|agent|slug", "brain|workflow|slug"]
    "channels": [],          # chat through the owner's Telegram / Zalo bot
    "connections": {},       # {connection id of the school: level}
    "pages": {},             # {connected Page or nick: "view" | "reply" | "manage"}
    "add_ai": True,          # may add an own AI account or API key
    "add_conn": ["*"],       # may add own connections: "*" the ones that run at the provider, else connector ids
}
FLAGS = ("write", "own_brain", "school_ai", "add_ai")
PERSON_RIGHTS = tuple(k for k in DEFAULT_RIGHTS if k != "own_brain")
# How skills climb (department_skills.py): at once, after somebody above looked at them, or not at all.
UP = ("auto", "review", "off")

_lock = threading.RLock()                # changes of the store; questions never wait for it
_turn_lock = threading.Lock()            # the daily counters
_data: dict | None = None
_broken = False
_rights_cache: dict = {}
_turns: dict | None = None               # {"day": "YYYY-MM-DD", "people": {uid: n}, "depts": {id: n}}
_usd_cache: dict = {}                    # uid -> (monotonic, usd)
USD_TTL = 20.0


class DepartmentError(ValueError):
    """A refused change. `text` is a sentence for the screen."""

    def __init__(self, code: str, vi: str, en: str):
        super().__init__(code)
        self.code = code
        self.text = localefmt.chu(vi, en)


# ---- the store --------------------------------------------------------------------------------------------------------

def _state_dir() -> Path:
    import config
    return config.STATE_DIR if isinstance(config.STATE_DIR, Path) else Path(config.STATE_DIR)


def path() -> Path:
    return _state_dir() / ".departments.json"


def usage_path() -> Path:
    return _state_dir() / ".departments-usage.json"


def _empty() -> dict:
    return {"version": 2, "departments": {}, "people": {}, "common": [], "log": [], "sealed": [], "ai": {}, "conns": {},
            "school": {"brain": "", "up": "review"}}


def forget() -> None:
    """Read the files again on the next question (tests)."""
    global _data, _broken, _turns, _rights_cache
    with _lock, _turn_lock:
        _data, _broken, _turns = None, False, None
        _rights_cache = {}
        _usd_cache.clear()


def _load() -> dict:
    global _data, _broken
    if _data is not None:
        return _data
    with _lock:
        if _data is not None:
            return _data
        out = _empty()
        try:
            raw = path().read_text(encoding="utf-8")
        except FileNotFoundError:
            raw = ""
        except OSError as e:
            print(f"[departments] cannot read the store, nobody gets anything: {e}", file=sys.stderr)
            raw, _broken = "", True
        if raw:
            try:
                d = json.loads(raw)
                if not isinstance(d, dict) or not isinstance(d.get("departments"), dict) \
                        or not isinstance(d.get("people"), dict):
                    raise ValueError("not a department store")
                for did, dep in d["departments"].items():
                    out["departments"][str(did)] = {
                        "name": str(dep.get("name") or did), "brain": str(dep.get("brain") or ""),
                        "created": float(dep.get("created") or 0), "pool_day": _int(dep.get("pool_day"), MAX_TURNS),
                        "up": dep.get("up") if dep.get("up") in UP else "auto",
                        "rights": clean_rights(dep.get("rights") or {}, full=True)}
                for uid, p in d["people"].items():
                    if identity.clean_user_id(uid) != uid or p.get("dept") not in out["departments"]:
                        continue
                    out["people"][uid] = {
                        "dept": p["dept"], "role": HEAD if p.get("role") == HEAD else MEMBER,
                        "title": str(p.get("title") or ""), "email": str(p.get("email") or ""),
                        "since": float(p.get("since") or 0),
                        "rights": clean_rights(p.get("rights") or {}, full=False)}
                out["common"] = [str(x) for x in d.get("common") or [] if isinstance(x, str) and x]
                out["log"] = [x for x in d.get("log") or [] if isinstance(x, dict)][-LOG_MAX:]
                out["sealed"] = [str(x) for x in d.get("sealed") or [] if isinstance(x, str) and x]
                for k in ("ai", "conns"):
                    for i, x in (d.get(k) or {}).items():
                        if isinstance(x, dict) and identity.clean_user_id(x.get("holder")):
                            out[k][str(i)] = {"holder": identity.clean_user_id(x["holder"]), "dept": str(x.get("dept") or ""),
                                              "added_at": float(x.get("added_at") or 0),
                                              "level": x.get("level") if x.get("level") in LEVELS else "readonly"}
                sch = d.get("school") if isinstance(d.get("school"), dict) else {}
                out["school"] = {"brain": str(sch.get("brain") or ""), "up": sch.get("up") if sch.get("up") in UP else "review"}
            except (ValueError, AttributeError, TypeError) as e:
                print(f"[departments] the store is damaged, nobody gets anything: {type(e).__name__}: {e}",
                      file=sys.stderr)
                out, _broken = _empty(), True
        _data = out
        return out


def _replace(target: Path, body: dict, sync: bool) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f"{target.name}.{secrets.token_hex(4)}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(body, f, ensure_ascii=False, separators=(",", ":"))
            if sync:
                f.flush()
                os.fsync(f.fileno())
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, target)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


class _Change:
    """`with _Change() as d:` edits a copy, writes it, and only then shows it. An error or a full disk changes nothing."""

    def __enter__(self) -> dict:
        _lock.acquire()
        try:
            data = _load()
            if _broken:
                raise DepartmentError("unreadable", "Tệp phòng ban bị hỏng, chưa đổi gì. Nhờ quản trị khôi phục từ bản sao lưu.",
                                      "The department file is damaged, nothing was changed. Restore it from a backup.")
            self.d = json.loads(json.dumps(data))
        except BaseException:
            _lock.release()
            raise
        return self.d

    def __exit__(self, kind, _e, _tb):
        global _data, _rights_cache
        try:
            if kind is None:
                self.d["log"] = self.d["log"][-LOG_MAX:]
                _replace(path(), self.d, sync=True)
                _data = self.d
                _rights_cache = {}       # after the data: see rights_of
        finally:
            _lock.release()
        return False


def _note(d: dict, actor, what: str, who: str = "", dept: str = "", detail: str = "") -> None:
    d["log"].append({"at": round(time.time()), "by": actor.user_id if actor else "", "what": what, "who": who,
                     "dept": dept, "detail": str(detail)[:200]})


# ---- rights -----------------------------------------------------------------------------------------------------------

def _int(value, top: int) -> int:
    try:
        return max(0, min(int(value), top))
    except (TypeError, ValueError, OverflowError):
        return 0


def _usd(value) -> float:
    try:
        n = float(value)
    except (TypeError, ValueError, OverflowError):
        return 0.0
    return round(max(0.0, min(n, MAX_USD)), 4) if n == n else 0.0


def clean_rights(raw, full: bool) -> dict:
    """Known keys with safe values. `full` fills what is missing from DEFAULT_RIGHTS (a department); a person's rights
    keep only what was set, because a missing key means "as the department"."""
    raw = dict(raw) if isinstance(raw, dict) else {}
    if "pick_model" in raw:                      # version 1 had one switch for every model
        raw.setdefault("models", ["*"] if raw["pick_model"] is True else [])
    if isinstance(raw.get("share"), bool):       # and one for every kind of sharing
        raw["share"] = list(SHARES) if raw["share"] else []
    out = {}
    for k, default in DEFAULT_RIGHTS.items():
        if raw.get(k) is None:
            if full:
                out[k] = json.loads(json.dumps(default))
            continue
        if not full and k == "own_brain":
            continue
        v = raw[k]
        if k in FLAGS:
            out[k] = v is True
        elif k == "share":
            out[k] = [x for x in SHARES if isinstance(v, (list, tuple)) and x in v]
        elif k in ("models", "agent_items", "add_conn"):
            out[k] = list(dict.fromkeys(str(x)[:200] for x in v if isinstance(x, str) and x))[:500] \
                if isinstance(v, (list, tuple)) else []
        elif k == "pages":
            out[k] = {str(c)[:200]: lv for c, lv in v.items() if lv in PAGE_LEVELS and c} if isinstance(v, dict) else {}
            if full:
                out[k] = {c: lv for c, lv in out[k].items() if lv}
        elif k == "turns_day":
            out[k] = _int(v, MAX_TURNS)
        elif k == "usd_day":
            out[k] = _usd(v)
        elif k == "background":
            out[k] = v if v in BACKGROUND else ""
        elif k == "agents":
            out[k] = v if v in AGENTS else ""
        elif k == "channels":
            out[k] = [c for c in CHANNELS if isinstance(v, (list, tuple)) and c in v]
        elif k == "connections":
            out[k] = {str(c)[:80]: lv for c, lv in v.items() if lv in LEVELS and c} if isinstance(v, dict) else {}
            if full:
                out[k] = {c: lv for c, lv in out[k].items() if lv}
    return out


def _least_limit(a, b):
    """The tighter of two limits where 0 means none."""
    return min(a, b) if a and b else (a or b)


def _covers(rows, x) -> bool:
    """Does a list of models hold `x` ("card" or "card|model")? "*" holds all, a card holds its models."""
    return "*" in rows or x in rows or x.split("|", 1)[0] in rows


def _holds_item(rows, x) -> bool:
    """Is this assistant or workflow in a list of them? "brain|*" stands for all of one brain."""
    return x in rows or x.split("|", 1)[0] + "|*" in rows


def _both(a, b, covers) -> list:
    """What two lists allow together, where one entry may stand for many (`covers(rows, entry)`)."""
    if "*" in a and "*" in b:
        return ["*"] + [x for x in a if x != "*" and covers(b, x)] + [x for x in b if x != "*" and x not in a and covers(a, x)]
    return list(dict.fromkeys([x for x in b if x != "*" and covers(a, x)] + [x for x in a if x != "*" and covers(b, x)]))


def open_connector(cid) -> bool:
    """A connector a person may add with no word from the owner: one that runs at its provider, at an address the catalog
    fixes. The others start a program on this server or go to an address the person types, so the owner names each."""
    try:
        import mcp_catalog
        c = mcp_catalog.get(cid) or {}
        return bool(c) and not c.get("replaced_by") and c.get("status") != "soon" and not c.get("url_template") and (
            (c.get("transport") in ("http", "sse") and bool(c.get("url"))) or cid in ("google-workspace-official", "botcake"))
    except Exception:  # noqa: BLE001
        return False


def _may_connect(rows, cid) -> bool:
    return cid in rows or ("*" in rows and open_connector(cid))


def _merge(dept: dict, own: dict, head: bool) -> dict:
    out = json.loads(json.dumps(dept))
    if head:
        out["write"] = True
        return out
    for k, v in own.items():
        if k in ("write", "school_ai", "add_ai"):
            out[k] = out[k] and v
        elif k == "share":
            out[k] = [x for x in out[k] if x in v]
        elif k == "models":
            out[k] = _both(out[k], v, _covers)
        elif k == "add_conn":
            out[k] = _both(out[k], v, _may_connect)
        elif k == "agent_items":
            out[k] = v if out[k] is None else _both(out[k], v, _holds_item)
        elif k == "pages":
            out[k] = {c: PAGE_LEVELS[min(PAGE_LEVELS.index(lv), PAGE_LEVELS.index(v[c]))] if c in v else lv
                      for c, lv in out[k].items()}
            out[k] = {c: lv for c, lv in out[k].items() if lv}
        elif k in ("turns_day", "usd_day"):
            out[k] = _least_limit(out[k], v)
        elif k == "background":
            out[k] = BACKGROUND[min(BACKGROUND.index(out[k]), BACKGROUND.index(v))]
        elif k == "agents":
            out[k] = AGENTS[min(AGENTS.index(out[k]), AGENTS.index(v))]
        elif k == "channels":
            out[k] = [c for c in out[k] if c in v]
        elif k == "connections":
            out[k] = {c: LEVELS[min(LEVELS.index(lv), LEVELS.index(v[c]))] if c in v else lv
                      for c, lv in out[k].items()}
            out[k] = {c: lv for c, lv in out[k].items() if lv}
    return out


def rights_of(user_id):
    """What a person may do now, or None for somebody in no department.

    Asked on the event loop, so it never waits for a change being saved: the store is a finished dict that a change
    replaces whole. The cache is taken BEFORE the store is read, and a change replaces the store first: an answer worked
    out from the old store can only land in the old cache, which nobody reads any more."""
    uid = str(user_id or "")
    cache = _rights_cache
    hit = cache.get(uid)
    if hit is not None:
        return hit
    d = _load()
    p = d["people"].get(uid)
    dep = d["departments"].get(p["dept"]) if p else None
    if not dep:
        return None
    head = p["role"] == HEAD
    # What the department connected itself is its own on top of the school's: the head sets the level for the others.
    ours = {c: "full" if head else x["level"] for c, x in d["conns"].items() if x["dept"] == p["dept"]}
    # The owner picks among the shared store's assistants. Those of the department's own brain, which the owner does not
    # open, are the head's to give out.
    items = dep["rights"]["agent_items"]
    items = None if items is None else [*items, dep["brain"] + "|*"]
    out = _merge({**dep["rights"], "agent_items": items, "connections": {**dep["rights"]["connections"], **{c: v for c, v in ours.items() if v}}},
                 p["rights"], head)
    out["connections"].update({c: "full" for c, x in d["conns"].items() if x["holder"] == uid and not x["dept"]})
    out.update(brain=dep["brain"], dept=p["dept"], head=head)
    cache[uid] = out
    return out


# ---- the permission provider ------------------------------------------------------------------------------------------

def answer(q: dict) -> bool:
    """access.py asks: may this account do this. Only True lets it; anything not named below is a no."""
    r = rights_of(q.get("user_id"))
    if r is None:
        return False
    kind, need = q.get("kind"), q.get("need")
    if need == "plugin":
        return kind == "route" and q.get("path") in PATHS
    if need != "member":
        return False
    if kind in ("route", "socket"):
        return True                      # member routes read and change only the caller's own things
    if kind == "brain":
        return q.get("brain") == r["brain"] or q.get("brain") in _load()["common"]
    if kind == "brain_write":
        return r["write"] and q.get("brain") == r["brain"]
    if kind == "connection":
        have = r["connections"].get(q.get("connection"), "")
        want = q.get("level")
        return bool(have) and want in LEVELS[1:] and LEVELS.index(want) <= LEVELS.index(have)
    if kind == "channel":
        return q.get("channel") in r["channels"]
    if kind == "model":
        return model_open(q.get("user_id"), r, str(q.get("provider") or ""), str(q.get("model") or ""))
    if kind == "background":
        want = q.get("level")
        return want in BACKGROUND[1:] and BACKGROUND.index(want) <= BACKGROUND.index(r["background"])
    if kind == "share":
        return q.get("what") in r["share"]
    if kind in ("inbox", "channel_account"):
        have = PAGE_LEVELS.index(r["pages"].get(q.get("channel_account"), ""))
        want = "manage" if kind == "channel_account" else q.get("level")
        return want in PAGE_LEVELS[1:] and PAGE_LEVELS.index(want) <= have
    if kind == "ai_account":
        if q.get("action") == "add":
            return r["add_ai"]
        return _ai_mine(q.get("user_id"), r, q) or (q.get("holder") == identity.OWNER_ID and r["school_ai"])
    if kind == "spend":
        return r["usd_day"] or True
    if kind == "agent":
        action = q.get("action")
        if action == "use":
            return r["agents"] in ("use", "edit") and (q.get("brain") == r["brain"] or q.get("brain") in _load()["common"]) \
                and _agent_open(r["agent_items"], q)
        return action in ("edit", "delete") and r["agents"] == "edit" and q.get("brain") == r["brain"]
    return False


def _agent_open(items, q) -> bool:
    if items is None:
        return True
    lead = f"{q.get('brain')}|{q.get('what')}|"
    # No slug: "may this person use any of them here" (the core asks before it lists).
    return _holds_item(items, lead + str(q.get("item"))) if q.get("item") else \
        f"{q.get('brain')}|*" in items or any(x.startswith(lead) for x in items)


# ---- AI accounts and models -------------------------------------------------------------------------------------------
# The core keeps who signed an AI account in and asks here who may use it (ai_accounts.py). A person's own account is that
# person's; one a head added for the department is everybody's there. The owner's work never runs on either.

def _ai_mine(uid, r, q) -> bool:
    x = _load()["ai"].get(f"{q.get('provider')}|{q.get('account')}")
    if not x or x["holder"] != q.get("holder") or (x["added_at"] and x["added_at"] != q.get("added_at")):
        return False
    return x["dept"] == r["dept"] if x["dept"] else x["holder"] == uid


def _ai_cards(uid, r) -> set:
    """The cards of the Models page this person has an account of its own or of the department on."""
    return {k.split("|", 1)[0] for k, x in _load()["ai"].items()
            if (x["dept"] == r["dept"] if x["dept"] else x["holder"] == uid)}


def has_ai(provider) -> bool:
    """main._providers_view: is this card signed in for the person behind the code running now, though the owner never did?"""
    import ai_accounts
    uid = ai_accounts.acting()
    r = rights_of(uid) if uid and uid != identity.OWNER_ID else None
    return bool(r) and provider in _ai_cards(uid, r)


def rank_ai(uid, provider, accs) -> list:
    """ai_accounts.keep: the accounts of a card in the order this person runs them: its own, the department's, the
    school's."""
    r = rights_of(uid)
    if not r or len(accs) < 2:
        return accs
    ai = _load()["ai"]

    def place(a):
        x = ai.get(f"{provider}|{a.get('id')}")
        return 2 if not x else 1 if x["dept"] else 0
    return sorted(accs, key=place)


def model_open(uid, r, provider, model) -> bool:
    """May this person pick `model` of a card. Any model on its own or the department's account, else what was granted."""
    if not provider:
        return False
    if provider in _ai_cards(uid, r):
        return True
    rows = r["models"] if r["school_ai"] else []
    if not model:
        return "*" in rows or any(x.split("|", 1)[0] == provider for x in rows)
    return _covers(rows, f"{provider}|{model}")


def settle_model(uid, mcfg: dict) -> dict:
    """main._member_engine: the model settings of a turn, moved to a granted model when the install's default is not one.
    With no model granted by name everybody runs on the default the owner chose."""
    r = rights_of(uid)
    if not r or not r["models"] or "*" in r["models"]:
        return mcfg
    main = mcfg.get("main") or {}
    if model_open(uid, r, str(main.get("provider") or ""), str(main.get("model") or "-")):
        return mcfg
    card, _, model = r["models"][0].partition("|")
    return {**mcfg, "main": {"provider": card, "model": model}}


def model_refusal(uid, provider, model) -> str:
    """The same turn after the core moved it to another card (the first one out of quota): never to one not granted."""
    r = rights_of(uid)
    if not r or not r["models"] or model_open(uid, r, str(provider or ""), str(model or "-")):
        return ""
    return localefmt.chu("Mô hình AI phòng bạn được cấp đang tạm hết lượt. Thử lại sau, hoặc thêm AI của bạn ở trang Phòng ban.",
                         "The AI model granted to your department is out of quota for now. Try later, or add your own AI on "
                         "the Departments page.")


def _held_count(d, kind, uid, dept) -> int:
    return sum(1 for x in d[kind].values() if (x["dept"] == dept if dept else x["holder"] == uid and not x["dept"]))


def _hold_for(actor, for_dept) -> str:
    """The department an own AI account or connection is for, "" when it is for the person alone."""
    r = rights_of(actor.user_id) if isinstance(actor, identity.Principal) and not actor.is_owner else None
    if not r:
        raise _forbidden()
    if not for_dept:
        return ""
    if not r["head"]:
        raise _forbidden()
    return r["dept"]


def ai_added(holder, provider, account, choice, added_at) -> None:
    """The core signed an AI account in (ctx.on_ai_account). Raising takes that sign-in back."""
    if holder == identity.OWNER_ID:
        return
    who = identity.user(holder, "system")
    r = rights_of(holder)
    if not r or not r["add_ai"]:
        raise _forbidden()
    dept = _hold_for(who, (choice or {}).get("scope") == "dept")
    with _Change() as d:
        if _held_count(d, "ai", holder, dept) >= (AI_MAX_DEPT if dept else AI_MAX):
            raise DepartmentError("too_many", "Đã đủ số tài khoản AI. Gỡ bớt rồi thêm.", "No room for another AI account.")
        d["ai"][f"{provider}|{account}"] = {"holder": holder, "dept": dept, "added_at": float(added_at or 0), "level": "full"}
        _note(d, who, "ai_new", dept=r["dept"], detail=provider)


def ai_removed(provider, account, _added_at=None) -> None:
    key = f"{provider}|{account}"
    if key in _load()["ai"]:
        with _Change() as d:
            x = d["ai"].pop(key, None) or {}
            _note(d, None, "ai_removed", who=x.get("holder", ""), dept=x.get("dept", ""), detail=provider)


def add_ai_key(actor, provider, api_key, label, for_dept) -> str:
    """Keep an API key a person brought. Written beside the owner's keys (the core encrypts them) with the person as its
    holder, and never into the card's old single-key field, which the owner's own work reads."""
    import ai_accounts
    import config
    import model_routing
    dept = _hold_for(actor, for_dept)
    uid, r = actor.user_id, rights_of(actor.user_id)
    field = ai_accounts.API_CARDS.get(provider)
    api_key = str(api_key or "").strip()
    if not r["add_ai"]:
        raise _forbidden()
    if not field:
        raise DepartmentError("bad_card", "Loại AI này không thêm bằng khoá được.", "This AI takes no key.")
    if not (8 <= len(api_key) <= 400) or re.search(r"\s", api_key):
        raise DepartmentError("bad_key", "Khoá API không đúng dạng.", "This does not look like an API key.")
    with config._SETTINGS_LOCK:
        cfg = config.read_settings()
        m = cfg.setdefault("model", {})
        accs = model_routing.accounts(m, provider, field)
        if any(a["key"] == api_key for a in accs):
            raise DepartmentError("same_key", "Khoá này đã có trên máy.", "This key is here already.")
        aid = model_routing.new_account_id()
        entry = ai_accounts.put(m, provider, aid, uid)
        m.setdefault("account_keys", {}).update({a["id"]: a["key"] for a in accs if a["key"]}, **{aid: api_key})
        m.setdefault("accounts", {})[provider] = [
            {"id": a["id"], "label": a["label"], "enabled": a["enabled"]} for a in accs] + [
            {"id": aid, "label": _text(label, 60) or "API", "enabled": True}]
        config.write_settings(cfg)
    try:
        ai_added(uid, provider, aid, {"scope": "dept" if dept else ""}, entry["added_at"])
    except BaseException:
        ai_accounts.remove(provider, aid)
        raise
    return aid


def remove_ai(actor, provider, account) -> None:
    """Sign out and forget one: its holder's own, a head's for the department, anyone's for the owner."""
    import ai_accounts
    x = _load()["ai"].get(f"{provider}|{account}")
    if not x:
        raise DepartmentError("unknown", "Không có tài khoản AI này.", "No such AI account.")
    _may_drop(actor, x)
    if not ai_accounts.remove(provider, account):
        raise DepartmentError("ai", "Chưa gỡ được tài khoản AI này. Thử lại.", "This AI account could not be removed.")
    ai_removed(provider, account)


def _may_drop(actor, x) -> None:
    if isinstance(actor, identity.Principal) and actor.known:
        r = None if actor.is_owner else rights_of(actor.user_id)
        if actor.is_owner or (r and (x["dept"] == r["dept"] and r["head"] if x["dept"] else x["holder"] == actor.user_id)):
            return
    raise _forbidden()


# ---- own connections --------------------------------------------------------------------------------------------------

def sees_connection(conn, who) -> bool:
    """mcp_store: is this connection there at all for the work running now? `who`: "" for the owner, the bots and the
    server's own work, else an account id. A held one is only its holder's or its department's."""
    held = conn.get("holder")
    if not who:
        return not held
    r = rights_of(who)
    if r is None:
        return not held                  # an account another provider answers for: the core asks it as before
    return bool(r["connections"].get(conn.get("id")))


def may_add_connection(actor, connector, for_dept) -> str:
    """Refuse, or say which department it is for ("" the person alone)."""
    dept = _hold_for(actor, for_dept)
    if not _may_connect(rights_of(actor.user_id)["add_conn"], str(connector or "")):
        raise DepartmentError("connector", "Bạn chưa được tự thêm kết nối này. Nhờ quản trị mở.",
                              "You may not add this connection. Ask the administrator.")
    if _held_count(_load(), "conns", actor.user_id, dept) >= (CONN_MAX_DEPT if dept else CONN_MAX):
        raise DepartmentError("too_many", "Đã đủ số kết nối. Gỡ bớt rồi thêm.", "No room for another connection.")
    return dept


def hold_connection(actor, cid, dept, level) -> None:
    with _Change() as d:
        d["conns"][cid] = {"holder": actor.user_id, "dept": dept, "added_at": time.time(),
                           "level": level if level in LEVELS else "readonly"}
        _note(d, actor, "conn_new", dept=rights_of(actor.user_id)["dept"], detail=_conn_name(cid))


def _conn_name(cid) -> str:
    try:
        import mcp_store
        return str((mcp_store.get_connection(cid) or {}).get("label") or "")
    except Exception:  # noqa: BLE001
        return ""


def set_connection_level(actor, cid, level) -> None:
    """How far the staff of a department go through a connection the department added. The head always goes all the way."""
    with _Change() as d:
        x = d["conns"].get(str(cid or ""))
        if not x or not x["dept"] or level not in LEVELS:
            raise DepartmentError("unknown", "Không có kết nối này.", "No such connection.")
        _may_drop(actor, x)
        x["level"] = level


def may_drop_connection(actor, cid) -> None:
    x = _load()["conns"].get(str(cid or ""))
    if not x:
        raise DepartmentError("unknown", "Không có kết nối này.", "No such connection.")
    _may_drop(actor, x)


def forget_connection(cid) -> None:
    if cid in _load()["conns"]:
        with _Change() as d:
            x = d["conns"].pop(cid, None) or {}
            _note(d, None, "conn_removed", who=x.get("holder", ""), dept=x.get("dept", ""))


def held_by(uid="", dept="") -> dict:
    """What leaves with a person (its own) or with a department: {"ai": ["card|id"], "conns": [ids]}."""
    d = _load()
    mine = (lambda x: x["dept"] == dept) if dept else (lambda x: x["holder"] == uid and not x["dept"])
    return {k: [i for i, x in d[k].items() if mine(x)] for k in ("ai", "conns")}


def _pass_on(d, uid, to) -> None:
    """The department's AI and connections a leaving head added go on under another head; with none they are dropped by the
    caller."""
    import ai_accounts
    import config
    for k in ("ai", "conns"):
        for i, x in d[k].items():
            if x["holder"] == uid and x["dept"]:
                x["holder"] = to
                if k == "ai":
                    card, _, aid = i.partition("|")
                    with config._SETTINGS_LOCK:
                        cfg = config.read_settings()
                        ai_accounts.put(cfg.setdefault("model", {}), card, aid, to, x["added_at"])
                        config.write_settings(cfg)


# ---- the owner sees activity, not content -----------------------------------------------------------------------------

def hidden_brain(name) -> bool:
    """A brain of a department (now, or before it was deleted) or of one person."""
    name = str(name or "")
    d = _load()
    if not name or not (d["departments"] or d["people"] or d["sealed"]):
        return False
    if any(dep["brain"] == name for dep in d["departments"].values()) or name in d["sealed"]:
        return True
    import own_sub_brain
    return bool(own_sub_brain.claimed_by_name(name))


def _name_in_list(brain) -> str:
    import brain_scope
    raw = str(brain or "")
    return brain_scope.name(raw[5:] if raw.startswith("path:") else raw, _brains_dir()) if raw and raw != "brain" else ""


def hidden_from_owner(brain) -> bool:
    """main._brain_root and the other ways into a brain: refuse it to the owner's requests and turns. The server's own work
    (reminders, loops, the backup) and the people of the department go on as before."""
    if not (_load()["departments"] or _load()["sealed"]) or identity.acting_user() != identity.OWNER_ID:
        return False
    return hidden_brain(_name_in_list(brain))


def hidden_path(path) -> bool:
    """Is this file or folder inside a brain the owner does not open? For the owner's requests and turns only."""
    if not (_load()["departments"] or _load()["sealed"]) or identity.acting_user() != identity.OWNER_ID:
        return False
    try:
        p, base = Path(str(path)).resolve(), _brains_dir().resolve()
        return base in p.parents and hidden_brain(p.relative_to(base).parts[0])
    except (OSError, ValueError):
        return True


def files_stay_in_brain() -> bool:
    """main._files_ceiling: with departments, or for a person's own request, the file pages never climb above the brain
    they were opened on. Without either, a UNETI AI used on its own computer browses the whole disk as before."""
    return bool(_load()["departments"] or _load()["sealed"]) or _ROUTE.get() is not None


def open_folders(paths) -> list:
    """The brain folders a list shows to whoever is acting: all of them, without the hidden ones for the owner."""
    paths = list(paths)
    if identity.acting_user() != identity.OWNER_ID or not (_load()["departments"] or _load()["sealed"]):
        return paths
    return [p for p in paths if not hidden_brain(Path(str(p)).name)]


def owner_wall(home, work=()):
    """brain_wall.current for the owner's own chat: the hidden brains, and the stores that hold everybody's chats, are
    closed to the engine too. None when no department exists: then nothing changes for the owner."""
    d = _load()
    if not (d["departments"] or d["people"] or d["sealed"]):
        return None
    import brain_wall
    here = brain_wall._real(home)
    shut = [p for p, name in brain_wall.brains().items() if hidden_brain(name) and not brain_wall._under(here, p)]
    if not shut:
        return None
    return brain_wall.Wall(here, tuple(shut + [s for s in brain_wall._stores() if not brain_wall._under(s, here)]), (), ())


def private_person(uid) -> bool:
    """view_as: a person whose chats the owner does not open, only counts."""
    return str(uid or "") in _load()["people"]


def private_chats_sql() -> str:
    """sessions.py: the condition that keeps people's chats out of a list or a search made for the owner, and out of the
    owner's self-learning. "" when it is made for one of them, or there are none."""
    return "NOT EXISTS (SELECT 1 FROM session_users su WHERE su.session_id = s.id)" \
        if _load()["people"] and identity.acting_user() in ("", identity.OWNER_ID) else ""


def private_chat(path) -> bool:
    """main._auth_guard, for the owner's requests: does this address name a chat of a person?"""
    parts = str(path or "").split("/")
    if len(parts) < 3 or parts[1] != "sessions" or not parts[2] or not _load()["people"]:
        return False
    import sessions
    return private_person(sessions.get_store().session_user(parts[2]))


# ---- the brain pages for its people ------------------------------------------------------------------------------------
# The menu is the same for everybody: Brain, Files and Skills open for staff too, on their own brain, the department's and
# the shared store. The routes behind those pages were made for the owner, who may ask for any brain. They are class
# "member" in this copy (apply_brand.py), and every one of them finds its folder through main._brain_root or
# routes/graph._resolve_graph_roots, where `route_root` answers for a person's request: a brain that person may open, for a
# change one it may write, or a 403. Paths inside it are checked again on every write (`route_write_refusal`).

BRAIN_ROUTES = {
    "GET": frozenset(("/files/list", "/files/tree-prefs", "/files/search", "/files/resolve", "/files/md-hong", "/files/read",
                      "/files/view", "/files/download", "/files/raw", "/files/zip", "/files/mdindex", "/graph", "/graph/counts",
                      "/ws/graph", "/skills", "/skills/get", "/agents", "/workflows", "/vault/check")),
    "POST": frozenset(("/files/write", "/files/mkdir", "/files/delete", "/files/rename", "/files/upload", "/files/taskcheck",
                       "/skills", "/skills/toggle", "/skills/delete", "/skills/group")),
}
ROUTE_BODY_MAX = 60 * 1024 * 1024
_ROUTE: ContextVar = ContextVar("uneti_brain_route", default=None)      # (person, path, is it a change)


def _no(vi, en):
    from fastapi import HTTPException
    return HTTPException(status_code=403, detail=localefmt.chu(vi, en))


def enter_route(principal, method, path, size=None) -> str:
    """main._auth_guard and the graph socket: remember whose request this is. Returns why it cannot go on, "" when it can."""
    _ROUTE.set(None)
    method = "GET" if method in ("HEAD", "WS") else str(method or "").upper()
    if not isinstance(principal, identity.Principal) or not principal.known or principal.is_owner \
            or path not in BRAIN_ROUTES.get(method, ()):
        return ""
    if method == "POST":
        try:
            if int(size) > ROUTE_BODY_MAX:
                return localefmt.chu("Tệp quá lớn, mỗi lần tối đa 60 MB.", "The file is too large, 60 MB at most.")
        except (TypeError, ValueError):
            return localefmt.chu("Yêu cầu thiếu độ dài.", "The request names no length.")
    _ROUTE.set((principal.user_id, path, method == "POST"))
    return ""


def route_root(brain):
    """The folder a person's request on a brain page works in; None when this is no such request. Raises a 403 for a brain
    that is not this person's to open, or to change."""
    ctx = _ROUTE.get()
    if ctx is None:
        return None
    import access
    uid, path, writes = ctx
    raw = str(brain or "")
    raw = raw[5:] if raw.startswith("path:") else raw
    if raw in ("", "brain"):
        import main
        raw = main._member_default_brain(uid)
    import brain_scope
    name = brain_scope.name(raw, _brains_dir()) if raw != "brain" else ""
    if not name or not access.brain_allowed(uid, name):
        raise _no("Bạn không mở được bộ não này.", "You may not open this brain.")
    if writes and not access.brain_writable(uid, name):
        raise _no("Bạn chỉ được đọc bộ não này.", "You may only read this brain.")
    if writes and path.startswith("/skills") and not _keeps(uid, name):
        raise _no("Kỹ năng của phòng được đưa lên từ bộ não riêng của bạn. Tạo hoặc sửa ở đó.",
                  "The department's skills come from your own brain. Make or change them there.")
    if path == "/files/zip" and not access._own_sub_brain(uid, name) and not access.share_allowed(uid, "export"):
        raise _no("Phòng bạn chưa được xuất tệp ra ngoài.", "Your department may not export files.")
    return str(_brains_dir() / name)


def _keeps(uid, name) -> bool:
    """Whose word goes into the memory and the skills everybody of a brain loads: a person's in its own brain, the head's in
    the department's."""
    import access
    r = rights_of(uid)
    return access._own_sub_brain(uid, name) or bool(r and r["head"] and name == r["brain"])


def route_hides(root, path) -> bool:
    """In a person's request: is this file or folder one of the private folders of a brain it shares (chat transcripts,
    received files, run logs: mcp_hub.account_private_rel, the rule its chat follows)? Its own brain hides nothing."""
    ctx = _ROUTE.get()
    if ctx is None:
        return False
    try:
        import access
        import mcp_hub
        base = Path(str(root)).resolve()
        rel = Path(str(path)).resolve().relative_to(base)
        return mcp_hub.account_private_rel(rel) and not access._own_sub_brain(ctx[0], base.name)
    except (OSError, ValueError):
        return True


def route_prune(root, folder, dirs, files=None) -> None:
    """For the walks behind search, the note index and the .zip: take what `route_hides` out of one step of os.walk."""
    if _ROUTE.get() is None:
        return
    for names in (dirs, files if files is not None else []):
        names[:] = [x for x in names if not route_hides(root, os.path.join(folder, x))]


def route_refusal(root, target) -> str:
    """Why a person's request may not read or change this path of a brain it opened, "" when it may."""
    if route_hides(root, target):
        return localefmt.chu("Đây là thư mục riêng tư của bộ não: bản ghi trò chuyện, tệp nhận được, nhật ký chạy.",
                             "This is a private folder of the brain: chat transcripts, received files, run logs.")
    return route_write_refusal(root, target)


def route_write_refusal(root, target) -> str:
    """Why a person's request may not change this path of a brain it writes in, "" when it may. The same places its chat may
    not write: what runs or configures code, what an engine loads as instructions, assistants and workflows, which go
    through the head's approval, and in a shared brain its memory and skills."""
    ctx = _ROUTE.get()
    if ctx is None or not ctx[2]:
        return ""
    try:
        parts = Path(str(target)).relative_to(Path(str(root)).resolve()).parts
    except ValueError:
        parts = ("..",)
    import team_gate
    first = parts[0].rstrip(". ").casefold() if parts else ""
    import bot_paths
    if any(x.startswith(".") or ":" in x for x in parts) or team_gate.protected_rel("/".join(parts)) \
            or (parts and parts[-1].rstrip(". ").casefold() in bot_paths.INSTRUCTION_FILES):
        return localefmt.chu("Đây là tệp hệ thống của bộ não, không sửa ở đây được.", "This is a system file of the brain.")
    if first in ("agents", "workflows"):
        return localefmt.chu("Trợ lý và quy trình được soạn trong khung chat rồi trưởng phòng duyệt.",
                             "Assistants and workflows are drafted in the chat, then approved by the head of department.")
    if first in ("memory", "skills") and not _keeps(ctx[0], Path(str(root)).name):
        return localefmt.chu("Bộ nhớ và kỹ năng chung của phòng do trưởng phòng giữ.",
                             "The head of department keeps the shared memory and skills.")
    return ""


# ---- the daily limits -------------------------------------------------------------------------------------------------
# The core only carries the "spend" question; nothing in it stops a turn. main._member_engine asks `turn_refusal` once
# for every turn of an account (the dashboard chat, a linked Telegram or Zalo chat, background work).

def _today() -> str:
    return localefmt.now().strftime("%Y-%m-%d")


def _load_turns() -> dict:
    global _turns
    day = _today()
    if _turns is None:
        try:
            d = json.loads(usage_path().read_text(encoding="utf-8"))
            _turns = {"day": str(d["day"]), "people": {str(k): int(v) for k, v in d["people"].items()},
                      "depts": {str(k): int(v) for k, v in d["depts"].items()}}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            _turns = {"day": day, "people": {}, "depts": {}}
    if _turns["day"] != day:
        _turns = {"day": day, "people": {}, "depts": {}}
    return _turns


def turns_today() -> dict:
    with _turn_lock:
        t = _load_turns()
        return {"people": dict(t["people"]), "depts": dict(t["depts"])}


def _usd_today(uid: str) -> float:
    now = time.monotonic()
    hit = _usd_cache.get(uid)
    if hit and now - hit[0] < USD_TTL:
        return hit[1]
    import account_activity
    got = account_activity.usage_for([uid], 1)["accounts"].get(uid) or {}
    usd = float((got.get("total") or {}).get("cost_usd") or 0)
    if len(_usd_cache) > 5000:
        _usd_cache.clear()
    _usd_cache[uid] = (now, usd)
    return usd


def turn_refusal(user_id) -> str:
    """Why this account may not start another turn now, "" when it may; a turn that may start is counted. Accounts of no
    department are refused by `answer` long before this. A counter that cannot be written stops nobody."""
    r = rights_of(user_id)
    if r is None:
        return ""
    if r["usd_day"]:
        try:
            spent = _usd_today(user_id)
        except Exception as e:  # noqa: BLE001 - a limit that cannot be checked holds
            print(f"[departments] cannot read the spend of {user_id}: {type(e).__name__}: {e}", file=sys.stderr)
            return localefmt.chu("Chưa kiểm được hạn mức chi hôm nay. Thử lại sau ít phút.",
                                 "Today's spending could not be checked. Try again in a few minutes.")
        if spent >= r["usd_day"]:
            return localefmt.chu("Bạn đã dùng hết hạn mức chi của hôm nay. Mai dùng tiếp, hoặc nhờ trưởng phòng nâng mức.",
                                 "You have used today's spending limit. Continue tomorrow, or ask your head of department.")
    with _turn_lock:
        t = _load_turns()
        dep = _load()["departments"].get(r["dept"]) or {}
        mine, pool = t["people"].get(user_id, 0), t["depts"].get(r["dept"], 0)
        if r["turns_day"] and mine >= r["turns_day"]:
            return localefmt.chu("Bạn đã hỏi đủ {n} lượt của hôm nay. Mai dùng tiếp, hoặc nhờ trưởng phòng nâng mức.",
                                 "You have used your {n} questions for today. Continue tomorrow, or ask your head of "
                                 "department.", n=r["turns_day"])
        if dep.get("pool_day") and pool >= dep["pool_day"]:
            return localefmt.chu("Phòng đã dùng hết {n} lượt của hôm nay. Mai dùng tiếp, hoặc nhờ quản trị nâng mức.",
                                 "Your department has used its {n} questions for today. Continue tomorrow, or ask the "
                                 "administrator.", n=dep["pool_day"])
        import department_skills
        department_skills.touched(user_id)
        t["people"][user_id] = mine + 1
        t["depts"][r["dept"]] = pool + 1
        try:
            _replace(usage_path(), t, sync=False)
        except OSError as e:
            print(f"[departments] cannot keep the counter: {e}", file=sys.stderr)
    return ""


_own_tried: set = set()
_own_locks: dict = {}


def _first_visit(user_id, r) -> None:
    """The private brain is made when its person first comes in, not for a whole list at once: about 1 MB and half a
    second each, and many on a list never come. Tried once per run, so a full disk does not slow every page."""
    if not r["own_brain"] or user_id in _own_tried:
        return
    import own_sub_brain
    # The first page asks several things at once. All of them wait for the one that makes the brain, or the first chat
    # would open in the department's.
    lock = _own_locks.setdefault(user_id, threading.Lock())
    if not lock.acquire(timeout=5):
        return
    try:
        if user_id not in _own_tried and not own_sub_brain.find(user_id):
            make_own_brain(user_id)
    except Exception as e:  # noqa: BLE001 - the person works in the department's brain meanwhile
        print(f"[departments] own brain of {user_id}: {type(e).__name__}: {e}", file=sys.stderr)
    finally:
        _own_tried.add(user_id)
        _own_locks.pop(user_id, None)
        lock.release()


def brain_path(user_id) -> str:
    """Where a new chat opens when the person picked nothing and has no private brain yet."""
    r = rights_of(user_id)
    if not r:
        return ""
    _first_visit(user_id, r)
    import own_sub_brain
    own = own_sub_brain.find(user_id)
    return own[0]["path"] if own else str(_brains_dir() / r["brain"])


def list_brains(user_id, list_all) -> dict:
    """The rows of the brain list that could be this person's, before the core asks its full questions about each. With a
    private brain for everyone the list is as long as the school, and one page load must not read all of it. This only
    leaves rows out; what stays is still checked (access.brain_allowed). `list_all` is the core's own listing."""
    r = rights_of(user_id)
    if not r:
        return list_all()
    import brain_label
    import own_sub_brain
    import sub_brain
    _first_visit(user_id, r)
    base = _brains_dir()
    own = [x["folder"] for x in own_sub_brain.find(user_id)]
    out = []
    for name in dict.fromkeys([*own, r["brain"], *_load()["common"]]):
        p = base / name
        if name and p.is_dir():
            main = sub_brain.parent_root(p)
            out.append({"name": name, "label": brain_label.display(p), "path": str(p), "notes": 0, "notes_capped": False,
                        "is_default": False, "parent": main.name if main is not None else "", "shared": False})
    return {"brains": out}


# ---- who may change what ----------------------------------------------------------------------------------------------

def _brains_dir() -> Path:
    import sub_brain
    return sub_brain._brains_dir()


def _forbidden():
    return DepartmentError("forbidden", "Bạn không có quyền làm việc này.", "You may not do this.")


def scope(actor) -> str:
    """"" for the owner (every department), the department id for a head of department; anyone else is refused."""
    if isinstance(actor, identity.Principal) and actor.known:
        if actor.is_owner:
            return ""
        import accounts
        r = rights_of(actor.user_id)
        if r and r["head"] and accounts.usable(actor.user_id):
            return r["dept"]
    raise _forbidden()


def _owner_only(actor) -> None:
    if scope(actor):
        raise _forbidden()


def _may_touch(actor, d: dict, uid: str) -> dict:
    """The person's record when `actor` may change that person. A head of department: ordinary staff of its own
    department only, never another head and never itself."""
    mine = scope(actor)
    p = d["people"].get(str(uid or ""))
    if not p:
        raise DepartmentError("unknown", "Không có người này.", "No such person.")
    if mine and (p["dept"] != mine or p["role"] == HEAD or uid == actor.user_id):
        raise _forbidden()
    return p


def _dept(d: dict, did) -> dict:
    dep = d["departments"].get(str(did or ""))
    if not dep:
        raise DepartmentError("no_department", "Không có phòng này.", "No such department.")
    return dep


def _text(value, top: int) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[\x00-\x1f\x7f]", " ", str(value or ""))).strip()[:top]


# ---- departments (the owner) ------------------------------------------------------------------------------------------

def free_brains() -> list:
    """Brains the owner may give a department or everyone: main brains of the list that nobody else holds. The
    install's default brain is the owner's own and is left out."""
    import brain_label
    import own_sub_brain
    import sub_brain
    d = _load()
    taken = {dep["brain"]: dep["name"] for dep in d["departments"].values()}
    try:
        import main
        default = Path(main._default_brain_dir()).resolve()
    except Exception:  # noqa: BLE001 - no app around (tests)
        default = None
    out = []
    base = _brains_dir()
    for p in sorted(base.iterdir(), key=lambda x: x.name.lower()) if base.is_dir() else []:
        try:
            if p.name.startswith(".") or not p.is_dir() or (default and p.resolve() == default):
                continue
            if sub_brain.declared_parent(p) or own_sub_brain.claimed(p):
                continue
        except OSError:
            continue
        out.append({"folder": p.name, "label": brain_label.display(p), "dept": taken.get(p.name, ""),
                    "common": p.name in d["common"], "sealed": p.name in d["sealed"]})
    return out


def _check_brain(folder, d, keep="") -> str:
    folder = str(folder or "")
    row = next((b for b in free_brains() if b["folder"] == folder), None)
    if not row:
        raise DepartmentError("bad_brain", "Bộ não này không dùng được cho phòng. Chọn bộ não khác hoặc tạo mới.",
                              "This brain cannot be used for a department. Pick another one or make a new one.")
    if any(dep["brain"] == folder for did, dep in d["departments"].items() if did != keep):
        raise DepartmentError("brain_taken", "Bộ não này đang thuộc phòng khác.", "Another department uses this brain.")
    if folder == d["school"]["brain"]:
        raise DepartmentError("brain_school", "Bộ não này đang là bộ não trường.", "This is the school's own brain.")
    if folder in d["common"]:
        raise DepartmentError("brain_common", "Bộ não này đang dùng chung toàn trường.", "This brain is shared with everyone.")
    return folder


def create_department(actor, name, brain, rights=None, pool_day=0) -> str:
    _owner_only(actor)
    with _Change() as d:
        name = _text(name, NAME_MAX)
        if not name:
            raise DepartmentError("no_name", "Nhập tên phòng.", "Type a department name.")
        if any(dep["name"].casefold() == name.casefold() for dep in d["departments"].values()):
            raise DepartmentError("name_taken", "Đã có phòng tên này.", "A department has this name already.")
        did = "p" + secrets.token_hex(4)
        d["departments"][did] = {"name": name, "brain": _check_brain(brain, d), "created": time.time(), "up": "auto",
                                 "pool_day": _int(pool_day, MAX_TURNS), "rights": clean_rights(rights or {}, full=True)}
        d["sealed"] = [x for x in d["sealed"] if x != d["departments"][did]["brain"]]
        _note(d, actor, "department_new", dept=did, detail=name)
    return did


def update_department(actor, did, name=None, rights=None, pool_day=None) -> None:
    _owner_only(actor)
    with _Change() as d:
        dep = _dept(d, did)
        if name is not None:
            name = _text(name, NAME_MAX)
            if not name:
                raise DepartmentError("no_name", "Nhập tên phòng.", "Type a department name.")
            if any(x["name"].casefold() == name.casefold() for k, x in d["departments"].items() if k != did):
                raise DepartmentError("name_taken", "Đã có phòng tên này.", "A department has this name already.")
            dep["name"] = name
        if pool_day is not None:
            dep["pool_day"] = _int(pool_day, MAX_TURNS)
        if rights is not None:
            dep["rights"] = clean_rights({**dep["rights"], **rights}, full=True)
        _note(d, actor, "department_edit", dept=did)


def delete_department(actor, did, people="", to="", hand_over=None) -> dict:
    """Close a department. Its people first: `people` "move" puts them into the department `to`, "remove" closes their
    accounts (`remove_person`, `hand_over` is the core's). The brain stays on disk and stays closed to the owner: it can be
    given to a new department. Returns what it held itself, for the caller to sign out ({"ai", "conns"})."""
    _owner_only(actor)
    d = _load()
    name = _dept(d, did)["name"]
    inside = [uid for uid, p in d["people"].items() if p["dept"] == did]
    if inside and people not in ("move", "remove"):
        raise DepartmentError("not_empty", f"Phòng còn {len(inside)} người. Chọn chuyển họ sang phòng khác hoặc xoá tài khoản.",
                              f"The department still has {len(inside)} people. Move them or remove their accounts.")
    if inside and people == "move":
        if to == did:
            raise DepartmentError("no_department", "Chọn một phòng khác.", "Pick another department.")
        _dept(d, to)
    held = held_by(dept=did)
    with _Change() as d:                 # first, so nobody runs on them and no head has to pass them on
        for k, ids in held.items():
            for i in ids:
                d[k].pop(i, None)
    heads_last = sorted(inside, key=lambda u: d["people"][u]["role"] == HEAD)      # they take over the others' work
    for uid in heads_last:
        move_person(actor, uid, to) if people == "move" else remove_person(actor, uid, hand_over)
    with _Change() as d:
        dep = _dept(d, did)
        if any(p["dept"] == did for p in d["people"].values()):
            raise DepartmentError("not_empty", "Vừa có người được thêm vào phòng này. Thử lại.", "Someone was just added. Try again.")
        if dep["brain"] and dep["brain"] not in d["sealed"]:
            d["sealed"].append(dep["brain"])
        del d["departments"][did]
        _note(d, actor, "department_delete", dept=did, detail=name)
    return held


def set_school(actor, brain=None, up=None) -> None:
    """Which brain gathers the skills departments send up ("" the install's own), and whether the owner looks first."""
    _owner_only(actor)
    with _Change() as d:
        if brain is not None:
            brain = str(brain or "")
            if brain and not any(b["folder"] == brain and not b["dept"] and not b["sealed"] for b in free_brains()):
                raise DepartmentError("bad_brain", "Bộ não này không làm bộ não trường được.", "This brain cannot be the school's.")
            d["school"]["brain"] = brain
        if up in UP:
            d["school"]["up"] = up
        _note(d, actor, "school")


def set_up(actor, did, up) -> None:
    """How the skills of a department's people get into its brain. The head decides, or the owner."""
    mine = scope(actor)
    if (mine and mine != did) or up not in UP:
        raise _forbidden()
    with _Change() as d:
        _dept(d, did)["up"] = up
        _note(d, actor, "skills_up", dept=did)


def set_common(actor, folders) -> None:
    """Brains everyone in any department may read (school rules, templates). Nobody but the owner writes there."""
    _owner_only(actor)
    with _Change() as d:
        want = []
        for f in folders if isinstance(folders, (list, tuple)) else []:
            if f in d["common"] and f not in want:
                want.append(f)
            elif f not in want:
                if f in d["sealed"]:
                    raise DepartmentError("sealed", "Bộ não của một phòng đã xoá thì không mở cho cả trường được.",
                                          "The brain of a deleted department cannot be opened to everyone.")
                want.append(_check_brain(f, {**d, "common": [], "school": {"brain": ""}}))
        d["common"] = want
        _note(d, actor, "common_brains", detail=", ".join(want))


# ---- people -----------------------------------------------------------------------------------------------------------

def sign_in_name(name) -> str:
    """"Nguyễn Văn An" -> "nguyenvanan": the sign-in name proposed for a person."""
    s = unicodedata.normalize("NFD", str(name or "").lower().replace("đ", "d"))
    return re.sub(r"[^a-z0-9]", "", s)[:34]


def _new_id(wanted, name, taken) -> str:
    import accounts
    wanted = str(wanted or "").strip().lower()
    if wanted:
        if identity.clean_user_id(wanted) != wanted or wanted in (identity.OWNER_ID,) \
                or wanted.startswith(accounts.REMOVED_PREFIX):
            raise DepartmentError("bad_id", "Tên đăng nhập chỉ gồm chữ thường không dấu, số, gạch nối, gạch dưới.",
                                  "A sign-in name holds only small letters, digits, - and _.")
        if wanted in taken:
            raise DepartmentError("taken", f"Tên đăng nhập {wanted} đã có người dùng.", f"The sign-in name {wanted} is taken.")
        return wanted
    base = sign_in_name(name) or "nhanvien"
    if base == identity.OWNER_ID:
        base += "1"
    if base not in taken:
        return base
    n = 2
    while f"{base}{n}" in taken:
        n += 1
    return f"{base}{n}"


def _account_error(e):
    code = getattr(e, "code", "")
    if code == "owner_has_no_password":
        return DepartmentError(code, "Đặt mật khẩu cho chủ máy trước (trang Tài khoản), rồi mới thêm được người.",
                               "Set the owner's password first (Account page), then add people.")
    if code == "taken":
        return DepartmentError(code, "Tên đăng nhập này đã có người dùng.", "This sign-in name is taken.")
    return DepartmentError(code or "account", "Chưa làm được với tài khoản này. Thử lại.",
                           "The account could not be changed. Try again.")


def add_people(actor, did, rows) -> list:
    """Add people to a department: rows of {"name", "title", "email", "id"} (id optional). Returns the new ids in order.
    Nobody can sign in yet: each needs an invite link (the plugin makes it). All or nothing is not promised: a row that
    fails stops there and the ones before it stay, named in the error's `done`."""
    import accounts
    mine = scope(actor)
    if mine and did != mine:
        raise _forbidden()
    _dept(_load(), did)
    clean = []
    for r in rows if isinstance(rows, (list, tuple)) else []:
        name = _text((r or {}).get("name"), NAME_MAX)
        if name:
            clean.append({"name": name, "title": _text(r.get("title"), TITLE_MAX),
                          "email": _text(r.get("email"), EMAIL_MAX), "id": r.get("id")})
    if not clean:
        raise DepartmentError("no_name", "Nhập ít nhất một họ tên.", "Type at least one name.")
    if len(clean) > BULK_MAX:
        raise DepartmentError("too_many", f"Mỗi lần thêm tối đa {BULK_MAX} người. Chia danh sách rồi dán tiếp.",
                              f"Add at most {BULK_MAX} people at a time. Split the list and paste again.")
    done = []
    try:
        with _Change() as d:             # one write for the whole list; also keeps two adds from picking the same id
            taken = {a["id"] for a in accounts.listed()} | {accounts._owner_name()} | set(d["people"])
            for r in clean:
                uid = _new_id(r["id"], r["name"], taken)
                try:
                    accounts.create(uid, r["name"])
                except accounts.AccountError as e:
                    if not done:
                        raise _account_error(e) from None
                    break
                taken.add(uid)
                done.append(uid)
                d["people"][uid] = {"dept": did, "role": MEMBER, "title": r["title"], "email": r["email"],
                                    "since": time.time(), "rights": {}}
                _note(d, actor, "person_new", who=uid, dept=did)
    except BaseException:
        for uid in done:                 # the list was not saved: no account is left behind without a department
            try:
                accounts.remove(uid)
            except Exception as e:  # noqa: BLE001
                print(f"[departments] leftover account {uid}: {type(e).__name__}: {e}", file=sys.stderr)
        raise
    _own_tried.difference_update(done)   # a sign-in name used before gets a private brain of its own again
    return done


def make_own_brain(uid) -> dict:
    """The private brain of a person, under the brain of its department."""
    import own_sub_brain
    r = rights_of(uid)
    if not r:
        raise DepartmentError("unknown", "Không có người này.", "No such person.")
    try:
        return own_sub_brain.create(uid, r["brain"])
    except own_sub_brain.OwnSubBrainError as e:
        raise DepartmentError("own_brain", f"Chưa tạo được bộ não riêng ({e}).", f"No private brain was made ({e}).") from None


def give_own_brain(actor, uid) -> None:
    with _Change() as d:
        p = _may_touch(actor, d, uid)
        _note(d, actor, "own_brain", who=uid, dept=p["dept"])
    make_own_brain(uid)


def update_person(actor, uid, name=None, title=None, email=None, rights=None) -> None:
    import accounts
    with _Change() as d:
        p = _may_touch(actor, d, uid)
        if title is not None:
            p["title"] = _text(title, TITLE_MAX)
        if email is not None:
            p["email"] = _text(email, EMAIL_MAX)
        if rights is not None:
            # What is stored may be more than the department has; `_merge` never gives more than the department.
            p["rights"] = clean_rights(rights, full=False)
        _note(d, actor, "person_edit", who=uid, dept=p["dept"])
    if name is not None and _text(name, NAME_MAX):
        try:
            accounts.rename(uid, _text(name, NAME_MAX))
        except accounts.AccountError as e:
            raise _account_error(e) from None


def set_role(actor, uid, role) -> None:
    _owner_only(actor)
    with _Change() as d:
        p = _may_touch(actor, d, uid)
        p["role"] = HEAD if role == HEAD else MEMBER
        if p["role"] == HEAD:            # what the department added stays usable when the head who added it is gone
            import accounts
            for gone in {x["holder"] for k in ("ai", "conns") for x in d[k].values()
                         if x["dept"] == p["dept"] and not accounts.usable(x["holder"])}:
                _pass_on(d, gone, uid)
        _note(d, actor, "role_" + p["role"], who=uid, dept=p["dept"])


def set_locked(actor, uid, locked: bool) -> None:
    import accounts
    with _Change() as d:
        p = _may_touch(actor, d, uid)
        try:
            accounts.set_status(uid, accounts.LOCKED if locked else accounts.ACTIVE)
        except accounts.AccountError as e:
            raise _account_error(e) from None
        _note(d, actor, "locked" if locked else "unlocked", who=uid, dept=p["dept"])


def move_person(actor, uid, did) -> None:
    """To another department, as ordinary staff with that department's rights. The private brain goes along and from now
    on reads the new department's brain, never the old one."""
    import own_sub_brain
    import sub_brain
    _owner_only(actor)
    with _Change() as d:
        p = _may_touch(actor, d, uid)
        dep = _dept(d, did)
        if p["dept"] == did:
            return
        if p["role"] == HEAD:
            _leave_held(d, uid)
        for own in own_sub_brain.find(uid):
            sub_brain.write_parent(own["path"], dep["brain"])
        own_sub_brain.forget()
        old = p["dept"]
        p.update(dept=did, role=MEMBER, rights={})
        _note(d, actor, "moved", who=uid, dept=did, detail=d["departments"].get(old, {}).get("name", ""))


def _receiver(d, uid) -> str:
    """Who gets the work of a person who leaves: an open head of the same department, else the owner ("")."""
    import accounts
    p = d["people"].get(uid) or {}
    for other, o in sorted(d["people"].items()):
        if other != uid and o["dept"] == p.get("dept") and o["role"] == HEAD and accounts.usable(other):
            return other
    return ""


def _leave_held(d, uid) -> None:
    to = _receiver(d, uid)
    if any(x["holder"] == uid and x["dept"] for k in ("ai", "conns") for x in d[k].values()):
        if not to:
            raise DepartmentError("needs_head", "Người này đang giữ AI hoặc kết nối chung của phòng. Chỉ định trưởng phòng khác "
                                  "trước, hoặc gỡ chúng.", "This person holds AI accounts or connections of the department. "
                                  "Name another head first, or remove them.")
        _pass_on(d, uid, to)


def remove_person(actor, uid, hand_over) -> dict:
    """Close the account, hand its reminders, loops, jobs and assistants to the head of department (else the owner), then
    remove it. Its private brain stays on disk, closed to everybody. Its own AI accounts and connections are named in
    `held`, for the caller to sign out. `hand_over(uid, to)` is the core's."""
    import accounts
    with _Change() as d:
        p = _may_touch(actor, d, uid)
        try:
            accounts.set_status(uid, accounts.LOCKED)     # nothing new starts while its work moves
        except accounts.AccountError as e:
            if e.code != "unknown":                       # an account removed elsewhere: only the record is left
                raise _account_error(e) from None
        to = _receiver(d, uid)
        moved = {}
        held = held_by(uid)
        if to:
            _pass_on(d, uid, to)
        if accounts.get(uid):
            got = hand_over(uid, to)
            if got.get("errors"):
                accounts.set_status(uid, accounts.LOCKED)
                raise DepartmentError("hand_over", "Chưa bàn giao hết việc của người này nên chưa xoá. Tài khoản đang khoá, "
                                      "thử lại sau.", "Some of this person's work could not be handed over, so nothing was "
                                      "removed. The account stays locked; try again.")
            moved = {k: len(v) for k, v in (got.get("moved") or {}).items() if v}
            accounts.remove(uid)
        del d["people"][uid]
        _note(d, actor, "person_removed", who=uid, dept=p["dept"], detail=f"-> {to or 'owner'}")
    return {"to": to, "moved": moved, "held": held}


def may_invite(actor, uid) -> None:
    """Refuse unless `actor` may make an invite or reset link for this person; the link itself is the core's."""
    with _Change() as d:
        p = _may_touch(actor, d, uid)
        _note(d, actor, "invite", who=uid, dept=p["dept"])


# ---- what the screen shows ---------------------------------------------------------------------------------------------

def _connections() -> list:
    try:
        import mcp_store
        return [{"id": str(c.get("id")), "name": str(c.get("name") or c.get("label") or c.get("id")),
                 "connector": str(c.get("connector_id") or ""), "enabled": bool(c.get("enabled"))}
                for c in mcp_store.list_connections(everyone=True) if c.get("id")]
    except Exception as e:  # noqa: BLE001
        print(f"[departments] connections: {type(e).__name__}: {e}", file=sys.stderr)
        return []


def _held_view(d, kind, keep, names) -> list:
    return [{"id": i, "holder": x["holder"], "dept": x["dept"], "level": x["level"], **names(i)}
            for i, x in d[kind].items() if keep(x)]


def snapshot(actor) -> dict:
    """The page's data for the owner or a head of department. A head gets its own department and nothing about any other;
    the owner gets names, rights and counts of everyone, never what a brain or a chat holds."""
    import accounts
    mine = scope(actor)
    d = _load()
    acc = {a["id"]: a for a in accounts.listed()}
    turns = turns_today()
    owns = _own_brains()
    people = []
    for uid, p in d["people"].items():
        if mine and p["dept"] != mine:
            continue
        a = acc.get(uid)
        people.append({"id": uid, "name": (a or {}).get("name") or uid, "dept": p["dept"], "role": p["role"],
                       "title": p["title"], "email": p["email"], "rights": p["rights"],
                       "status": "gone" if not a else "locked" if a["status"] != accounts.ACTIVE
                       else "new" if not a["has_password"] else "active",
                       "own_brain": uid in owns, "turns": turns["people"].get(uid, 0),
                       "me": uid == actor.user_id})
    conns = _connections()
    held = d["conns"]
    depts = []
    for did, dep in d["departments"].items():
        if mine and did != mine:
            continue
        depts.append({"id": did, "name": dep["name"], "brain": dep["brain"], "pool_day": dep["pool_day"], "up": dep["up"],
                      "rights": dep["rights"], "turns": turns["depts"].get(did, 0),
                      "ai": sum(1 for x in d["ai"].values() if x["dept"] == did),
                      "conns": [{"id": c["id"], "name": c["name"], "level": held[c["id"]]["level"]}
                                for c in conns if held.get(c["id"], {}).get("dept") == did]})
    school = [c for c in conns if c["id"] not in held]
    out = {"ok": True, "view": "head" if mine else "owner", "owner": not mine, "broken": _broken,
           "departments": sorted(depts, key=lambda x: x["name"].casefold()),
           "people": sorted(people, key=lambda x: (x["role"] != HEAD, x["name"].casefold()))}
    if mine:
        r = d["departments"][mine]["rights"]
        out["connections"] = [c for c in school if c["id"] in r["connections"]]
        out["pages"] = [p for p in channel_pages() if p["id"] in r["pages"]]
        out["agent_items"] = agent_catalog([d["departments"][mine]["brain"], *d["common"]])
        out["models"] = [m for m in model_catalog() if "*" in r["models"] or any(
            x.split("|", 1)[0] == m["id"] for x in r["models"])]
        out["connectors"] = [c for c in connector_catalog() if _may_connect(r["add_conn"], c["id"])]
        out["log"] = [x for x in d["log"] if x.get("dept") == mine][-60:][::-1]
    else:
        from config import auth_enabled
        out.update(connections=school, brains=free_brains(), common=d["common"], log=d["log"][-100:][::-1],
                   pages=channel_pages(), agent_items=agent_catalog(d["common"]), models=model_catalog(),
                   connectors=connector_catalog(), school=d["school"],
                   ready=bool(auth_enabled()), strays=sorted(set(acc) - set(d["people"])))
    return out


def model_catalog() -> list:
    """The connected cards of the Models page with their models: [{"id", "name", "models"}]. No key, no account."""
    try:
        import ai_accounts
        import config
        import main
        with ai_accounts.acting_as(""):
            return [{"id": p["id"], "name": p["label"], "models": [str(x) for x in p["models"]][:200]}
                    for p in main._providers_view(config.read_settings()) if p["configured"] and p.get("cli_found") is not False]
    except Exception as e:  # noqa: BLE001
        print(f"[departments] models: {type(e).__name__}: {e}", file=sys.stderr)
        return []


def channel_pages() -> list:
    try:
        import channel_holder
        return [{"id": x["id"], "name": x["name"] or x["id"], "channel": x["channel"]} for x in channel_holder.names()]
    except Exception as e:  # noqa: BLE001
        print(f"[departments] pages: {type(e).__name__}: {e}", file=sys.stderr)
        return []


def connector_catalog() -> list:
    """Every connector a person could be let to add: [{"id", "name", "open"}]; `open` ones come with "*"."""
    try:
        import mcp_catalog
        return [{"id": i, "name": str(c.get("name") or i), "open": open_connector(i)} for i, c in sorted(mcp_catalog.load().items())
                if not c.get("replaced_by") and c.get("status") != "soon" and (c.get("auth") or {}).get("type") in ("oauth", "apikey")]
    except Exception as e:  # noqa: BLE001
        print(f"[departments] connectors: {type(e).__name__}: {e}", file=sys.stderr)
        return []


def agent_catalog(folders) -> list:
    """The assistants and workflows of some brains: [{"id": "brain|agent|slug", "name", "what", "brain"}]."""
    import account_agents
    import brain_label
    out = []
    for name in dict.fromkeys(folders):
        root = _brains_dir() / name
        if not name or not root.is_dir():
            continue
        for what in account_agents.FOLDERS:
            for slug, path, _src in account_agents._files(root, what):
                meta = account_agents._read_meta(path)
                out.append({"id": f"{name}|{what}|{slug}", "what": what, "brain": brain_label.display(root),
                            "name": str(meta.get("name") or slug)[:80]})
    return out


def mine(actor) -> dict:
    """The part of the page every person has: its limits, its AI, its connections, its model."""
    import accounts
    import ai_accounts
    import user_prefs
    uid = actor.user_id if isinstance(actor, identity.Principal) else ""
    r = rights_of(uid) if uid and uid != identity.OWNER_ID else None
    if not r or not accounts.usable(uid):
        raise _forbidden()
    d = _load()
    label = {f"{a['provider']}|{a['account']}": a for a in ai_accounts.listing()}
    conns = {c["id"]: c for c in _connections()}
    cards = _ai_cards(uid, r)
    rows = r["models"] if r["school_ai"] else []

    def models():
        for m in model_catalog_for(uid):
            if m["id"] in cards:
                yield m
            else:
                got = [x for x in m["models"] if _covers(rows, f"{m['id']}|{x}")]
                if got or _covers(rows, m["id"]):
                    yield {**m, "models": got}
    ours = lambda x: x["dept"] == r["dept"] if x["dept"] else x["holder"] == uid  # noqa: E731
    return {"ok": True, "view": "me", "head": r["head"], "dept": d["departments"][r["dept"]]["name"],
            "turns": turns_today()["people"].get(uid, 0), "turns_day": r["turns_day"], "usd_day": r["usd_day"],
            "up": d["departments"][r["dept"]]["up"], "add_ai": r["add_ai"], "school_ai": r["school_ai"],
            "models": list(models()), "main_model": user_prefs.get(uid).get("main_model") or {},
            "ai": _held_view(d, "ai", ours, lambda i: {"card": i.split("|", 1)[0], "name": (label.get(i) or {}).get("label") or "",
                                                       "on": bool((label.get(i) or {}).get("signed_in"))}),
            "conns": _held_view(d, "conns", ours, lambda i: {"name": conns.get(i, {}).get("name") or i,
                                                             "on": conns.get(i, {}).get("enabled", False)}),
            "given": [{"name": c["name"], "level": r["connections"][i]} for i, c in conns.items()
                      if i in r["connections"] and i not in d["conns"]],
            "pages": [{"name": p["name"], "level": r["pages"][p["id"]]} for p in channel_pages() if p["id"] in r["pages"]],
            "add_conn": bool(r["add_conn"])}


def model_catalog_for(uid) -> list:
    """`model_catalog` as this person sees it: with the cards only its own or its department's accounts sign in."""
    try:
        import ai_accounts
        import config
        import main
        with ai_accounts.acting_as(uid):
            return [{"id": p["id"], "name": p["label"], "models": [str(x) for x in p["models"]][:200]}
                    for p in main._providers_view(config.read_settings()) if p["configured"] and p.get("cli_found") is not False]
    except Exception as e:  # noqa: BLE001
        print(f"[departments] models of {uid}: {type(e).__name__}: {e}", file=sys.stderr)
        return []


def _own_brains() -> set:
    """Account ids that hold a private brain, from one pass over the brain folders."""
    import own_sub_brain
    out = set()
    try:
        for p in _brains_dir().iterdir():
            if not p.name.startswith(".") and p.is_dir():
                uid = own_sub_brain.owner_of(p)
                if uid:
                    out.add(uid)
    except OSError:
        pass
    return out


def usage(actor, days, usage_for) -> dict:
    """{person id: {"turns", "cost_usd", "last_used"}} for the people `actor` may see. `usage_for` is the core's."""
    mine = scope(actor)
    ids = [uid for uid, p in _load()["people"].items() if not mine or p["dept"] == mine]
    got = usage_for(ids, max(1, min(_int(days, 90), 90))) if ids else {"accounts": {}}
    return {"ok": True, "people": {uid: {"turns": (x.get("total") or {}).get("turns", 0),
                                         "cost_usd": round(float((x.get("total") or {}).get("cost_usd") or 0), 4),
                                         "last_used": x.get("last_used")}
                                   for uid, x in got["accounts"].items()},
            "brains": {did: brain_activity(dep["brain"]) for did, dep in _load()["departments"].items() if not mine or did == mine}}


def brain_activity(name) -> dict:
    """How alive a brain is, from file dates alone: {"notes", "changed" (in 7 days), "last"}. Opens no file."""
    root, week = _brains_dir() / str(name or ""), time.time() - 7 * 86400
    notes = changed = 0
    last = 0.0
    if name:
        for folder, dirs, files in os.walk(root):
            dirs[:] = [x for x in dirs if not x.startswith(".") and x != "node_modules"]
            for f in files:
                if f.endswith(".md"):
                    notes += 1
                    try:
                        at = os.stat(os.path.join(folder, f)).st_mtime
                    except OSError:
                        continue
                    changed += at >= week
                    last = max(last, at)
            if notes > 20000:
                break
    return {"notes": notes, "changed": changed, "last": round(last)}


def adopt(actor, uid, did) -> None:
    """Put an account that exists but belongs to no department (made before, or by another tool) into one."""
    import accounts
    _owner_only(actor)
    with _Change() as d:
        _dept(d, did)
        if uid in d["people"] or not accounts.get(uid):
            raise DepartmentError("unknown", "Không có người này.", "No such person.")
        d["people"][uid] = {"dept": did, "role": MEMBER, "title": "", "email": "", "since": time.time(), "rights": {}}
        _note(d, actor, "person_new", who=uid, dept=did)
