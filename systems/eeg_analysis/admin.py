"""Account administration and one-time local administrator setup."""
from __future__ import annotations

import argparse
import hashlib
import json
import secrets
import sqlite3
import time
import uuid
from contextlib import closing

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from typing import Annotated, Literal

from . import server as storage
from . import purchases


USER_FIELDS = ("id, username, role, plan, plan_expires_at, permission_id, status, "
               "starts_at, expires_at, created_at, last_login_at, revision")


def ensure_audit_table(db):
    # Called within the schema migration, so do not commit here.
    db.execute("""CREATE TABLE IF NOT EXISTS admin_audit (
        id INTEGER PRIMARY KEY, actor_id INTEGER, target_id INTEGER NOT NULL,
        actor TEXT NOT NULL, target TEXT NOT NULL, action TEXT NOT NULL,
        reason TEXT NOT NULL, created_at REAL NOT NULL, request_id TEXT NOT NULL,
        result TEXT NOT NULL, before_json TEXT NOT NULL, after_json TEXT NOT NULL
    )""")


def _user(db, uid):
    row = db.execute(f"SELECT {USER_FIELDS} FROM users WHERE id=?", (uid,)).fetchone()
    if row is None or row["status"] == "deleted":
        raise HTTPException(404, "用户不存在")
    return row


def _account_view(db, row):
    # Keep manual fields for edits, while showing live subscription entitlements.
    current = purchases.apply_purchase(db, dict(row))
    plan_id = storage.effective_plan(current)
    return {**dict(row), "effective_plan": plan_id,
            "account_state": storage.account_state(row), "role_name": storage.role_name(db, current),
            "purchase": current.get("purchase"), "permissions": storage.user_permissions(db, current, plan_id=plan_id)}


def _audit(db, actor, target_id, name, action, reason, before, after):
    db.execute("""INSERT INTO admin_audit
        (actor_id, target_id, actor, target, action, reason, created_at, request_id,
         result, before_json, after_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'success', ?, ?)""",
        (actor["id"] if actor else None, target_id, actor["username"] if actor else "服务器控制台",
         name, action, reason, time.time(), uuid.uuid4().hex,
         json.dumps(before), json.dumps(after)))


def _record(db, actor, target, action, reason, *, password_reset=False):
    def snapshot(row):
        return {k: row[k] for k in ("username", "role", "plan", "plan_expires_at", "permission_id",
                                    "status", "starts_at", "expires_at", "revision")}

    updated = target if action == "delete-user" else _user(db, target["id"])
    before = {} if action == "create-user" else snapshot(target)
    after = {} if action == "delete-user" else snapshot(updated)
    if password_reset:
        after["password_reset"] = True
    _audit(db, actor, target["id"], updated["username"], action, reason, before, after)
    if action == "delete-user":
        return {"id": target["id"], "status": "deleted"}
    return _account_view(db, updated)


class Operation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]


class Change(Operation):
    revision: int = Field(ge=0)


class Plan(Operation):
    plan: str = Field(min_length=1, max_length=64)
    plan_expires_at: float | None = Field(allow_inf_nan=False, gt=0, lt=253402300800)

    def validate_plan(self, db):
        if not db.execute("SELECT 1 FROM software_plans WHERE id=?", (self.plan,)).fetchone():
            raise HTTPException(409, "软件版本等级不存在，请刷新后重新选择")
        expires = self.plan_expires_at
        if expires is not None and (self.plan == "basic" or expires <= time.time()):
            raise HTTPException(422, "默认版本请选长期有效，其他版本到期时间必须晚于当前时间")


class ChangePlan(Plan, Change):
    pass


Password = Annotated[str, StringConstraints(min_length=8, max_length=256)]


class UserFields(Plan):
    username: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=128)]
    permission_id: int | None = Field(gt=0, le=2**63-1)
    starts_at: float | None = Field(default=None, allow_inf_nan=False, ge=0, lt=253402300800)
    expires_at: float | None = Field(default=None, allow_inf_nan=False, gt=0, lt=253402300800)


class CreateUser(UserFields):
    password: Password


class EditUser(UserFields, Change):
    password: Password | None = None


class CreatePermission(Operation):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
    grants: list[str] = Field(max_length=len(storage.PERMISSION_LABELS))


class EditPermission(CreatePermission, Change):
    pass


class ChangeStatus(Change):
    status: Literal["active", "disabled"]


def _credentials(password):
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 180000)
    return salt, digest.hex()


def _validate_user(db, body, target=None):
    # Allow retaining an already expired plan when changing unrelated details.
    if not target or (target["plan"], target["plan_expires_at"]) != (body.plan, body.plan_expires_at):
        body.validate_plan(db)
    if body.permission_id is None:
        body.permission_id = storage.default_role_id(db)
    if not db.execute("SELECT 1 FROM permission_groups WHERE id=?", (body.permission_id,)).fetchone():
        raise HTTPException(409, "业务角色不存在，请刷新后重新选择")
    # Clients predating account validity must not clear a time restriction on edit.
    if target:
        for field in ("starts_at", "expires_at"):
            if field not in body.model_fields_set:
                setattr(body, field, target[field])
    if body.starts_at is not None and body.expires_at is not None and body.starts_at >= body.expires_at:
        raise HTTPException(422, "账号截止时间必须晚于生效时间")
    row = db.execute("SELECT id FROM users WHERE username=?", (body.username,)).fetchone()
    if row and (not target or row["id"] != target["id"]):
        raise HTTPException(409, "用户名已被占用")


def _change(request, user_id, action, body):
    actor = request.state.account
    credentials = _credentials(body.password) if isinstance(body, EditUser) and body.password else None
    with closing(storage.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        target = _user(db, user_id)
        if target["id"] == actor["id"] or target["role"] != "user":
            raise HTTPException(403, "只能管理普通用户")
        if target["revision"] != body.revision:
            raise HTTPException(409, "账号信息已变更，请刷新后重试")
        if action == "plan":
            body.validate_plan(db)
            db.execute("UPDATE users SET plan=?, plan_expires_at=?, revision=revision+1 WHERE id=?",
                       (body.plan, body.plan_expires_at, user_id))
        elif action == "edit-user":
            _validate_user(db, body, target)
            window_changed = (target["starts_at"], target["expires_at"]) != (body.starts_at, body.expires_at)
            invalidate = bool(credentials) or body.username != target["username"] or window_changed
            if credentials:
                db.execute("UPDATE users SET salt=?, password_hash=? WHERE id=?", (*credentials, user_id))
            db.execute("""UPDATE users SET username=?, plan=?, plan_expires_at=?, permission_id=?,
                       starts_at=?, expires_at=?, session_version=session_version+?, revision=revision+1 WHERE id=?""",
                       (body.username, body.plan, body.plan_expires_at, body.permission_id,
                        body.starts_at, body.expires_at, int(invalidate), user_id))
        elif action == "delete-user":
            db.execute("""UPDATE users SET status='deleted', permission_id=NULL, salt='', password_hash='',
                       session_version=session_version+1, revision=revision+1 WHERE id=?""", (user_id,))
        elif action == "status":
            if target["status"] == body.status:
                raise HTTPException(409, "账号已处于该状态")
            db.execute("""UPDATE users SET status=?, session_version=session_version+1,
                       revision=revision+1 WHERE id=?""", (body.status, user_id))
        elif action == "revoke-sessions":
            db.execute("""UPDATE users SET session_version=session_version+1,
                       revision=revision+1 WHERE id=?""", (user_id,))
        return _record(db, actor, target, action, body.reason, password_reset=bool(credentials))


GROUP_SELECT = """SELECT id, name, grants, revision, builtin, builtin_key,
    (SELECT count(*) FROM users WHERE permission_id=permission_groups.id) AS user_count
    FROM permission_groups"""


def _group(row):
    return {**dict(row), "builtin": bool(row["builtin"]), "grants": json.loads(row["grants"])}


def _change_group(request, group_id, action, body):
    if isinstance(body, CreatePermission):
        try:
            storage.validate_grants(body.grants)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
    with closing(storage.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        before = {}
        if group_id is not None:
            existing = db.execute(GROUP_SELECT + " WHERE id=?", (group_id,)).fetchone()
            if not existing:
                raise HTTPException(404, "业务角色不存在")
            before = _group(existing)
            if before["builtin"]:
                raise HTTPException(403, "内置业务角色不可修改或删除")
            if before["revision"] != body.revision:
                raise HTTPException(409, "业务角色已变更，请刷新后重试")
        if action == "delete-permission":
            if purchases.group_in_use(db, group_id):
                raise HTTPException(409, "该业务角色仍关联上架套餐或未结束的购买记录")
            if before["user_count"]:
                raise HTTPException(409, "业务角色仍有用户使用，请先调整这些用户的角色")
            db.execute("DELETE FROM permission_groups WHERE id=?", (group_id,))
            after = {}
        else:
            values = (body.name, json.dumps(body.grants))
            try:
                if group_id is None:
                    group_id = db.execute("INSERT INTO permission_groups(name,grants) VALUES (?,?)", values).lastrowid
                else:
                    db.execute("UPDATE permission_groups SET name=?, grants=?, revision=revision+1 WHERE id=?",
                               (*values, group_id))
            except sqlite3.IntegrityError as exc:
                raise HTTPException(409, "业务角色名称已被占用") from exc
            after = _group(db.execute(GROUP_SELECT + " WHERE id=?", (group_id,)).fetchone())
        _audit(db, request.state.account, group_id, (after or before)["name"], action, body.reason, before, after)
        return after or {"id": group_id}


PLAN_SELECT = """SELECT id, name, grants, revision, builtin,
    (SELECT count(*) FROM users WHERE plan=software_plans.id) AS user_count,
    (SELECT count(*) FROM packages WHERE plan=software_plans.id) AS package_count,
    (SELECT count(*) FROM purchase_orders WHERE plan=software_plans.id) AS order_count
    FROM software_plans"""


def _plan_grants(grants):
    # Include all prerequisite pages even for callers outside the admin UI.
    expanded = list(grants)
    for code in expanded:
        for parent in storage.PERMISSION_DEPENDENCIES.get(code, []):
            if parent not in expanded:
                expanded.append(parent)
    try:
        storage.validate_grants(expanded)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return [key for key in storage.PERMISSION_LABELS if key in expanded]


def _change_plan(request, plan_id, action, body):
    with closing(storage.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        before = {}
        if plan_id is not None:
            existing = db.execute(PLAN_SELECT + " WHERE id=?", (plan_id,)).fetchone()
            if not existing:
                raise HTTPException(404, "软件版本等级不存在")
            before = _group(existing)
            if before["revision"] != body.revision:
                raise HTTPException(409, "软件版本等级已变更，请刷新后重试")
        if action == "delete-plan":
            if before["builtin"]:
                raise HTTPException(403, "内置软件版本等级不可删除")
            if before["user_count"] or before["package_count"] or before["order_count"]:
                raise HTTPException(409, "该版本仍关联账号、套餐或购买记录，无法删除")
            db.execute("DELETE FROM software_plans WHERE id=?", (plan_id,))
            after = {}
        else:
            grants = json.dumps(_plan_grants(body.grants))
            try:
                if plan_id is None:
                    plan_id = "plan_" + uuid.uuid4().hex
                    db.execute("INSERT INTO software_plans(id,name,grants) VALUES(?,?,?)",
                               (plan_id, body.name, grants))
                else:
                    db.execute("UPDATE software_plans SET name=?, grants=?, revision=revision+1 WHERE id=?",
                               (body.name, grants, plan_id))
            except sqlite3.IntegrityError as exc:
                raise HTTPException(409, "软件版本等级名称已被占用") from exc
            after = _group(db.execute(PLAN_SELECT + " WHERE id=?", (plan_id,)).fetchone())
        _audit(db, request.state.account, plan_id, (after or before)["name"], action, body.reason, before, after)
        return after or {"id": plan_id}


def _page(db, source, where, params, page, page_size, fields, convert):
    clause = f"FROM {source} WHERE {where}"
    db.execute("BEGIN")
    total = db.execute(f"SELECT count(*) {clause}", params).fetchone()[0]
    rows = db.execute(f"SELECT {fields} {clause} ORDER BY id DESC LIMIT ? OFFSET ?",
                      (*params, page_size, (page-1)*page_size))
    return {"items": [convert(row) for row in rows], "total": total}


def register_admin(app, current_user):
    def authorize(request: Request, response: Response):
        current_user(request)
        if request.state.account["role"] != "admin":
            raise HTTPException(403, "需要管理员权限")
        if request.method in {"PATCH", "POST", "DELETE"}:
            origin = request.headers.get("origin")
            if not origin or origin.lower() != f"{request.url.scheme}://{request.url.netloc}".lower():
                raise HTTPException(403, "请从本站管理后台提交修改")
        response.headers["Cache-Control"] = "private, no-store"

    router = APIRouter(prefix="/api/admin", dependencies=[Depends(authorize)])
    purchases.register_routes(router)

    @router.get("/users")
    def users(q: str = Query("", max_length=128), plan: str = "", status: str = "",
              permission_id: int | None = Query(None, ge=0, le=2**63-1),
              page: int = Query(1, ge=1, le=10**9), page_size: int = Query(15, ge=1, le=100)):
        query = q.strip()
        where = ["status!='deleted'", "(instr(lower(username), lower(?)) > 0 OR CAST(id AS TEXT)=?)"]
        params = [query, query]
        now = time.time()
        active = """FROM purchase_orders o WHERE o.user_id=users.id AND o.refunded_at IS NULL
                    AND o.starts_at<=? AND o.expires_at>? LIMIT 1"""
        current_group = f"COALESCE((SELECT o.permission_id {active}),users.permission_id)"
        if permission_id == 0:
            where.append(current_group + " IS NULL")
            params.extend([now, now])
        elif permission_id is not None:
            where.append(current_group + "=?")
            params.extend([now, now, permission_id])
        if plan:
            where.append(f"""COALESCE((SELECT o.plan {active}),
                          CASE WHEN plan_expires_at IS NULL OR plan_expires_at>?
                          THEN plan ELSE 'basic' END)=?""")
            params.extend([now, now, now, plan])
        if status:
            if status not in ("active", "disabled", "pending", "expired"):
                raise HTTPException(422, "未知账号状态")
            where.append("""(CASE WHEN status!='active' THEN status WHEN starts_at>? THEN 'pending'
                          WHEN expires_at<=? THEN 'expired' ELSE 'active' END)=?""")
            params.extend([now, now, status])
        with closing(storage.connect()) as db:
            if plan and not db.execute("SELECT 1 FROM software_plans WHERE id=?", (plan,)).fetchone():
                raise HTTPException(422, "软件版本等级无效")
            return _page(db, "users", " AND ".join(where), params, page, page_size, USER_FIELDS,
                         lambda row: _account_view(db, row))

    @router.get("/users/{user_id}")
    def detail(user_id: int):
        with closing(storage.connect()) as db:
            db.execute("BEGIN")
            row = _user(db, user_id)
            user = _account_view(db, row)
        return user

    @router.post("/users", status_code=201)
    def create_user(request: Request, body: CreateUser):
        credentials = _credentials(body.password)
        with closing(storage.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            _validate_user(db, body)
            uid = db.execute("""INSERT INTO users
                (username,salt,password_hash,created_at,plan,plan_expires_at,permission_id,starts_at,expires_at)
                VALUES (?,?,?,?,?,?,?,?,?)""",
                (body.username, *credentials, time.time(), body.plan, body.plan_expires_at, body.permission_id,
                 body.starts_at, body.expires_at)).lastrowid
            return _record(db, request.state.account, _user(db, uid), "create-user", body.reason)

    @router.patch("/users/{user_id}")
    def edit_user(request: Request, user_id: int, body: EditUser):
        return _change(request, user_id, "edit-user", body)

    @router.delete("/users/{user_id}")
    def delete_user(request: Request, user_id: int, body: Change):
        return _change(request, user_id, "delete-user", body)

    @router.get("/roles")
    @router.get("/permissions")
    def permissions():
        with closing(storage.connect()) as db:
            return {"catalog": storage.PERMISSION_LABELS, "dependencies": storage.PERMISSION_DEPENDENCIES,
                    "items": [{**_group(row), "linked_package": purchases.group_in_use(db, row["id"])}
                              for row in db.execute(GROUP_SELECT + " ORDER BY id DESC")]}

    @router.post("/roles", status_code=201)
    @router.post("/permissions", status_code=201)
    def create_permission(request: Request, body: CreatePermission):
        return _change_group(request, None, "create-permission", body)

    @router.patch("/roles/{group_id}")
    @router.patch("/permissions/{group_id}")
    def edit_permission(request: Request, group_id: int, body: EditPermission):
        return _change_group(request, group_id, "edit-permission", body)

    @router.delete("/roles/{group_id}")
    @router.delete("/permissions/{group_id}")
    def delete_permission(request: Request, group_id: int, body: Change):
        return _change_group(request, group_id, "delete-permission", body)

    @router.patch("/users/{user_id}/plan")
    def plan(request: Request, user_id: int, body: ChangePlan):
        return _change(request, user_id, "plan", body)

    @router.patch("/users/{user_id}/status")
    def status(request: Request, user_id: int, body: ChangeStatus):
        return _change(request, user_id, "status", body)

    @router.post("/users/{user_id}/revoke-sessions")
    def revoke(request: Request, user_id: int, body: Change):
        return _change(request, user_id, "revoke-sessions", body)

    @router.get("/plans")
    def plans():
        with closing(storage.connect()) as db:
            return [_group(row) for row in db.execute(PLAN_SELECT + " ORDER BY builtin DESC, rowid")]

    @router.post("/plans", status_code=201)
    def create_plan(request: Request, body: CreatePermission):
        return _change_plan(request, None, "create-plan", body)

    @router.patch("/plans/{plan_id}")
    def edit_plan(request: Request, plan_id: str, body: EditPermission):
        return _change_plan(request, plan_id, "edit-plan", body)

    @router.delete("/plans/{plan_id}")
    def delete_plan(request: Request, plan_id: str, body: Change):
        return _change_plan(request, plan_id, "delete-plan", body)

    @router.get("/audit")
    def audit(q: str = Query("", max_length=128), page: int = Query(1, ge=1, le=10**9),
              page_size: int = Query(15, ge=1, le=100)):
        def convert(row):
            item = dict(row)
            for key in ("before", "after"):
                item[key] = json.loads(item.pop(key + "_json"))
            return item

        where = """instr(lower(actor), lower(?)) > 0 OR instr(lower(target), lower(?)) > 0
                   OR instr(lower(action), lower(?)) > 0 OR instr(lower(reason), lower(?)) > 0"""
        with closing(storage.connect()) as db:
            return _page(db, "admin_audit", where, [q.strip()]*4, page, page_size,
                         "id,actor,target,action,reason,created_at,before_json,after_json,result,request_id", convert)

    app.include_router(router)


def bootstrap(user_id):
    with closing(storage.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT 1 FROM users WHERE role='admin'").fetchone():
            raise SystemExit("已有管理员，无法再次初始化")
        target = db.execute(f"SELECT {USER_FIELDS} FROM users WHERE id=?", (user_id,)).fetchone()
        if not target or storage.account_state(target) != "active" or target["role"] != "user":
            raise SystemExit("请指定已启用的普通用户编号")
        db.execute("""UPDATE users SET role='admin', starts_at=NULL, expires_at=NULL, session_version=session_version+1,
                   revision=revision+1 WHERE id=?""", (user_id,))
        _record(db, None, target, "bootstrap", "初始化首位管理员")
    print(f"已将用户 #{user_id} 设为管理员，请重新登录。")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="初始化首位 EEG LAB 管理员")
    parser.add_argument("command", choices=["bootstrap"])
    parser.add_argument("user_id", type=int)
    args = parser.parse_args()
    bootstrap(args.user_id)
