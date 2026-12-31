"""Install the independent experiment library without rewriting recording plans."""
from fastapi import HTTPException


def modules():
    from . import template_library, template_binding, template_recognition
    return template_library, template_binding, template_recognition


def register(app, current_user, routes):
    def actor(request):
        if request.method not in ("GET", "HEAD"):
            origin = request.headers.get("origin")
            if ((origin and origin != f"{request.url.scheme}://{request.url.netloc}")
                    or request.headers.get("sec-fetch-site") == "cross-site"):
                raise HTTPException(403,"请从本站提交范式修改")
        return current_user(request)

    for module in modules():
        for path, permission in module.ROUTES.items():
            if path in routes and routes[path] != {permission}:
                raise RuntimeError(f"范式接口权限重复 {path}")
            routes[path] = {permission}
        module.register(app, actor)


def migrate(db):
    from .server import PARADIGM_LABELS, PERMISSION_DEPENDENCIES
    db.executemany("INSERT INTO system_permissions(code,name,module,kind) VALUES(?,?,'实验范式','api')",
                   PARADIGM_LABELS.items())
    for module in modules():
        module.migrate(db)
        for path, permission in module.ROUTES.items():
            if permission not in PARADIGM_LABELS:
                raise ValueError("范式权限未注册")
            endpoint = db.execute("INSERT INTO api_endpoints(method,path) VALUES(?,?)",
                                  path.split(" ",1)).lastrowid
            db.execute("INSERT INTO permission_endpoints VALUES(?,?)", (permission,endpoint))
    # Preserve explicit restrictions on custom and administrator-edited plans.
    for plan, in db.execute("""SELECT id FROM software_plans
            WHERE builtin=1 AND revision=0 AND id IN ('basic','pro')""").fetchall():
        grants = {row[0] for row in db.execute(
            "SELECT permission_code FROM plan_permissions WHERE plan_id=?", (plan,))}
        if "event.manage" not in grants:
            continue
        for code in PARADIGM_LABELS:
            if code == "paradigm.share" and plan != "pro":
                continue
            if grants.issuperset(PERMISSION_DEPENDENCIES.get(code, ())):
                db.execute("INSERT INTO plan_permissions VALUES(?,?)", (plan,code))
                grants.add(code)
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("范式库升级时发现无效引用")
    db.execute("PRAGMA user_version=14")
