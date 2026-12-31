"""Experiment-design tests use hypothetical parameters, no participant data."""
import pytest

from eeg_analysis.template_design import validate_design, copy_design


@pytest.fixture
def design():
    return dict(name="模拟运动", type="mi", repeats=30,
                stages=[dict(id="cue",name="提示",seconds=1),
                        dict(id="move",name="运动",seconds=4)],
                conditions=[dict(id="left",name="左手",planned=30)],
                roles=[dict(id="cue",name="提示",stage_id="cue",condition_id="left",code="11"),
                       dict(id="start",name="运动开始",stage_id="move",condition_id="left",count=True,code="21")],
                targets=[dict(id="erp",name="电位",method="erp",role_id="start",
                              condition_ids=["left"],epoch=[-.2,.8],baseline=[-.2,0]),
                         dict(id="spectrum",name="全程",method="psd",scope="continuous")])


def test_reference_stability_and_independent_copy(design):
    design["stages"].reverse()
    result=validate_design(design)
    assert result["roles"][1]["stage_id"]==result["stages"][0]["id"]
    assert "baseline" not in result["targets"][1]
    clone=copy_design(result)
    validate_design(clone)
    assert clone["roles"][1]["stage_id"]==clone["stages"][0]["id"]!="move"
    assert clone["roles"][0]["condition_id"]==clone["conditions"][0]["id"]!="left"
    assert clone["targets"][0]["role_id"]==clone["roles"][1]["id"]!="start"
    assert design["targets"][0]["role_id"]=="start"


@pytest.mark.parametrize("group,index,key,value",[
    ("stages",0,"seconds",None),("stages",0,"seconds",0),
    ("roles",0,"stage_id","missing"),("roles",0,"count",True),
    ("targets",0,"baseline",[-2,-1]),("targets",0,"condition_ids",[]),
    ("targets",0,"epoch",[1,0]),("targets",0,"role_id","absent"),
    ("targets",1,"baseline",[-1,0]),("targets",1,"overlap",1)])
def test_draft_can_be_corrected_but_cannot_publish(design,group,index,key,value):
    design[group][index][key]=value
    validate_design(design,draft=True)
    with pytest.raises(ValueError):
        validate_design(design)


@pytest.mark.parametrize("field,value",[("file_id",1),("subject","S007"),("schema_version",2),
                                         ("repeats",True),("repeats",1.5)])
def test_no_implicit_conversions_or_record_fields(design,field,value):
    with pytest.raises(ValueError):
        validate_design(dict(design,**{field:value}),draft=True)


def test_multi_target_power_comparison(design):
    params=dict(role_id="start",condition_ids=["left"],epoch=[-2,4],baseline=[-1,0],
                side="left",action="握拳",band=[8,13],power="db")
    design["targets"] += [dict(id=k,method=k,name=k,**params) for k in ["mi","me"]]
    design["targets"].append(dict(id="delta",name="差值",method="compare",left_id="mi",right_id="me"))
    cloned=copy_design(validate_design(design))
    assert validate_design(cloned)["targets"][-1]["right_id"]==cloned["targets"][-2]["id"]
    design["targets"][-2]["power"]="percent"
    with pytest.raises(ValueError,match="功率单位"):
        validate_design(design)
