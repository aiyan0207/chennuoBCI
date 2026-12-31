"""Reusable experiment design schema. All durations are seconds, bands Hz.

Design-time validation has no recording, sample grid, signal or event stream.
Actual channel availability, Nyquist and trial usability belong to the binding.
"""
from collections import Counter
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError


Id = Annotated[str, Field(min_length=1, max_length=96, pattern=r"^[a-zA-Z0-9_-]+$")]
Text = Annotated[str, Field(max_length=120)]
Side = Literal["left", "right", "both", "other", ""]
Window = Annotated[list[float | None], Field(max_length=2)]
Channels = Annotated[list[Text], Field(max_length=512)]


class _Fields(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", allow_inf_nan=False,
                              str_strip_whitespace=True)


class _Entity(_Fields):
    id: Id
    name: Text = ""


class _Stage(_Entity):
    seconds: float | None = None
    kind: Literal["prepare","cue","action","rest","custom"] = "custom"


class _Condition(_Entity):
    planned: int | None = None
    minimum: int | None = None
    channels: Channels = []
    side: Side | None = None
    action: Text | None = None


class _Role(_Entity):
    stage_id: Text | None = None
    condition_id: Text | None = None
    code: Text | None = None
    anchor: Literal["start","end"] = "start"
    kind: Literal["point","interval"] = "point"
    required: bool = True
    count: bool = False
    expected_seconds: float | None = None
    tolerance_seconds: float | None = None
    pair_id: Text | None = None
    direction: Literal["before","after","trial_id"] | None = None
    pair_window: Window | None = None


class _Target(_Entity):
    method: Literal["erp","psd","bandpower","erd","mi","me","compare"]
    condition_ids: list[Text] = Field(default_factory=list, max_length=128)
    role_id: Text | None = None
    role_ids: list[Text] = Field(default_factory=list, max_length=128)
    channels: Channels = []
    epoch: Window | None = None
    baseline: Window | None = None
    band: Window | None = None
    window_seconds: float | None = None
    overlap: float | None = None
    power: Literal["absolute","relative","percent","db"] | None = None
    scope: Literal["continuous","condition","manual"] | None = None
    side: Side | None = None
    action: Text | None = None
    output: Literal["hilbert","morlet","both"] | None = None
    left_id: Text | None = None
    right_id: Text | None = None
    reject_uv: float | None = None
    peak_window: Window | None = None
    polarity: Literal["positive","negative"] | None = None


class _Design(_Fields):
    schema_version: int = 1
    name: Text = ""
    type: Literal["rest","mi","me","erp","oddball","ssvep","vep","aep","emotion",
                  "nback","go_nogo","stroop","sleep","custom"] = "custom"
    description: str = Field(default="",max_length=2000)
    stimulus: Text = ""
    population: Text = ""
    repeats: int | None = None
    stages: list[_Stage] = Field(default_factory=list,max_length=128)
    conditions: list[_Condition] = Field(default_factory=list,max_length=128)
    roles: list[_Role] = Field(default_factory=list,max_length=512)
    targets: list[_Target] = Field(default_factory=list,max_length=128)


def _require(test, message):
    if not test:
        raise ValueError(message)


def _window(value, label):
    _require(value and len(value)==2 and None not in value and value[0]<value[1],
             label + "需填写两个有限数值，起点小于终点")


def _unique(values, label):
    keys = [v.casefold() for v in values]
    _require(all(keys) and len(keys)==len(set(keys)),label+"不能为空或重复")


def _validate_target(t, roles, conditions, targets):
    label = "目标「"+t.name+"」"
    _unique(t.channels,label+"通道")
    _require(len(set(t.condition_ids))==len(t.condition_ids) and set(t.condition_ids)<=conditions,
             label+"引用了已删除或重复的条件")
    if t.band is not None or t.method in ("bandpower","mi","me","erd"):
        _window(t.band,label+"频带（Hz）")
        _require(t.band[0]>0,label+"频带下限应大于 0 Hz")
    if t.window_seconds is not None:
        _require(t.window_seconds>0,label+"谱窗时长必须为正数")
    if t.overlap is not None:
        _require(0<=t.overlap<1,label+"重叠比例须在 0 至 1 之间且小于 1")
    if t.reject_uv is not None:
        _require(t.reject_uv>0,label+"拒绝阈值必须为正数")
    if t.method=="compare":
        _require(t.left_id!=t.right_id and t.left_id in targets and t.right_id in targets,
                 label+"须指定两个不同的有效目标")
        a,b = targets[t.left_id],targets[t.right_id]
        _require(a.method!="compare" and (a.method==b.method or {a.method,b.method}=={"mi","me"}),
                 label+"比较方法不兼容")
        if {a.method,b.method}=={"mi","me"}:
            _require(a.side==b.side and a.action==b.action,label+"运动想象与执行需要同侧同动作")
        _require(a.power==b.power and a.band==b.band,label+"两侧功率单位与频带须一致")
        _require(not (t.role_id or t.role_ids or t.epoch or t.baseline),label+"比较应引用两侧目标各自的窗口")
        return
    _require(not (t.left_id or t.right_id),label+"包含无效的比较引用")
    if t.method in ("psd","bandpower"):
        _require(t.baseline is None,label+"频谱不能使用事件基线")
        _require(t.power in (None,"absolute","relative"),label+"请选择绝对或相对功率")
        if t.scope!="condition":
            _require(not (t.condition_ids or t.role_id or t.role_ids) and t.epoch is None,
                     label+"全程或手工区间不应指定事件锚点")
            return
    refs = t.role_ids or [t.role_id]
    _require(not (t.role_ids and t.role_id) and len(refs)==len(t.condition_ids)
             and all(r in roles and roles[r].condition_id==c for r,c in zip(refs,t.condition_ids)),
             label+"请为每个条件指定一个对应的零点角色")
    if t.method in ("psd","bandpower") and t.epoch is None:
        _require(all(roles[r].kind=="interval" or roles[r].pair_id for r in refs),
                 label+"需要区间角色、配对或固定窗口")
        return
    _window(t.epoch,label+"分析窗（秒）")
    if t.method in ("psd","bandpower"):
        return
    _window(t.baseline,label+"基线（秒）")
    if t.method=="erp":
        _require(t.epoch[0]<=t.baseline[0] and t.baseline[1]<=t.epoch[1],label+"电位基线须在分段内")
        if t.peak_window is not None or t.polarity:
            _window(t.peak_window,label+"峰值搜索窗")
            _require(t.polarity and t.channels and t.epoch[0]<=t.peak_window[0] and t.peak_window[1]<=t.epoch[1],
                     label+"峰值需指定通道、极性及分段内的搜索窗")
    else:
        _require(t.power in (None,"percent","db"),label+"功率变化请选择百分比或 dB")
        if t.method in ("mi","me"):
            _require(t.side and t.action,label+"需指定动作及侧别")


def _check_publish(d):
    _require(d.name,"请填写范式名称")
    _require(d.repeats is not None and 1<=d.repeats<=1000000,"重复次数须为 1 至 1000000 的整数")
    _require(d.stages and d.targets,"至少需要一个阶段和一个分析目标")
    for i,s in enumerate(d.stages,1):
        _require(s.name and s.seconds is not None and 0<s.seconds<=86400,
                 f"第 {i} 阶段需要名称和大于 0、不超过 86400 秒的时长")
    stages = {s.id for s in d.stages}
    conditions = {c.id for c in d.conditions}
    roles = {r.id:r for r in d.roles}
    targets = {t.id:t for t in d.targets}
    _unique([c.name for c in d.conditions],"条件名称")
    for c in d.conditions:
        if c.minimum is not None and c.planned is not None:
            _require(c.minimum<=c.planned,"最低有效数不能超过条件计划试次数")
        _unique(c.channels,"条件「"+c.name+"」通道")
        _require(all(n is None or 0<n<=2**53-1 for n in (c.planned,c.minimum)),
                 "条件「"+c.name+"」计划数和最低有效数应留空或为正整数")
    anchors = Counter(r.condition_id for r in d.roles if r.count)
    for r in d.roles:
        label = "角色「"+r.name+"」"
        _require(r.name and r.condition_id in conditions and r.stage_id in stages,label+"请核对名称、条件和阶段")
        _require(anchors[r.condition_id]==1,label+"所在条件需要且只能有一个计数角色")
        _require(r.expected_seconds is None or r.expected_seconds>0,label+"预期时长必须为正数")
        _require(r.tolerance_seconds is None or r.tolerance_seconds>=0,label+"容差不可为负")
        if r.pair_id or r.direction or r.pair_window is not None:
            _require(r.pair_id in roles and r.pair_id!=r.id and roles[r.pair_id].condition_id==r.condition_id
                     and r.direction,label+"请核实配对角色与方向")
            if r.direction!="trial_id" or r.pair_window is not None:
                _window(r.pair_window,label+"配对窗")
    for t in d.targets:
        _require(t.name,"请填写分析目标名称")
        _validate_target(t,roles,conditions,targets)


def validate_design(config, draft=False):
    """Reject unknown fields even on drafts. Incomplete references are editable."""
    try:
        design = _Design.model_validate(config)
    except ValidationError as error:
        issue = error.errors(include_input=False)[0]
        field = ".".join(str(part) for part in issue["loc"]) or "范式"
        message = "模板含未授权字段，请移除实测或个人数据" if issue["type"]=="extra_forbidden" else "格式、单位或取值无效"
        raise ValueError(f"{field} {message}") from None
    _require(design.schema_version==1,"未知设计版本，仅可查看")
    for group in (design.stages,design.conditions,design.roles,design.targets):
        _require(len(group)==len({item.id for item in group}),"对象标识重复，请重新复制或创建")
    if not draft:
        _check_publish(design)
    clean = design.model_dump(exclude_unset=True)
    for key in ("name","type","schema_version","stages","conditions","roles","targets"):
        clean.setdefault(key,getattr(design,key))
    return clean


def copy_design(design):
    """Clone a private design and rewrite all references using fresh IDs."""
    result = validate_design(design,draft=True)
    groups = ("stages","conditions","roles","targets")
    ids = {key:{obj["id"]:uuid4().hex for obj in result[key]} for key in groups}
    for key in groups:
        for obj in result[key]:
            obj["id"] = ids[key][obj["id"]]
            for field,group in (("stage_id","stages"),("condition_id","conditions"),
                                ("role_id","roles"),("pair_id","roles"),
                                ("left_id","targets"),("right_id","targets")):
                if obj.get(field):
                    obj[field] = ids[group].get(obj[field])
            for field,group in (("role_ids","roles"),("condition_ids","conditions")):
                if field in obj:
                    obj[field] = [ids[group].get(ref,"") for ref in obj[field]]
    return result
