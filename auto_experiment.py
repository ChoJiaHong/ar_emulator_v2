#!/usr/bin/env python3
"""
auto_experiment.py - 自動化實驗控制腳本（時間排程的 agent 加入/退出）

用法：
  python auto_experiment.py \
    --agents pose,gesture pose,gesture pose,object \
    --survival 60 \
    --interval 10 \
    --log-dir ./logs_auto

  # 每個 agent 不同存活時間
  python auto_experiment.py \
    --agents pose,gesture pose,gesture pose,object \
    --survival 60 30 90 \
    --interval 10 \
    --log-dir ./logs_auto

輸出 Log：
  experiment_YYYYMMDD_HHMMSS.csv          每秒摘要（QoS 指標）
  deployment_events_YYYYMMDD_HHMMSS.jsonl 部署事件（JOIN/LEAVE/QOS_CHANGE）
  connection_quality_YYYYMMDD_HHMMSS.csv  每秒每個 agent 的連線品質
  summary_YYYYMMDD_HHMMSS.txt             最終統計摘要
"""

import argparse
import csv
import datetime
import json
import os
import subprocess
import sys
import threading
import time

try:
    import requests as _requests
    _HAS_REQUESTS = True
except ImportError:
    _HAS_REQUESTS = False

# ===========================================================================
# Config
# ===========================================================================
_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
AR_EMULATOR_SCRIPT = os.path.join(_SCRIPT_DIR, 'AR_emulator_nosub.py')
METRICS_DIR = '/tmp'

SERVICE_SPEC = {
    'pose':    {'standard': 20, 'min_qos': 10},
    'gesture': {'standard': 20, 'min_qos': 10},
    'object':  {'standard': 6,  'min_qos': 3},
}

# ===========================================================================
# Mutable state（threading.Lock 保護 agents dict）
# ===========================================================================
agents = {}       # {id: {process, pid, start_time, metrics_file, services}}
_next_id = [1]
_lock = threading.Lock()
_running = [True]
_start_time = None

# per-agent 統計（最終摘要用）
agent_stats = {}  # {id: {total_recv_fps_sum, total_samples, sat_samples, services, alive_time, join_elapsed}}

# 待寫入 jsonl 的事件佇列
_events_queue = []
_events_lock = threading.Lock()

_last_print_time = [0.0]
_prev_qos_state = {}  # {aid: bool}


# ===========================================================================
# Helpers
# ===========================================================================
def _min_qos(services_str: str) -> int:
    svcs = [s.strip() for s in services_str.split(',') if s.strip() in SERVICE_SPEC]
    return max((SERVICE_SPEC[s]['min_qos'] for s in svcs), default=10)


def _standard_fps(services_str: str) -> int:
    svcs = [s.strip() for s in services_str.split(',') if s.strip() in SERVICE_SPEC]
    return max((SERVICE_SPEC[s]['standard'] for s in svcs), default=20)


def _read_metrics(info: dict):
    """讀取 agent 的 metrics JSON。若超過 3 秒未更新或讀取失敗，回傳 None。"""
    try:
        with open(info['metrics_file']) as f:
            d = json.load(f)
        if time.time() - d.get('last_update', 0) > 3:
            return None
        return d
    except Exception:
        return None


def _enqueue_event(event_data: dict):
    with _events_lock:
        _events_queue.append(event_data)


# ===========================================================================
# Agent lifecycle
# ===========================================================================
def _stop_one(aid: int, info: dict):
    """停止單一 agent：HTTP DELETE /subscribe → terminate → cleanup。"""
    if _HAS_REQUESTS:
        m = _read_metrics(info)
        if m:
            ip = m.get('agent_ip') or ''
            port = m.get('agent_port') or '0'
            if ip and str(port) not in ('', '0'):
                try:
                    _requests.delete(f"http://{ip}:{port}/subscribe", timeout=3)
                except Exception:
                    pass

    proc = info['process']
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass

    try:
        os.remove(info['metrics_file'])
    except Exception:
        pass


def _add_agent_now(agent_spec: str):
    """立即啟動一個 agent subprocess。"""
    parts = [s.strip() for s in agent_spec.split(',')]
    bad = [s for s in parts if s not in SERVICE_SPEC]
    if bad:
        print(f"  [ERROR] Unknown services: {bad}. Valid: {sorted(SERVICE_SPEC)}")
        return

    services = ','.join(parts)

    with _lock:
        aid = _next_id[0]
        _next_id[0] += 1
        mf = os.path.join(METRICS_DIR, f'ar_metrics_{aid}.json')

    cmd = [
        sys.executable, AR_EMULATOR_SCRIPT,
        str(aid), services,
        '--metrics-file', mf,
    ]

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            cwd=_SCRIPT_DIR,
            start_new_session=True,
        )
        now = time.time()
        elapsed = now - _start_time

        with _lock:
            agents[aid] = {
                'process':      proc,
                'pid':          proc.pid,
                'start_time':   now,
                'metrics_file': mf,
                'services':     services,
            }
            agent_stats[aid] = {
                'total_recv_fps_sum': 0.0,
                'total_samples': 0,
                'sat_samples': 0,
                'services': services,
                'alive_time': 0.0,
                'join_elapsed': round(elapsed, 1),
            }

        _enqueue_event({
            'time': datetime.datetime.now().isoformat(timespec='seconds'),
            'elapsed_s': round(elapsed, 1),
            'event': 'JOIN',
            'agent_id': aid,
            'services': services,
            'pid': proc.pid,
        })
        print(f"[+{elapsed:.0f}s] JOIN: agent{aid} ({services}) PID={proc.pid}")

    except Exception as e:
        print(f"  [ERROR] Failed to add agent: {e}")


def _schedule_join(agent_spec: str, join_at_s: float):
    """排程 agent 在 join_at_s 秒後加入。"""
    def _run():
        if not _running[0]:
            return
        _add_agent_now(agent_spec)

    t = threading.Timer(join_at_s, _run)
    t.daemon = True
    t.start()


def _schedule_leave(planned_aid: int, leave_at_s: float):
    """排程 agent 在 leave_at_s 秒後退訂。planned_aid 與加入順序對應（從 1 開始）。"""
    def _run():
        if not _running[0]:
            return
        with _lock:
            if planned_aid in agents:
                info = agents.pop(planned_aid)
            else:
                return  # 已被清理，略過

        _stop_one(planned_aid, info)
        now = time.time()
        elapsed = now - _start_time
        alive_time = now - info['start_time']

        m = _read_metrics(info)
        final_fps = m.get('recv_fps', 0) if m else 0

        with _lock:
            if planned_aid in agent_stats:
                agent_stats[planned_aid]['alive_time'] = alive_time

        _enqueue_event({
            'time': datetime.datetime.now().isoformat(timespec='seconds'),
            'elapsed_s': round(elapsed, 1),
            'event': 'LEAVE',
            'agent_id': planned_aid,
            'services': info['services'],
            'alive_s': round(alive_time, 1),
            'final_recv_fps': final_fps,
        })
        print(f"[+{elapsed:.0f}s] LEAVE: agent{planned_aid} ({info['services']}) alive={alive_time:.1f}s")

    t = threading.Timer(leave_at_s, _run)
    t.daemon = True
    t.start()


def remove_all():
    """強制停止所有仍在執行的 agent。"""
    with _lock:
        to_stop = list(agents.items())
        agents.clear()
    for aid, info in to_stop:
        _stop_one(aid, info)
        print(f"  [CLEANUP] Agent {aid} stopped")


# ===========================================================================
# Monitor loop（背景執行緒，每秒採樣）
# ===========================================================================
def monitor_loop(log_dir: str):
    os.makedirs(log_dir, exist_ok=True)
    ts = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')

    csv_path     = os.path.join(log_dir, f'experiment_{ts}.csv')
    jsonl_path   = os.path.join(log_dir, f'deployment_events_{ts}.jsonl')
    quality_path = os.path.join(log_dir, f'connection_quality_{ts}.csv')

    csv_fields = [
        'timestamp', 'elapsed_s', 'n_active', 'n_scheduled',
        'n_qos_satisfied', 'primary_cumulative', 'secondary_cumulative',
        'avg_recv_fps', 'event',
    ]
    quality_fields = [
        'timestamp', 'elapsed_s', 'agent_id', 'services',
        'recv_fps', 'min_qos', 'satisfied', 'agent_ip', 'agent_port', 'connected',
    ]

    primary_cum   = 0.0
    secondary_cum = 0.0

    print(f"\n  [LOG] {csv_path}")
    print(f"  [LOG] {quality_path}")
    print(f"  [LOG] {jsonl_path}\n")

    with open(csv_path, 'w', newline='', encoding='utf-8') as cf, \
         open(quality_path, 'w', newline='', encoding='utf-8') as qf, \
         open(jsonl_path, 'a', encoding='utf-8') as jf:

        csv_writer     = csv.DictWriter(cf, fieldnames=csv_fields)
        quality_writer = csv.DictWriter(qf, fieldnames=quality_fields)
        csv_writer.writeheader()
        quality_writer.writeheader()
        cf.flush()
        qf.flush()

        while _running[0]:
            time.sleep(1)
            now     = time.time()
            elapsed = now - _start_time
            ts_str  = datetime.datetime.now().isoformat(timespec='seconds')

            with _lock:
                snapshot          = dict(agents)
                n_scheduled_total = _next_id[0] - 1

            # 回收意外結束的子行程
            dead = [aid for aid, info in snapshot.items()
                    if info['process'].poll() is not None]
            if dead:
                with _lock:
                    for aid in dead:
                        if aid in agents:
                            agents.pop(aid)
                for aid in dead:
                    print(f"\n  [WARN] Agent {aid} exited unexpectedly at +{elapsed:.0f}s")

            n_sat        = 0
            total_fps    = 0.0
            sec_quality  = 0.0
            quality_rows = []

            for aid, info in snapshot.items():
                if aid in dead:
                    continue
                m        = _read_metrics(info)
                services = info['services']
                min_q    = _min_qos(services)
                std      = _standard_fps(services)

                if m is None:
                    recv = 0; connected = False
                    agent_ip = ''; agent_port = ''
                    satisfied = False
                else:
                    recv       = m.get('recv_fps', 0)
                    connected  = bool(m.get('agent_ip'))
                    agent_ip   = m.get('agent_ip', '')
                    agent_port = str(m.get('agent_port', ''))
                    satisfied  = recv >= min_q
                    sec_quality += recv / std if std else 0.0

                if satisfied:
                    n_sat += 1
                    total_fps += recv

                with _lock:
                    if aid in agent_stats:
                        agent_stats[aid]['total_recv_fps_sum'] += recv
                        agent_stats[aid]['total_samples']      += 1
                        if satisfied:
                            agent_stats[aid]['sat_samples'] += 1
                        agent_stats[aid]['alive_time'] = now - info['start_time']

                # QoS 狀態改變偵測
                prev_sat = _prev_qos_state.get(aid, None)
                if connected and prev_sat is not None and prev_sat != satisfied:
                    _enqueue_event({
                        'time': ts_str, 'elapsed_s': round(elapsed, 1),
                        'event': 'QOS_CHANGE', 'agent_id': aid,
                        'prev_satisfied': prev_sat, 'now_satisfied': satisfied,
                        'recv_fps': recv,
                    })
                if connected:
                    _prev_qos_state[aid] = satisfied

                quality_rows.append({
                    'timestamp': ts_str, 'elapsed_s': round(elapsed, 1),
                    'agent_id': aid, 'services': services,
                    'recv_fps': recv, 'min_qos': min_q,
                    'satisfied': 'YES' if satisfied else 'NO',
                    'agent_ip': agent_ip, 'agent_port': agent_port,
                    'connected': 'YES' if connected else 'NO',
                })

            primary_cum   += n_sat
            secondary_cum += sec_quality
            n_active = len(snapshot) - len(dead)
            avg_fps  = round(total_fps / n_sat, 1) if n_sat else 0.0

            # 寫入 JSONL（消費事件佇列）
            event_str = ''
            with _events_lock:
                pending = list(_events_queue)
                _events_queue.clear()

            for ev in pending:
                jf.write(json.dumps(ev, ensure_ascii=False) + '\n')
                if ev['event'] == 'JOIN':
                    event_str = f"JOIN:agent{ev['agent_id']}({ev['services']})"
                elif ev['event'] == 'LEAVE':
                    sep = '|' if event_str else ''
                    event_str += f"{sep}LEAVE:agent{ev['agent_id']}"
                elif ev['event'] == 'QOS_CHANGE':
                    direction = 'LOST' if not ev['now_satisfied'] else 'RESTORED'
                    sep = '|' if event_str else ''
                    event_str += f"{sep}QOS_{direction}:agent{ev['agent_id']}"
            jf.flush()

            csv_writer.writerow({
                'timestamp': ts_str, 'elapsed_s': round(elapsed, 1),
                'n_active': n_active, 'n_scheduled': n_scheduled_total,
                'n_qos_satisfied': n_sat,
                'primary_cumulative': round(primary_cum, 1),
                'secondary_cumulative': round(secondary_cum, 3),
                'avg_recv_fps': avg_fps, 'event': event_str,
            })
            cf.flush()

            for qr in quality_rows:
                quality_writer.writerow(qr)
            qf.flush()

            # 每 5 秒印摘要
            if now - _last_print_time[0] >= 5:
                _last_print_time[0] = now
                print(f"[+{elapsed:.0f}s] Active={n_active}/{n_scheduled_total}  "
                      f"QoS_OK={n_sat}  AvgFPS={avg_fps}  "
                      f"Primary={primary_cum:.1f}  Secondary={secondary_cum:.3f}")

    print(f"  [LOG] Monitor ended. Saved to {log_dir}")


# ===========================================================================
# Final summary
# ===========================================================================
def write_summary(log_dir: str, elapsed_total: float):
    ts           = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
    summary_path = os.path.join(log_dir, f'summary_{ts}.txt')

    with _lock:
        stats_snapshot     = dict(agent_stats)
        n_agents_scheduled = _next_id[0] - 1

    total_primary   = 0.0
    total_secondary = 0.0
    lines = []

    for aid in sorted(stats_snapshot.keys()):
        st      = stats_snapshot[aid]
        samples = st['total_samples']
        avg_fps = (st['total_recv_fps_sum'] / samples) if samples > 0 else 0.0
        sat_pct = ((st['sat_samples'] / samples) * 100) if samples > 0 else 0.0
        alive_s = st['alive_time']
        std     = _standard_fps(st['services'])
        total_primary   += st['sat_samples']
        total_secondary += (st['total_recv_fps_sum'] / std) if std else 0.0
        lines.append(
            f"    Agent {aid}: services={st['services']}  "
            f"join=+{st.get('join_elapsed', 0):.0f}s  "
            f"alive={alive_s:.1f}s  "
            f"avg_recv_fps={avg_fps:.1f}  "
            f"qos_satisfied={sat_pct:.1f}%"
        )

    summary = (
        f"=== Experiment Summary ===\n"
        f"Duration        : {elapsed_total:.1f}s\n"
        f"Agents scheduled: {n_agents_scheduled}\n"
        f"Primary   (agent-seconds met QoS): {total_primary:.1f}\n"
        f"Secondary (quality-weighted time): {total_secondary:.3f}\n"
        f"Per-agent:\n" + "\n".join(lines) + "\n"
    )

    print("\n" + summary)
    with open(summary_path, 'w', encoding='utf-8') as f:
        f.write(summary)
    print(f"  [SUMMARY] Saved to {summary_path}")


# ===========================================================================
# Entrypoint
# ===========================================================================
def main():
    global _start_time

    parser = argparse.ArgumentParser(
        description='自動化 AR emulator 實驗（時間排程加入/退出）',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
範例：
  # 3 個 agent 各存活 60 秒，每 10 秒加入一個
  python auto_experiment.py --agents pose,gesture pose,gesture pose,object --survival 60 --interval 10 --log-dir ./logs_auto

  # 每個 agent 不同存活時間
  python auto_experiment.py --agents pose,gesture pose,gesture pose,object --survival 60 30 90 --interval 10 --log-dir ./logs_auto
""",
    )
    parser.add_argument('--agents',   nargs='+', required=True, metavar='SERVICES',
                        help='每個 agent 的服務（空白分隔），e.g. pose,gesture pose,object')
    parser.add_argument('--survival', nargs='+', required=True, metavar='SECONDS',
                        help='存活時間(秒)；單一值=全部相同，或每個 agent 分別指定')
    parser.add_argument('--interval', type=float, required=True, metavar='SECONDS',
                        help='每個 agent 加入的間隔秒數')
    parser.add_argument('--log-dir',  required=True, metavar='DIR',
                        help='log 檔輸出目錄')
    args = parser.parse_args()

    # 驗證存活時間數量
    n_agents = len(args.agents)
    if len(args.survival) == 1:
        survival_times = [float(args.survival[0])] * n_agents
    elif len(args.survival) == n_agents:
        survival_times = [float(s) for s in args.survival]
    else:
        print(f"ERROR: --survival 必須提供 1 或 {n_agents} 個值，實際提供了 {len(args.survival)} 個")
        sys.exit(1)

    # 驗證服務名稱
    for spec in args.agents:
        bad = [s.strip() for s in spec.split(',') if s.strip() not in SERVICE_SPEC]
        if bad:
            print(f"ERROR: 未知服務: {bad}，有效: {sorted(SERVICE_SPEC)}")
            sys.exit(1)

    os.makedirs(args.log_dir, exist_ok=True)

    # 印出排程總覽
    print("\n=== Auto Experiment Schedule ===")
    max_leave = 0.0
    for i, (spec, surv) in enumerate(zip(args.agents, survival_times)):
        join_t  = i * args.interval
        leave_t = join_t + surv
        max_leave = max(max_leave, leave_t)
        print(f"  Agent {i+1:>2}: {spec:<22} join=+{join_t:.0f}s  leave=+{leave_t:.0f}s  (alive={surv:.0f}s)")
    print(f"  Total: ~{max_leave + 10:.0f}s (+10s grace)")
    print(f"  Log dir: {os.path.abspath(args.log_dir)}/")
    print("================================\n")

    _start_time = time.time()
    _last_print_time[0] = _start_time

    # 啟動監控執行緒
    mon = threading.Thread(target=monitor_loop, args=(args.log_dir,), daemon=True)
    mon.start()

    # 排程所有 agent 的加入與離開（aid 從 1 開始，與加入順序對應）
    for i, (spec, surv) in enumerate(zip(args.agents, survival_times)):
        join_at  = i * args.interval
        leave_at = join_at + surv
        _schedule_join(spec, join_at)
        _schedule_leave(i + 1, leave_at)

    # 等待實驗結束
    try:
        time.sleep(max_leave + 10.0)
    except KeyboardInterrupt:
        print("\n\n[INTERRUPT] 使用者中斷，正在清理...")

    _running[0] = False
    print("\n正在停止所有 agent...")
    remove_all()
    mon.join(timeout=5)

    elapsed = time.time() - _start_time
    write_summary(args.log_dir, elapsed)
    print("\n實驗完成。")


if __name__ == '__main__':
    main()
