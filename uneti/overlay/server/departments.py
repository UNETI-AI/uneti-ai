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
- Bộ não riêng của một người là của người đó và chủ máy (own_sub_brain.py), trưởng phòng không đọc được.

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
from pathlib import Path

import identity
import localefmt

HEAD, MEMBER = "head", "member"
SLUG = "phong-ban"                       # the plugin that serves the screen
PAGE = f"/ext/{SLUG}"
HEAD_PATHS = frozenset((PAGE, PAGE + "/", PAGE + "/data", PAGE + "/do", PAGE + "/usage"))
KINDS = ["background", "share", "spend", "agent"]     # the declared kinds this provider answers, by name

BACKGROUND = ("", "reminder", "loop")
AGENTS = ("", "use", "edit")
LEVELS = ("", "readonly", "safe", "full")
CHANNELS = ("telegram", "zalo")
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
    "pick_model": False,     # may pick another connected model than the install's
    "background": "",        # own reminders / loops
    "share": False,          # share a chat by link, export
    "agents": "use",         # assistants and workflows of the department's brain
    "channels": [],          # chat through the owner's Telegram / Zalo bot
    "connections": {},       # {connection id: level}
}
PERSON_RIGHTS = tuple(k for k in DEFAULT_RIGHTS if k != "own_brain")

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
    return Path(config.STATE_DIR)


def path() -> Path:
    return _state_dir() / ".departments.json"


def usage_path() -> Path:
    return _state_dir() / ".departments-usage.json"


def _empty() -> dict:
    return {"version": 1, "departments": {}, "people": {}, "common": [], "log": []}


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
    raw = raw if isinstance(raw, dict) else {}
    out = {}
    for k, default in DEFAULT_RIGHTS.items():
        if raw.get(k) is None:
            if full:
                out[k] = json.loads(json.dumps(default))
            continue
        if not full and k == "own_brain":
            continue
        v = raw[k]
        if k in ("write", "own_brain", "pick_model", "share"):
            out[k] = v is True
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


def _merge(dept: dict, own: dict, head: bool) -> dict:
    out = json.loads(json.dumps(dept))
    if head:
        out["write"] = True
        return out
    for k, v in own.items():
        if k in ("write", "pick_model", "share"):
            out[k] = out[k] and v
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
    out = _merge(dep["rights"], p["rights"], p["role"] == HEAD)
    out.update(brain=dep["brain"], dept=p["dept"], head=p["role"] == HEAD)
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
        return kind == "route" and r["head"] and q.get("path") in HEAD_PATHS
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
        return r["pick_model"]
    if kind == "background":
        want = q.get("level")
        return want in BACKGROUND[1:] and BACKGROUND.index(want) <= BACKGROUND.index(r["background"])
    if kind == "share":
        return r["share"]
    if kind == "spend":
        return r["usd_day"] or True
    if kind == "agent":
        action = q.get("action")
        if action == "use":
            return r["agents"] in ("use", "edit") and (q.get("brain") == r["brain"] or q.get("brain") in _load()["common"])
        return action in ("edit", "delete") and r["agents"] == "edit" and q.get("brain") == r["brain"]
    return False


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
                    "common": p.name in d["common"]})
    return out


def _check_brain(folder, d, keep="") -> str:
    folder = str(folder or "")
    row = next((b for b in free_brains() if b["folder"] == folder), None)
    if not row:
        raise DepartmentError("bad_brain", "Bộ não này không dùng được cho phòng. Chọn bộ não khác hoặc tạo mới.",
                              "This brain cannot be used for a department. Pick another one or make a new one.")
    if any(dep["brain"] == folder for did, dep in d["departments"].items() if did != keep):
        raise DepartmentError("brain_taken", "Bộ não này đang thuộc phòng khác.", "Another department uses this brain.")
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
        d["departments"][did] = {"name": name, "brain": _check_brain(brain, d), "created": time.time(),
                                 "pool_day": _int(pool_day, MAX_TURNS), "rights": clean_rights(rights or {}, full=True)}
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


def delete_department(actor, did) -> None:
    """Only an empty department. Its brain stays on disk, the owner's again."""
    _owner_only(actor)
    with _Change() as d:
        dep = _dept(d, did)
        n = sum(1 for p in d["people"].values() if p["dept"] == did)
        if n:
            raise DepartmentError("not_empty", f"Phòng còn {n} người. Chuyển hoặc xoá hết người trước.",
                                  f"The department still has {n} people. Move or remove them first.")
        del d["departments"][did]
        _note(d, actor, "department_delete", dept=did, detail=dep["name"])


def set_common(actor, folders) -> None:
    """Brains everyone in any department may read (school rules, templates). Nobody but the owner writes there."""
    _owner_only(actor)
    with _Change() as d:
        want = []
        for f in folders if isinstance(folders, (list, tuple)) else []:
            if f in d["common"] and f not in want:
                want.append(f)
            elif f not in want:
                d2 = {**d, "common": []}
                want.append(_check_brain(f, d2))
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


def remove_person(actor, uid, hand_over) -> dict:
    """Close the account, hand its reminders, loops, jobs and assistants to the head of department (else the owner), then
    remove it. Its private brain stays on disk, readable by the owner only. `hand_over(uid, to)` is the core's."""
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
    return {"to": to, "moved": moved}


def may_invite(actor, uid) -> None:
    """Refuse unless `actor` may make an invite or reset link for this person; the link itself is the core's."""
    with _Change() as d:
        p = _may_touch(actor, d, uid)
        _note(d, actor, "invite", who=uid, dept=p["dept"])


# ---- what the screen shows ---------------------------------------------------------------------------------------------

def _connections() -> list:
    try:
        import mcp_store
        return [{"id": str(c.get("id")), "name": str(c.get("name") or c.get("label") or c.get("id"))}
                for c in mcp_store.list_connections() if c.get("id")]
    except Exception as e:  # noqa: BLE001
        print(f"[departments] connections: {type(e).__name__}: {e}", file=sys.stderr)
        return []


def snapshot(actor) -> dict:
    """The page's data. A head of department gets its own department and nothing about any other."""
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
    depts = []
    for did, dep in d["departments"].items():
        if mine and did != mine:
            continue
        depts.append({"id": did, "name": dep["name"], "brain": dep["brain"], "pool_day": dep["pool_day"],
                      "rights": dep["rights"], "turns": turns["depts"].get(did, 0)})
    out = {"ok": True, "owner": not mine, "broken": _broken, "departments": sorted(depts, key=lambda x: x["name"].casefold()),
           "people": sorted(people, key=lambda x: (x["role"] != HEAD, x["name"].casefold()))}
    if mine:
        have = d["departments"][mine]["rights"]["connections"]
        out["connections"] = [c for c in conns if c["id"] in have]
        out["log"] = [x for x in d["log"] if x.get("dept") == mine][-60:][::-1]
    else:
        from config import auth_enabled
        out.update(connections=conns, brains=free_brains(), common=d["common"], log=d["log"][-100:][::-1],
                   ready=bool(auth_enabled()), strays=sorted(set(acc) - set(d["people"])))
    return out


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
                                   for uid, x in got["accounts"].items()}}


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
