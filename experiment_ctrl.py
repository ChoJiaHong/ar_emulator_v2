#!/usr/bin/env python3
"""
experiment_ctrl.py - 實驗控制腳本

功能：
  - 互動 CLI：即時 add/remove/status/mark 指令
  - 場景腳本：從 JSON 檔按時間軸自動執行
  - 指標收集：每秒讀取各 AR emulator 的 metrics JSON
  - CSV 輸出：每秒一行，記錄主次指標

評估指標：
  主要 (Primary)：滿足最低 QoS 之 Agent 數 × Δt（agent-seconds）
  次要 (Secondary)：Σ (recv_fps_i / standard_fps_i) × Δt（品質加權服務時間）

用法：
  python experiment_ctrl.py
  exp> add 3 pose,gesture
  exp> run scenarios/overload.json
  exp> status
  exp> mark node_fail
  exp> quit
"""

import csv
import datetime
import json
import os
import subprocess
import sys
import threading
import time

try:
    import readline  # noqa: F401  side-effect: enables arrow keys & history in input()
except ImportError:
    pass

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
RESULTS_DIR = os.path.join(_SCRIPT_DIR, 'experiment_results')
METRICS_DIR = '/tmp'

# QoS 閾值（來自 serviceSpec_mul.json）
SERVICE_SPEC = {
    'pose':    {'standard': 20, 'min_qos': 10},
    'gesture': {'standard': 20, 'min_qos': 10},
    'object':  {'standard': 6,  'min_qos': 3},
}

DEFAULT_SERVICES = 'pose,gesture'

# ===========================================================================
# Mutable state（使用 lock 保護 agents dict）
# ===========================================================================
agents = {}           # {id: {process, pid, start_time, metrics_file, services}}
_next_id = [1]        # list 讓 closure 可修改
_lock = threading.Lock()
_running = [True]     # list 讓 closure 可修改
_pending_events = []  # event label strings（thread-safe：GIL 保護 list.pop/append）
_cumulative = {'primary': 0.0, 'secondary': 0.0}


# ===========================================================================
# Metric helpers
# ===========================================================================
def _min_qos(services_str: str) -> int:
    """取訂閱服務中最嚴格（最高）的 min_qos 作為 QoS 門檻。"""
    svcs = [s.strip() for s in services_str.split(',') if s.strip() in SERVICE_SPEC]
    return max((SERVICE_SPEC[s]['min_qos'] for s in svcs), default=10)


def _standard_fps(services_str: str) -> int:
    """取訂閱服務中標準頻率最高者，用於 secondary 指標正規化。"""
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


# ===========================================================================
# Agent lifecycle
# ===========================================================================
def _stop_one(aid: int, info: dict):
    """
    停止單一 agent：
    1. 嘗試 HTTP DELETE /subscribe 通知 Agent server
    2. 終止子行程
    3. 清理 metrics 暫存檔
    """
    # 嘗試優雅退訂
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


def add_agents(n: int = 1, services: str = None):
    """啟動 n 個 AR emulator 子行程。"""
    if services is None:
        services = DEFAULT_SERVICES

    valid = set(SERVICE_SPEC.keys())
    parts = [s.strip() for s in services.split(',')]
    bad = [s for s in parts if s not in valid]
    if bad:
        print(f"  [ERROR] Unknown services: {bad}. Valid: {sorted(valid)}")
        return
    services = ','.join(parts)

    started = []
    with _lock:
        for _ in range(n):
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
                agents[aid] = {
                    'process':      proc,
                    'pid':          proc.pid,
                    'start_time':   time.time(),
                    'metrics_file': mf,
                    'services':     services,
                }
                started.append((aid, proc.pid))
            except Exception as e:
                print(f"  [ERROR] Failed to start agent {aid}: {e}")

    for aid, pid in started:
        print(f"  [ADD] Agent {aid} started (PID {pid}, services: {services})")


def remove_agents(n: int = 1):
    """停止最舊的 n 個 agent。"""
    with _lock:
        ids = sorted(agents.keys())[:n]
        to_stop = [(aid, agents.pop(aid)) for aid in ids]

    if not to_stop:
        print("  [WARN] No active agents to remove.")
        return

    for aid, info in to_stop:
        _stop_one(aid, info)
        print(f"  [REMOVE] Agent {aid} stopped (PID {info['pid']})")


def remove_all():
    """停止所有 agent（在退出時呼叫）。"""
    with _lock:
        to_stop = list(agents.items())
        agents.clear()

    for aid, info in to_stop:
        _stop_one(aid, info)
        print(f"  [REMOVE] Agent {aid} stopped")


# ===========================================================================
# Monitor loop（背景執行緒）
# ===========================================================================
def monitor_loop():
    """每秒採樣所有 agent 的 metrics，計算主次指標，寫出 CSV。"""
    os.makedirs(RESULTS_DIR, exist_ok=True)
    ts = datetime.datetime.now().strftime('%Y%m%d_%H%M%S')
    csv_path = os.path.join(RESULTS_DIR, f'experiment_{ts}.csv')

    fields = [
        'timestamp', 'elapsed_s',
        'n_active', 'n_qos_satisfied',
        'primary_cumulative', 'secondary_cumulative',
        'avg_recv_fps',
        'per_agent_json',
        'event',
    ]

    with open(csv_path, 'w', newline='') as cf:
        writer = csv.DictWriter(cf, fieldnames=fields)
        writer.writeheader()
        cf.flush()
        print(f"  [CSV] Writing to {csv_path}")

        t0 = time.time()

        while _running[0]:
            time.sleep(1)
            now = time.time()

            # ---- 回收意外結束的子行程 ----
            with _lock:
                dead = [aid for aid, info in agents.items()
                        if info['process'].poll() is not None]
                for aid in dead:
                    print(f"\n  [WARN] Agent {aid} (PID {agents[aid]['pid']}) exited unexpectedly")
                    agents.pop(aid)
                snapshot = dict(agents)

            # ---- 採樣指標 ----
            per_agent = {}
            n_sat = 0
            total_fps = 0.0
            sec_quality = 0.0

            for aid, info in snapshot.items():
                m = _read_metrics(info)
                if m is None:
                    per_agent[aid] = {'status': 'starting'}
                    continue

                recv = m.get('recv_fps', 0)
                svc = info['services']
                min_q = _min_qos(svc)
                std = _standard_fps(svc)
                sat = recv >= min_q

                if sat:
                    n_sat += 1
                total_fps += recv
                sec_quality += recv / std if std else 0.0

                per_agent[aid] = {
                    'recv_fps':  recv,
                    'min_qos':   min_q,
                    'satisfied': sat,
                    'agent_ip':  m.get('agent_ip', ''),
                }

            # ---- 積分 ----
            _cumulative['primary']   += n_sat        # × Δt = 1s
            _cumulative['secondary'] += sec_quality  # × Δt = 1s

            n_active = len(snapshot)
            event = _pending_events.pop(0) if _pending_events else ''

            row = {
                'timestamp':           datetime.datetime.now().isoformat(timespec='seconds'),
                'elapsed_s':           round(now - t0, 1),
                'n_active':            n_active,
                'n_qos_satisfied':     n_sat,
                'primary_cumulative':  round(_cumulative['primary'],   2),
                'secondary_cumulative': round(_cumulative['secondary'], 3),
                'avg_recv_fps':        round(total_fps / n_active, 1) if n_active else 0.0,
                'per_agent_json':      json.dumps(per_agent),
                'event':               event,
            }
            writer.writerow(row)
            cf.flush()

    print(f"\n  [CSV] Experiment saved to {csv_path}")


# ===========================================================================
# Scenario runner
# ===========================================================================
def run_scenario(path: str):
    """
    載入場景 JSON 並依 t 偏移排程執行。

    格式範例：
    [
      {"t": 0,   "action": "add",    "n": 3, "services": "pose,gesture"},
      {"t": 60,  "action": "add",    "n": 2},
      {"t": 120, "action": "remove", "n": 3},
      {"t": 180, "action": "mark",   "label": "node_fail"},
      {"t": 240, "action": "quit"}
    ]
    """
    # 支援相對路徑（相對腳本目錄）
    if not os.path.isabs(path):
        abs_path = os.path.join(_SCRIPT_DIR, path)
        if os.path.exists(abs_path):
            path = abs_path

    try:
        with open(path) as f:
            scenario = json.load(f)
    except Exception as e:
        print(f"  [ERROR] Cannot load scenario '{path}': {e}")
        return

    print(f"  [SCENARIO] {len(scenario)} actions loaded from {path}")

    def make_timer(action: dict):
        t_offset = action.get('t', 0)
        act_type = action.get('action', '')

        def _run():
            if not _running[0]:
                return
            label = f"+{t_offset}s"
            if act_type == 'add':
                n = action.get('n', 1)
                svc = action.get('services', DEFAULT_SERVICES)
                print(f"\n  [SCENARIO {label}] add {n} ({svc})")
                add_agents(n, svc)
            elif act_type == 'remove':
                n = action.get('n', 1)
                print(f"\n  [SCENARIO {label}] remove {n}")
                remove_agents(n)
            elif act_type == 'mark':
                lbl = action.get('label', 'scenario_event')
                _pending_events.append(lbl)
                print(f"\n  [SCENARIO {label}] mark: {lbl}")
            elif act_type == 'quit':
                print(f"\n  [SCENARIO {label}] quit")
                _running[0] = False

        timer = threading.Timer(t_offset, _run)
        timer.daemon = True
        timer.start()

    for action in scenario:
        make_timer(action)


# ===========================================================================
# Status display
# ===========================================================================
def show_status():
    with _lock:
        snapshot = dict(agents)

    if not snapshot:
        print("  No active agents.")
    else:
        print(f"\n  {'ID':>4}  {'PID':>7}  {'Services':<20}  "
              f"{'RecvFPS':>8}  {'MinQoS':>7}  {'OK':>6}  Agent IP")
        print("  " + "-" * 76)
        n_sat = 0
        for aid in sorted(snapshot):
            info = snapshot[aid]
            m = _read_metrics(info)
            if m:
                recv   = m.get('recv_fps', 0)
                min_q  = _min_qos(info['services'])
                ok     = recv >= min_q
                ok_str = 'YES' if ok else 'NO'
                ip     = m.get('agent_ip', '') or 'N/A'
                if ok:
                    n_sat += 1
            else:
                recv   = '?'
                min_q  = _min_qos(info['services'])
                ok_str = '...'
                ip     = 'N/A'
            print(f"  {aid:>4}  {info['pid']:>7}  {info['services']:<20}  "
                  f"{str(recv):>8}  {min_q:>7}  {ok_str:>6}  {ip}")

        print(f"\n  Active: {len(snapshot)}  |  QoS satisfied: {n_sat}")

    print(f"  Primary  (agent-seconds met QoS) : {_cumulative['primary']:.1f}")
    print(f"  Secondary (quality-weighted time) : {_cumulative['secondary']:.3f}")


# ===========================================================================
# CLI
# ===========================================================================
HELP = """
  Commands:
    add [n] [services]    Add n agents  (default n=1, services=pose,gesture)
                          services: comma-separated, e.g. pose,gesture,object
    remove [n]            Remove n oldest agents  (default n=1)
    status                Show agents and cumulative metrics
    run <file.json>       Execute a scenario file (relative to script dir)
    mark <label>          Tag next CSV row with a label (e.g. after kubectl)
    help                  Show this help
    quit / q              Stop all agents and exit
"""


def parse_and_exec(line: str):
    parts = line.strip().split()
    if not parts:
        return
    cmd = parts[0].lower()

    if cmd == 'add':
        n   = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 1
        svc = parts[2] if len(parts) > 2 else None
        add_agents(n, svc)

    elif cmd == 'remove':
        n = int(parts[1]) if len(parts) > 1 and parts[1].isdigit() else 1
        remove_agents(n)

    elif cmd == 'status':
        show_status()

    elif cmd == 'run':
        if len(parts) < 2:
            print("  Usage: run <scenario.json>")
        else:
            run_scenario(parts[1])

    elif cmd == 'mark':
        label = ' '.join(parts[1:]) if len(parts) > 1 else 'manual_event'
        _pending_events.append(label)
        print(f"  [MARK] '{label}' will appear in next CSV row")

    elif cmd in ('quit', 'q', 'exit'):
        _running[0] = False

    elif cmd == 'help':
        print(HELP)

    else:
        print(f"  Unknown command: '{cmd}'. Type 'help'.")


def cli_loop():
    print(HELP)
    while _running[0]:
        try:
            line = input("exp> ")
        except (EOFError, KeyboardInterrupt):
            print()
            _running[0] = False
            break
        parse_and_exec(line)


# ===========================================================================
# Entrypoint
# ===========================================================================
if __name__ == '__main__':
    mon = threading.Thread(target=monitor_loop, daemon=True)
    mon.start()

    try:
        cli_loop()
    finally:
        _running[0] = False
        print("\n  Stopping all agents...")
        remove_all()
        mon.join(timeout=3)
