"""Synthetic APS-inspired CPU-time budget isolation baseline; not QNX APS."""
import heapq
from pathlib import Path
import pandas as pd
import matplotlib.pyplot as plt

CPU_RATE_BITS_PER_MS=10000
BUDGET_WINDOW_MS=50.0
PARTITION_SHARES={"safety":0.20,"perception":0.50,"cooperative":0.10,"mapping":0.20}
TRAFFIC_TO_PARTITION={"EBA":"safety","CAM":"perception","LiDAR":"perception","CPM":"cooperative","HD Map":"mapping"}
PARTITION_ORDER={name:i for i,name in enumerate(PARTITION_SHARES)}
ROOT=Path(__file__).resolve().parent.parent
INPUT=ROOT/"traffic"/"traffic_dataset_v2.csv"
OUT=Path(__file__).resolve().parent
RESULT=OUT/"aps_processed_dataset.csv"
ACCOUNTING=OUT/"aps_partition_accounting.csv"
DIAGNOSTICS=OUT/"aps_diagnostics.csv"


def validate_configuration():
    if set(TRAFFIC_TO_PARTITION.values()) != set(PARTITION_SHARES): raise ValueError("Every partition must map to traffic")
    if any(v<=0 for v in PARTITION_SHARES.values()) or abs(sum(PARTITION_SHARES.values())-1)>1e-9: raise ValueError("Budget shares must be positive and sum to 1")


def load_traffic_dataset(path=INPUT):
    validate_configuration(); df=pd.read_csv(path)
    if set(df.traffic_type)-set(TRAFFIC_TO_PARTITION): raise ValueError("Unmapped traffic type")
    return df


def prepare(df):
    x=df.copy(); x["arrival_time_ms"]=x.timestamp.astype(float); x["absolute_deadline_ms"]=x.arrival_time_ms+x.deadline_ms
    x["partition"]=x.traffic_type.map(TRAFFIC_TO_PARTITION); x["partition_budget_share"]=x.partition.map(PARTITION_SHARES); x["partition_budget_window_ms"]=BUDGET_WINDOW_MS; x["_order"]=range(len(x)); return x


def schedule_vehicle_aps(vehicle):
    arrivals=prepare(vehicle).sort_values(["arrival_time_ms","_order"],kind="stable").to_dict("records")
    queues={p:[] for p in PARTITION_SHARES}; rows=[]; now=0.; index=0; window=-1; remaining={}
    while index<len(arrivals) or any(queues.values()):
        active_window=int(now//BUDGET_WINDOW_MS)
        if active_window!=window:
            window=active_window; remaining={p:PARTITION_SHARES[p]*BUDGET_WINDOW_MS for p in PARTITION_SHARES}
        while index<len(arrivals) and arrivals[index]["arrival_time_ms"]<=now+1e-9:
            q=arrivals[index]; heapq.heappush(queues[q["partition"]],(q["absolute_deadline_ms"],q["arrival_time_ms"],-q["priority"],q["_order"],q)); index+=1
        eligible=[]
        for p,q in queues.items():
            # Always mark packets as eligible if they exist
            # This allows packets to execute even if they exceed current window budget (tracked as overrun)
            if q: eligible.append((q[0][0],PARTITION_ORDER[p],p))
        if not eligible:
            next_arrival=arrivals[index]["arrival_time_ms"] if index<len(arrivals) else float("inf")
            next_window=(window+1)*BUDGET_WINDOW_MS
            now=max(now,min(next_arrival,next_window))
            continue
        _,_,part=min(eligible); _,_,_,_,packet=heapq.heappop(queues[part])
        demand=packet["packet_size_bits"]/CPU_RATE_BITS_PER_MS; before=remaining[part]; start=now; finish=start+demand
        window_end=(window+1)*BUDGET_WINDOW_MS; overrun=max(0.,finish-window_end)
        remaining[part]-=demand
        packet.update(processing_time_ms=demand,processing_start_ms=start,processing_finish_ms=finish,queueing_time_ms=start-packet["arrival_time_ms"],response_time_ms=finish-packet["arrival_time_ms"],deadline_miss=int(finish>packet["absolute_deadline_ms"]),budget_remaining_before_ms=before,budget_overrun_ms=overrun,budget_window_index=window)
        rows.append(packet); now=finish
    return pd.DataFrame(rows)


def process_all_vehicles(df):
    pieces=[schedule_vehicle_aps(g) for _,g in df.groupby("vehicle_id",sort=False)]
    return pd.concat(pieces,ignore_index=True).sort_values(["vehicle_id","processing_start_ms"],kind="stable").drop(columns="_order").reset_index(drop=True)


def metrics(df):
    e=df[df.event_type.ne("normal")]; return {"vehicles":df.vehicle_id.nunique(),"packets":len(df),"avg_queue":df.queueing_time_ms.mean(),"max_queue":df.queueing_time_ms.max(),"avg_response":df.response_time_ms.mean(),"max_response":df.response_time_ms.max(),"misses":int(df.deadline_miss.sum()),"miss_rate":df.deadline_miss.mean(),"emergency":len(e),"emergency_miss_rate":e.deadline_miss.mean()}


def save_reports(df):
    df.to_csv(RESULT,index=False)
    accounting=df.groupby("partition",as_index=False).agg(cpu_execution_time_ms=("processing_time_ms","sum"),packets=("partition","size"),budget_overruns=("budget_overrun_ms",lambda s:(s>0).sum()),budget_overrun_ms=("budget_overrun_ms","sum"))
    accounting.to_csv(ACCOUNTING,index=False); return accounting


def print_report(df, accounting):
    m=metrics(df); print("NEURO-SLICE Step 5: APS-inspired CPU-budget isolation (synthetic)")
    for k,v in m.items(): print(f"{k}: {v:.4f}" if isinstance(v,float) else f"{k}: {v}")
    print("\nDeadline misses by traffic type and partition:"); print(df.groupby(["partition","traffic_type"]).agg(packets=("traffic_type","size"),misses=("deadline_miss","sum")))
    print("\nPartition accounting:"); print(accounting.to_string(index=False))


def plots(df, accounting):
    plt.figure(); plt.scatter(df.arrival_time_ms,df.queueing_time_ms,s=6,alpha=.3); plt.title("APS Queueing Time Over Time"); plt.xlabel("Time (ms)"); plt.ylabel("Queueing Time (ms)"); plt.savefig(OUT/"aps_queueing_time_over_time.png"); plt.close()
    plt.figure(); plt.bar(accounting.partition,accounting.cpu_execution_time_ms); plt.title("APS Partition CPU Execution Time"); plt.ylabel("CPU execution time (ms)"); plt.savefig(OUT/"aps_partition_cpu_accounting.png"); plt.close()
    plt.figure(); x=df.groupby("partition").deadline_miss.sum(); plt.bar(x.index,x.values); plt.title("APS Deadline Misses by Partition"); plt.ylabel("Deadline misses"); plt.savefig(OUT/"aps_deadline_misses_by_partition.png"); plt.close()


def build_diagnostics(df):
    """Create derived per-vehicle and per-partition budget diagnostics."""
    vehicle = df.groupby("vehicle_id", as_index=False).agg(
        first_arrival_ms=("arrival_time_ms", "min"), final_finish_ms=("processing_finish_ms", "max"),
        cpu_busy_time_ms=("processing_time_ms", "sum"), packets=("vehicle_id", "size"),
    )
    vehicle["simulated_wall_clock_ms"] = vehicle.final_finish_ms - vehicle.first_arrival_ms
    vehicle["cpu_idle_time_ms"] = vehicle.simulated_wall_clock_ms - vehicle.cpu_busy_time_ms
    by_window = df.groupby(["vehicle_id", "budget_window_index", "partition"], as_index=False).agg(
        consumed_cpu_time_ms=("processing_time_ms", "sum"), budget_overrun_ms=("budget_overrun_ms", "sum"),
    )
    by_window["window_budget_ms"] = by_window.partition.map(PARTITION_SHARES) * BUDGET_WINDOW_MS
    by_window["budget_exhausted"] = by_window.consumed_cpu_time_ms >= by_window.window_budget_ms - 1e-9
    summary = by_window.groupby("partition", as_index=False).agg(
        budget_consumed_ms=("consumed_cpu_time_ms", "sum"), budget_available_ms=("window_budget_ms", "sum"),
        budget_exhaustion_events=("budget_exhausted", "sum"), non_preemptive_overrun_ms=("budget_overrun_ms", "sum"),
    )
    summary["unused_budget_ms"] = summary.budget_available_ms - summary.budget_consumed_ms
    vehicle["report_type"] = "vehicle"; summary["report_type"] = "partition"
    vehicle.to_csv(DIAGNOSTICS, index=False)
    summary.to_csv(OUT/"aps_partition_diagnostics.csv", index=False)
    return vehicle, summary
def main():
    df=process_all_vehicles(load_traffic_dataset()); accounting=save_reports(df); vehicle_diagnostics, partition_diagnostics=build_diagnostics(df); print_report(df,accounting); print("\nBudget diagnostics:"); print(partition_diagnostics.to_string(index=False)); plots(df,accounting)
if __name__=="__main__": main()




