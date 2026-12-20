"""Command line entry point for the research EEG MVP."""
import argparse, json
from pathlib import Path
from .core import load_csv, quality_report, filter_recording, psd, bandpower
def main():
    p=argparse.ArgumentParser(description="EEG research analysis MVP (not for clinical diagnosis)")
    p.add_argument("csv"); p.add_argument("--sampling-rate",type=float,required=True)
    p.add_argument("--units",required=True); p.add_argument("--channel"); p.add_argument("--out",default="analysis-report.json")
    a=p.parse_args(); rec=load_csv(a.csv,sampling_rate=a.sampling_rate,units=a.units)
    report={"metadata":rec.metadata(),"quality":quality_report(rec)}
    if a.channel:
        filtered=filter_recording(rec); spec=psd(filtered,channel=a.channel)
        report.update({"spectrum":spec,"bandpower":bandpower(spec),"processing_provenance":filtered.provenance})
    Path(a.out).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    print(f"报告已写入 {a.out}")
if __name__=="__main__": main()
