"""Administrator-confirmed purchases. All times are UTC Unix seconds."""
from __future__ import annotations

import sqlite3
import time
from contextlib import closing
from typing import Annotated

from fastapi import HTTPException, Path, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from . import server as storage


def ensure_tables(db):
    # The caller owns the migration transaction.
    db.execute("""CREATE TABLE IF NOT EXISTS packages (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE,
        plan TEXT NOT NULL REFERENCES software_plans(id), permission_id INTEGER NOT NULL,
        days INTEGER NOT NULL CHECK(days BETWEEN 1 AND 3650),
        active INTEGER NOT NULL DEFAULT 1, revision INTEGER NOT NULL DEFAULT 0
    )""")
    db.execute("""CREATE TABLE IF NOT EXISTS purchase_orders (
        id INTEGER PRIMARY KEY, order_no TEXT NOT NULL UNIQUE,
        user_id INTEGER NOT NULL REFERENCES users(id), package_id INTEGER NOT NULL REFERENCES packages(id),
        package_name TEXT NOT NULL, plan TEXT NOT NULL REFERENCES software_plans(id),
        permission_id INTEGER NOT NULL, role_name TEXT NOT NULL,
        paid_at REAL NOT NULL, starts_at REAL NOT NULL, expires_at REAL NOT NULL, refunded_at REAL,
        CHECK(paid_at <= starts_at AND starts_at < expires_at)
    )""")
    db.execute("""CREATE INDEX IF NOT EXISTS purchase_user_range
                  ON purchase_orders(user_id,refunded_at,expires_at,starts_at)""")
    db.execute("""CREATE INDEX IF NOT EXISTS purchase_group_range
                  ON purchase_orders(permission_id,refunded_at,expires_at)""")
    db.execute("CREATE INDEX IF NOT EXISTS packages_plan ON packages(plan)")
    db.execute("CREATE INDEX IF NOT EXISTS purchase_orders_plan ON purchase_orders(plan)")


def migrate_package_plans(db):
    # Rebuild both sides of the order -> package FK without disabling constraints.
    ensure_tables(db)
    if any(row[2] == "software_plans" for row in db.execute("PRAGMA foreign_key_list(packages)")):
        return
    db.execute("ALTER TABLE purchase_orders RENAME TO purchase_orders_v4")
    db.execute("ALTER TABLE packages RENAME TO packages_v4")
    db.execute("DROP INDEX IF EXISTS purchase_user_range")
    db.execute("DROP INDEX IF EXISTS purchase_group_range")
    db.execute("DROP INDEX IF EXISTS packages_plan")
    db.execute("DROP INDEX IF EXISTS purchase_orders_plan")
    ensure_tables(db)
    for table, columns in (
        ("packages", "id,name,plan,permission_id,days,active,revision"),
        ("purchase_orders", "id,order_no,user_id,package_id,package_name,plan,permission_id,"
                            "role_name,paid_at,starts_at,expires_at,refunded_at"),
    ):
        db.execute(f"INSERT INTO {table} ({columns}) SELECT {columns} FROM {table}_v4")
    db.execute("DROP TABLE purchase_orders_v4")
    db.execute("DROP TABLE packages_v4")


def group_in_use(db, gid):
    return bool(db.execute("""SELECT 1 FROM packages WHERE permission_id=? AND active=1
        UNION ALL SELECT 1 FROM purchase_orders
        WHERE permission_id=? AND refunded_at IS NULL AND expires_at>? LIMIT 1""",
        (gid, gid, time.time())).fetchone())


def apply_purchase(db, row):
    if row["role"] != "user":
        return row
    now = time.time()
    active = db.execute("""SELECT o.order_no,o.package_name,o.plan,o.permission_id,g.name AS role_name,
        o.starts_at,o.expires_at FROM purchase_orders o
        LEFT JOIN permission_groups g ON g.id=o.permission_id
        WHERE o.user_id=? AND o.refunded_at IS NULL AND o.starts_at<=? AND o.expires_at>?
        ORDER BY o.starts_at DESC LIMIT 1""", (row["id"], now, now)).fetchone()
    if not active:
        return row
    return {**row, "plan": active["plan"], "plan_expires_at": active["expires_at"],
            "permission_id": active["permission_id"],
            "purchase": {k: active[k] for k in ("order_no", "package_name", "role_name", "starts_at", "expires_at")}}


Identifier = Annotated[int, Field(gt=0, le=2**63-1)]
RouteId = Annotated[int, Path(gt=0, le=2**63-1)]


class Operation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    reason: str = Field(min_length=1, max_length=300)


class NewPackage(Operation):
    name: str = Field(min_length=1, max_length=64)
    plan: str = Field(min_length=1, max_length=64)
    permission_id: Identifier
    days: int = Field(ge=1, le=3650)


class PackageStatus(Operation):
    revision: int = Field(ge=0)
    active: bool


class PaidOrder(Operation):
    order_no: Annotated[str, StringConstraints(min_length=1, max_length=128, pattern=r"^[^\s\p{Cc}]+$")]
    user_id: Identifier
    package_id: Identifier
    paid_at: float = Field(gt=0, allow_inf_nan=False)


PACKAGE_SELECT = """SELECT p.*,g.name AS role_name FROM packages p
                   LEFT JOIN permission_groups g ON g.id=p.permission_id"""
ORDER_SELECT = """SELECT o.*,u.username FROM purchase_orders o JOIN users u ON u.id=o.user_id"""


def _package(row):
    if not row:
        raise HTTPException(404, "套餐不存在")
    return {**dict(row), "active": bool(row["active"])}


def _order(row, now):
    if not row:
        raise HTTPException(404, "订单不存在")
    if row["refunded_at"] is not None:
        status = "refunded"
    elif row["expires_at"] <= now:
        status = "expired"
    elif row["starts_at"] > now:
        status = "scheduled"
    else:
        status = "active"
    return {**dict(row), "status": status}


def _audit_change(db, request, action, reason, before, after):
    from .admin import _audit
    if "user_id" in after:
        target, name = after["user_id"], after["username"]
        db.execute("UPDATE users SET revision=revision+1 WHERE id=?", (target,))
    else:
        target, name = after["id"], after["name"]
    _audit(db, request.state.account, target, name, action, reason, before, after)


def _confirm(db, request, body):
    now = time.time()
    old = db.execute(ORDER_SELECT+" WHERE o.order_no=?", (body.order_no,)).fetchone()
    if old:
        if any(old[key] != getattr(body, key) for key in ("user_id", "package_id", "paid_at")):
            raise HTTPException(409, "订单号已存在且付款信息不一致，请核对原订单")
        return {**_order(old, now), "duplicate": True}
    if body.paid_at > now:
        raise HTTPException(422, "付款时间不能晚于当前时间")
    user = db.execute("SELECT role,status,starts_at,expires_at FROM users WHERE id=?", (body.user_id,)).fetchone()
    if not user or user["role"] != "user" or storage.account_state(user) != "active":
        raise HTTPException(409, "只能为已启用的普通用户开通套餐")
    package = _package(db.execute(PACKAGE_SELECT+" WHERE p.id=?", (body.package_id,)).fetchone())
    if not package["active"] or not package["role_name"]:
        raise HTTPException(409, "套餐已下架或关联权限组不存在")
    latest, tail = db.execute("""SELECT max(paid_at),max(CASE WHEN refunded_at IS NULL THEN expires_at END)
        FROM purchase_orders WHERE user_id=?""", (body.user_id,)).fetchone()
    if latest is not None and body.paid_at < latest:
        raise HTTPException(409, "付款时间早于该用户最近一笔订单，请按付款时间顺序核对录入")
    start = max(body.paid_at, tail or 0)
    end = start + package["days"] * 86400
    if end >= 253402300800:
        raise HTTPException(422, "累计有效期超出支持范围")
    oid = db.execute("""INSERT INTO purchase_orders
        (order_no,user_id,package_id,package_name,plan,permission_id,role_name,paid_at,starts_at,expires_at)
        VALUES (?,?,?,?,?,?,?,?,?,?)""", (body.order_no, body.user_id, body.package_id, package["name"],
        package["plan"], package["permission_id"], package["role_name"], body.paid_at, start, end)).lastrowid
    after = _order(db.execute(ORDER_SELECT+" WHERE o.id=?", (oid,)).fetchone(), now)
    _audit_change(db, request, "create-order", body.reason, {}, after)
    return {**after, "duplicate": False}


def register_routes(router):
    @router.get("/packages")
    def packages():
        with closing(storage.connect()) as db:
            return {"items": [_package(row) for row in db.execute(PACKAGE_SELECT+" ORDER BY p.id DESC")]}

    @router.post("/packages", status_code=201)
    def create_package(request: Request, body: NewPackage):
        with closing(storage.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if not db.execute("SELECT 1 FROM software_plans WHERE id=?", (body.plan,)).fetchone():
                raise HTTPException(422, "软件版本等级不存在，请刷新后重新选择")
            if not db.execute("SELECT 1 FROM permission_groups WHERE id=?", (body.permission_id,)).fetchone():
                raise HTTPException(409, "权限组不存在，请刷新后重新选择")
            try:
                pid = db.execute("INSERT INTO packages(name,plan,permission_id,days) VALUES (?,?,?,?)",
                                 (body.name, body.plan, body.permission_id, body.days)).lastrowid
            except sqlite3.IntegrityError as exc:
                raise HTTPException(409, "套餐名称已存在") from exc
            after = _package(db.execute(PACKAGE_SELECT+" WHERE p.id=?", (pid,)).fetchone())
            _audit_change(db, request, "create-package", body.reason, {}, after)
            return after

    @router.patch("/packages/{id}")
    def change_package(request: Request, id: RouteId, body: PackageStatus):
        with closing(storage.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            before = _package(db.execute(PACKAGE_SELECT+" WHERE p.id=?", (id,)).fetchone())
            if before["revision"] != body.revision or before["active"] == body.active:
                raise HTTPException(409, "套餐状态已变更，请刷新后重试")
            if body.active and not before["role_name"]:
                raise HTTPException(409, "关联权限组已删除，请创建新套餐")
            db.execute("UPDATE packages SET active=?, revision=revision+1 WHERE id=?", (body.active, id))
            after = _package(db.execute(PACKAGE_SELECT+" WHERE p.id=?", (id,)).fetchone())
            _audit_change(db, request, "set-package-active", body.reason, before, after)
            return after

    @router.get("/orders")
    def orders(q: str = Query("", max_length=128), page: int = Query(1, ge=1, le=10**9)):
        where = """ WHERE instr(lower(o.order_no),lower(?)) OR instr(lower(u.username),lower(?))
                      OR instr(lower(o.package_name),lower(?)) OR CAST(o.user_id AS TEXT)=?"""
        args = (q.strip(),) * 4
        with closing(storage.connect()) as db:
            db.execute("BEGIN")
            now = time.time()
            total = db.execute("SELECT count(*) FROM ("+ORDER_SELECT+where+")", args).fetchone()[0]
            rows = db.execute(ORDER_SELECT+where+" ORDER BY o.id DESC LIMIT 15 OFFSET ?", (*args, (page-1)*15))
            return {"items": [_order(row, now) for row in rows], "total": total}

    @router.post("/orders", status_code=201)
    def confirm(request: Request, response: Response, body: PaidOrder):
        with closing(storage.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            result = _confirm(db, request, body)
            if result["duplicate"]:
                response.status_code = 200
            return result

    @router.post("/orders/{id}/refund")
    def refund(request: Request, id: RouteId, body: Operation):
        with closing(storage.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            now = time.time()
            before = _order(db.execute(ORDER_SELECT+" WHERE o.id=?", (id,)).fetchone(), now)
            if before["refunded_at"] is not None:
                return before
            db.execute("UPDATE purchase_orders SET refunded_at=? WHERE id=?", (now, id))
            after = _order(db.execute(ORDER_SELECT+" WHERE o.id=?", (id,)).fetchone(), now)
            _audit_change(db, request, "refund-order", body.reason, before, after)
            return after
