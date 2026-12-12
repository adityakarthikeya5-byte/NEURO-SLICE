"""Run separate QNX kernel priority and synthetic stress experiments."""
import argparse
from pathlib import Path
import subprocess
import sys
import uuid
from run_qnx_host import ROOT, runner

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target")
    parser.add_argument("--results", type=Path, default=Path("target_results"))
    args=parser.parse_args()
    out=args.results.resolve()
    ev=out/"evidence"
    out.joinpath("native").mkdir()
    out.joinpath("stress").mkdir()
    run=runner(args.target,out)
    tag="/tmp/neuro_aux_"+uuid.uuid4().hex[:10]
    failures=[]
    try:
        logfile=ev/"native_priority.txt"
        result=run([f"upload qnx/bin/native_priority-x86_64 {tag}_native",
                    f"run {tag}_native.csv",
                    f"download {tag}_native.csv {(out/'native/native_priority.csv').relative_to(ROOT).as_posix()}"],logfile)
        print(result,flush=True)
        if result.count("expected ordering verified") != 2:
            raise ValueError("Native preemption proof did not match both expected orders")
    except (ValueError, RuntimeError) as exc:
        failures.append(str(exc))
        print(failures[-1],flush=True)
    for mode in ("model","live"):
        name=out/"stress"/f"stress_{mode}"
        paths=[f"download {tag}_{mode}_{suffix}.csv {name.relative_to(ROOT).as_posix()}_{suffix}.csv"
               for suffix in ("summary","jobs","dispatch")]
        try:
            result=run([f"upload stress/ecu_stress-x86_64 {tag}_stress",
                        f"run {mode} all {tag}_{mode}", *paths],ev/f"stress_{mode}.txt")
            print(result,flush=True)
            with (out/"stress"/f"stress_{mode}_verified.json").open("w",encoding="utf-8") as stream:
                subprocess.run([sys.executable,"-B","stress/verify_stress.py",str(name),"--mode",mode],
                               cwd=ROOT,stdout=stream,check=True)
        except (ValueError,RuntimeError,subprocess.CalledProcessError) as exc:
            failures.append(str(exc))
            print(failures[-1],flush=True)
    if failures:
        raise SystemExit(1)

if __name__=="__main__":
    main()
