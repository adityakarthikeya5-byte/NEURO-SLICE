"""Deploy and replay the supplied network workload on a QNX SDP target via GDB."""
import argparse
import csv
from datetime import datetime
from pathlib import Path
import os
import subprocess
import uuid

ROOT = Path(__file__).resolve().parents[1]

def runner(host, output):
    sdk = Path(os.environ.get("QNX_BASE", Path.home() / "qnx800"))
    env = dict(os.environ, QNX_HOST=(sdk/"host/win64/x86_64").as_posix(),
               QNX_TARGET=(sdk/"target/qnx").as_posix(),
               QNX_CONFIGURATION=(Path.home()/".qnx").as_posix(),
               QNX_CONFIGURATION_EXCLUSIVE=(Path.home()/".qnx").as_posix())
    bin_dir = Path(env["QNX_HOST"]) / "usr/bin"
    env["PATH"] = os.pathsep.join((str(bin_dir), str(sdk/"host/common/bin"), env["PATH"]))
    def invoke(commands, logfile):
        script = output / "evidence" / "active.gdb"
        script.write_text("\n".join(["set pagination off","set confirm off",
                                    f"target qnx {host}", *commands])+"\n", encoding="ascii")
        completed = subprocess.run([str(bin_dir/"ntox86_64-gdb.exe"), "-nx", "-q", "-batch",
                                    "-x", str(script)], cwd=ROOT, env=env,
                                    stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                    text=True, errors="replace", timeout=100)
        logfile.write_text(completed.stdout, encoding="utf-8")
        if completed.returncode or "spawn error" in completed.stdout.lower():
            raise RuntimeError(f"QNX command failed. See {logfile}\n{completed.stdout[-1500:]}")
        return completed.stdout
    return invoke

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", help="QNX qconn host and port")
    parser.add_argument("--results", default="target_results", type=Path)
    args=parser.parse_args()
    output=args.results.resolve()
    if not output.is_relative_to(ROOT):
        parser.error("--results must name a new folder inside the project")
    output.mkdir(parents=True,exist_ok=False)
    evidence=output/"evidence"
    evidence.mkdir()
    invoke=runner(args.target,output)
    remote = "/tmp/neuro_int_" + datetime.now().strftime("%H%M%S") + "_" + uuid.uuid4().hex[:6]
    endpoints=("Follower_1","Follower_2","Follower_3","EDGE")
    commands=[]
    for ep in endpoints:
        (output/ep).mkdir()
        for key in ("workload","budgets"):
            commands.append(f"upload qnx/data/{ep}/{key}.csv {remote}_{ep}_{key}.csv")
    exe=remote+"_ecu"
    commands.append(f"upload qnx/bin/ecu_replay-x86_64 {exe}")
    invoke(commands,evidence/"deployment.txt")
    for ep in endpoints:
        with (ROOT/"qnx/data"/ep/"workload.csv").open(newline="") as stream:
            expected=len(list(csv.DictReader(stream)))
        for mode in ("model","live"):
            for policy in ("fixed","adaptive"):
                prefix=f"{mode}_{policy}"
                target_prefix=f"{remote}_{ep}_{prefix}"
                log=evidence/f"{ep}_{prefix}.txt"
                result=invoke([f"set nto-executable {exe}",
                    f"run {mode} {policy} {remote}_{ep}_workload.csv {remote}_{ep}_budgets.csv {target_prefix}",
                    *(f"download {target_prefix}_{part}.csv {str((output/ep/f'{prefix}_{part}.csv').relative_to(ROOT).as_posix())}" 
                      for part in ("jobs","windows"))],log)
                if f"Completed {mode} / {policy} audit with {expected} jobs" not in result:
                    raise RuntimeError(f"No successful target audit in {log}")
                for part in ("jobs","windows"):
                    p=output/ep/f"{prefix}_{part}.csv"
                    if not p.is_file() or p.stat().st_size==0:
                        raise RuntimeError(f"Missing {p}")
                print(f"{ep} {prefix} verified download ({expected} expected jobs)",flush=True)

if __name__=="__main__":
    main()
