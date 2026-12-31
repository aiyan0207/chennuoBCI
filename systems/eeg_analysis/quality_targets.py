"""Target eligibility uses actual samples and confirmed event indices, never screen pixels."""
from collections import Counter
from bisect import bisect_left,bisect_right

NAMES = {"erp":"事件相关电位 ERP","psd":"连续功率谱密度","bandpower":"频带功率","clean":"仅连续清理"}
ORDER = ["ready","process","review","blocked"]


def assess(method,meta,events,plan,params,evidence,timing,tolerance_ms,minimum,pair=None,plan_check=None):
    fs = meta["sampling_rate_hz"]
    ny = fs/2
    hp,lp,notch = (params[k] for k in ("highpass","lowpass","notch"))
    issues = []
    details = {}

    def issue(status,field,text):
        issues.append((ORDER.index(status),field,text))

    if not evidence["units_confirmed"] or evidence["finite"]<1:
        issue("blocked","record","需确认电压单位和缺失样本")
    if len(evidence["flat_channels"])==len(meta["channels"]) or meta["samples"]<=27:
        issue("blocked","record","全通道平直或样本过短")
    if evidence["truncated"]:
        issue("review","record","平直区间清单截断，请复核后再运行")
    if evidence["score_visible"] is False:
        issue("process","record","科研规则尚未校准，请确认适用性")
    if evidence["coverage_percent"]<100:
        issue("process","record","部分指标不可评，需确认限制")
    if evidence["warnings"]:
        issue("process","record","请核对原始记录提示")
    if any(m["status"]=="review" for m in evidence["metrics"]):
        issue("process","record","存在待复核信号线索，不自动剔除通道")
    if not hp and not lp:
        issue("blocked","lowpass","当前预处理至少需要一种高通或低通滤波")
    for key,x in params.items():
        if x>=ny:
            issue("blocked",key,f"截止频率须低于 {ny:g} Hz")
    if lp and hp>=lp:
        issue("blocked","highpass","高通须低于低通")
    if method in ("psd","bandpower") and meta["duration_seconds"]<2:
        issue("blocked","record","有效记录不足一个 2 秒谱窗")
    if method=="bandpower":
        if evidence["lower"]>1 or evidence["upper"]<30:
            issue("blocked","record","原始带宽不足以覆盖 1–30 Hz")
        if hp>1 or (lp and lp<30) or 0<notch<=30:
            issue("blocked","highpass" if hp>1 else "notch" if 0<notch<=30 else "lowpass",
                  "滤波设置会截断 1–30 Hz 标准频带")
    if plan_check is None:
        plan_check=check_plan(method,meta,events,plan,evidence,timing,tolerance_ms,minimum,pair)
    issues.extend(plan_check[0])
    details.update(plan_check[1])
    issues = sorted(set(issues),reverse=True)
    return dict(id=method,label=NAMES[method],status=ORDER[issues[0][0]] if issues else "ready",
                field=issues[0][1] if issues else "",reasons=[i[2] for i in issues],**details)


def check_plan(method,meta,events,plan,evidence,timing,tolerance_ms,minimum,pair):
    fs=meta["sampling_rate_hz"]
    issues=set()
    details={}
    def issue(status,field,text):
        issues.add((ORDER.index(status),field,text))

    if method=="erp" or (plan and plan["config"]["goal"]=="continuous"):
        if not plan or plan["config"]["goal"] not in (("erp",) if method=="erp" else ("continuous",)):
            issue("blocked","events","请选择已确认的 ERP 方案并核对事件")
        else:
            config = plan["config"]
            bad = set(config.get("channels",[]))-(set(meta["channels"])-set(evidence["flat_channels"]))
            if bad:
                issue("blocked","plan","关键通道缺失或全程平直 "+ "、".join(sorted(bad)))
            assessment = plan["assessment"]
            if plan["stale"] or assessment["status"] in ("blocked","review"):
                issue("blocked" if plan["stale"] else assessment["status"],"plan",
                      "版本变更或方案未通过核对 "+ " · ".join(assessment["reasons"][:3]))
            elif assessment["status"]=="process":
                issue("process","plan","请核对方案提示 "+ " · ".join(assessment["reasons"][:2]))
            if method=="erp":
                if tolerance_ms is not None:
                    if not timing["trusted"]:
                        issue("review","events","缺少可信同步证据，无法判断容差")
                    elif timing["residual_ms"]>tolerance_ms+1e-8:
                        issue("blocked","events",f'同步残差 {timing["residual_ms"]:g} ms 超过 {tolerance_ms:g} ms')
                elif timing["external"]:
                    issue("process","events","外部事件未设置同步容差，请核对偏移")
                mapping = {k:v for k,v in config["mapping"].items() if v}
                counts = Counter(dict.fromkeys(mapping.values(),0))
                usable = counts.copy()
                lo,hi = [round(x*fs) for x in config["epoch"]]
                intervals = [(r["start_sample"],r["end_sample_exclusive"]) for r in evidence["flat_intervals"]
                             if r["channel"] in config["channels"]]
                seen = set()
                paired = set()
                candidates = sorted(e["sample_index"] for e in events if pair and e["label"]==pair.code)
                if pair and pair.code in mapping:
                    issue("blocked","events","配对编码不能与锁定编码相同")
                for e in events:
                    group = mapping.get(e["label"])
                    if not group:
                        continue
                    pos = e["sample_index"]
                    if pos in seen:
                        issue("review","events","同一样点存在多个锁定标记，请先确认试次归属")
                        continue
                    seen.add(pos)
                    counts[group]+=1
                    if pair:
                        left=bisect_left(candidates,pos+pair.start*fs)
                        right=bisect_right(candidates,pos+pair.end*fs)
                        if right-left!=1 or left in paired:
                            issue("review","events","缺少配对标记、重复使用或同窗多匹配，请核对试次归属")
                            continue
                        paired.add(left)
                    if 0<=pos+lo and pos+hi<meta["samples"] and not any(a<=pos+hi and b>pos+lo for a,b in intervals):
                        usable[group]+=1
                if pair:
                    details["pairs"]=len(paired)
                for name,req in plan.get("requirements",{}).items():
                    if usable[name]<(req.get("minimum") or 1):
                        issue("blocked","events",name+" 预计可用试次数低于范式下限")
                    if set(req["channels"]) & set(evidence["flat_channels"]):
                        issue("blocked","plan",name+" 所需通道存在全程平直")
                details.update(counts=dict(counts),estimated=dict(usable),markers=len(events))
                if not usable or min(usable.values())<(minimum or 1):
                    issue("blocked","events","存在条件缺少完整试次或低于所设最低数")
                elif counts!=usable:
                    issue("process","events","部分试次越界或与关键通道平直区间重叠")
    return sorted(issues),details


def recommend(methods,params,evidence,fs):
    result = []
    def add(field,value,limits,basis,risk,affected):
        result.append(dict(field=field,value=value,range=limits,basis=basis,risk=risk,targets=affected))
    ny = fs/2
    if "bandpower" in methods and evidence["lower"]<=1 and evidence["upper"]>=30 and ny>30:
        if params["highpass"]>1:
            add("highpass",.5,"0 至 1 Hz","标准频带从 1 Hz 开始","低频功率受抑制",methods)
        if 0<params["lowpass"]<30 or params["lowpass"]>=ny:
            add("lowpass",min(45,(30+ny)/2),f"30 至小于 {ny:g} Hz","需覆盖 Beta 上界 30 Hz","频带被截断或超过采样上限",methods)
    hz = evidence["line_hz"]
    if hz and (params["lowpass"] or ny)>hz>params["highpass"] and params["notch"]!=hz:
        add("notch",hz,f"{hz} Hz 或关闭","跨导中位峰比邻频高至少 10 dB","可能残留窄带干扰，需排除同频实验刺激",methods)
    return result

