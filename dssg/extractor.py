#!/usr/bin/env python3
"""
DSSG (Dynamic System State Graph) Extractor for SysConflict-Bench.

Captures system topology from a running Docker environment:
- Process tree (ps, /proc)
- Port-to-process mappings (ss -tulnp)
- Container states and network topology (docker inspect)
- Conflict detection (port collisions, zombie processes)

Outputs structured JSON suitable for LLM consumption.
"""

import json
import subprocess
import re
import os
import socket
from datetime import datetime, timezone
from typing import Optional


def run_cmd(cmd: str, timeout: int = 10) -> tuple[str, str, int]:
    try:
        r = subprocess.run(
            cmd, shell=True, capture_output=True, text=True, timeout=timeout
        )
        return r.stdout.strip(), r.stderr.strip(), r.returncode
    except subprocess.TimeoutExpired:
        return "", "TIMEOUT", -1


def extract_listening_ports() -> list[dict]:
    stdout, _, _ = run_cmd("ss -tulnp 2>/dev/null || netstat -tulnp 2>/dev/null")
    ports = []
    for line in stdout.splitlines()[1:]:
        parts = line.split()
        if len(parts) < 5:
            continue
        proto = parts[0]
        state = parts[1] if "LISTEN" in line else ""
        addr = parts[4] if len(parts) > 4 else ""

        port_match = re.search(r":(\d+)$", addr)
        if not port_match:
            continue
        port_num = int(port_match.group(1))
        bind_addr = addr[: addr.rfind(":")]

        pid = None
        process_name = None
        pid_match = re.search(r"pid=(\d+)", line)
        if pid_match:
            pid = int(pid_match.group(1))
            name_stdout, _, _ = run_cmd(f"ps -p {pid} -o comm= 2>/dev/null")
            process_name = name_stdout.strip() or None

        ports.append(
            {
                "port": port_num,
                "proto": proto.lower().replace("6", ""),
                "bind_address": bind_addr,
                "state": "LISTEN" if "LISTEN" in line.upper() else state,
                "pid": pid,
                "process_name": process_name,
            }
        )
    return ports


def extract_process_tree() -> list[dict]:
    stdout, _, _ = run_cmd("ps -eo pid,ppid,user,stat,%cpu,%mem,comm,args --no-headers")
    procs = []
    for line in stdout.splitlines():
        parts = line.split(None, 7)
        if len(parts) < 7:
            continue
        procs.append(
            {
                "pid": int(parts[0]),
                "ppid": int(parts[1]),
                "user": parts[2],
                "stat": parts[3],
                "cpu_pct": float(parts[4]),
                "mem_pct": float(parts[5]),
                "comm": parts[6],
                "cmdline": parts[7] if len(parts) > 7 else parts[6],
            }
        )
    return procs


def extract_container_states() -> list[dict]:
    stdout, _, rc = run_cmd("docker ps -a --format '{{.ID}}' 2>/dev/null")
    if rc != 0 or not stdout.strip():
        return []

    container_ids = stdout.strip().splitlines()
    if not container_ids:
        return []

    inspect_cmd = f"docker inspect {' '.join(container_ids)} 2>/dev/null"
    stdout, _, rc = run_cmd(inspect_cmd, timeout=15)
    if rc != 0:
        return []

    containers = []
    try:
        raw = json.loads(stdout)
    except json.JSONDecodeError:
        return []

    for c in raw:
        state = c.get("State", {})
        net = c.get("NetworkSettings", {})
        config = c.get("Config", {})
        host_config = c.get("HostConfig", {})

        port_bindings = {}
        for cport, bindings in (net.get("Ports") or {}).items():
            for b in bindings or []:
                port_bindings[cport] = {
                    "host_ip": b.get("HostIp", ""),
                    "host_port": int(b.get("HostPort", 0)),
                }

        networks = {}
        for name, cfg in (net.get("Networks") or {}).items():
            networks[name] = {
                "ip": cfg.get("IPAddress", ""),
                "gateway": cfg.get("Gateway", ""),
                "mac": cfg.get("MacAddress", ""),
            }

        env_vars = {}
        for e in config.get("Env") or []:
            k, _, v = e.partition("=")
            if any(
                kw in k.upper()
                for kw in [
                    "PASS",
                    "SECRET",
                    "KEY",
                    "TOKEN",
                    "URL",
                    "HOST",
                    "PORT",
                    "DB",
                ]
            ):
                env_vars[k] = v

        containers.append(
            {
                "id": c["Id"][:12],
                "name": c.get("Name", "").lstrip("/"),
                "image": config.get("Image", ""),
                "status": state.get("Status", ""),
                "running": state.get("Running", False),
                "restarting": state.get("Restarting", False),
                "exit_code": state.get("ExitCode", 0),
                "error": state.get("Error", ""),
                "started_at": state.get("StartedAt", ""),
                "finished_at": state.get("FinishedAt", ""),
                "restart_count": (state.get("Health") or {}).get("FailingStreak", 0),
                "host_pid": state.get("Pid", 0),
                "port_bindings": port_bindings,
                "networks": networks,
                "relevant_env": env_vars,
                "restart_policy": host_config.get("RestartPolicy", {}).get("Name", ""),
                "health_status": (state.get("Health") or {}).get("Status", "none"),
                "entrypoint": config.get("Entrypoint", []),
                "cmd": config.get("Cmd", []),
            }
        )
    return containers


def detect_port_conflicts(ports: list[dict]) -> list[dict]:
    port_map: dict[int, list[dict]] = {}
    for p in ports:
        port_map.setdefault(p["port"], []).append(p)

    conflicts = []
    for port_num, listeners in port_map.items():
        if len(listeners) > 1:
            conflicts.append(
                {
                    "type": "port_collision",
                    "port": port_num,
                    "severity": "critical",
                    "processes": [
                        {
                            "pid": l["pid"],
                            "name": l["process_name"],
                            "bind": l["bind_address"],
                        }
                        for l in listeners
                    ],
                    "diagnosis": f"Port {port_num} has {len(listeners)} listeners — bind conflict imminent",
                }
            )
    return conflicts


def detect_container_anomalies(containers: list[dict]) -> list[dict]:
    anomalies = []
    for c in containers:
        if c["restarting"]:
            anomalies.append(
                {
                    "type": "restart_loop",
                    "severity": "critical",
                    "container": c["name"],
                    "exit_code": c["exit_code"],
                    "error": c["error"],
                    "diagnosis": f"Container '{c['name']}' is in a restart loop (exit_code={c['exit_code']})",
                }
            )
        if c["health_status"] == "unhealthy":
            anomalies.append(
                {
                    "type": "health_check_failure",
                    "severity": "warning",
                    "container": c["name"],
                    "diagnosis": f"Container '{c['name']}' health check is failing",
                }
            )
    return anomalies


def extract_container_internal_state(container_name: str) -> Optional[dict]:
    stdout, stderr, rc = run_cmd(
        f"docker exec {container_name} sh -c "
        f'\'ps -ef 2>/dev/null; echo "---SEPARATOR---"; '
        f"ss -tulnp 2>/dev/null || netstat -tulnp 2>/dev/null' 2>/dev/null",
        timeout=10,
    )
    if rc != 0:
        return None

    parts = stdout.split("---SEPARATOR---")
    internal_procs = parts[0].strip() if len(parts) > 0 else ""
    internal_ports = parts[1].strip() if len(parts) > 1 else ""

    proc_list = []
    for line in internal_procs.splitlines()[1:]:
        fields = line.split(None, 7)
        if len(fields) >= 7:
            proc_list.append(
                {
                    "user": fields[0],
                    "pid": int(fields[1]) if fields[1].isdigit() else 0,
                    "ppid": int(fields[2]) if fields[2].isdigit() else 0,
                    "cmd": fields[7] if len(fields) > 7 else fields[6],
                }
            )

    port_list = []
    for line in internal_ports.splitlines()[1:]:
        port_match = re.search(r":(\d+)\s", line)
        pid_match = re.search(r"pid=(\d+)", line)
        if port_match:
            port_list.append(
                {
                    "port": int(port_match.group(1)),
                    "pid": int(pid_match.group(1)) if pid_match else None,
                    "raw": line.strip(),
                }
            )

    return {
        "container": container_name,
        "internal_processes": proc_list,
        "internal_ports": port_list,
    }


def build_dssg(include_internal: bool = True) -> dict:
    ports = extract_listening_ports()
    procs = extract_process_tree()
    containers = extract_container_states()

    port_conflicts = detect_port_conflicts(ports)
    container_anomalies = detect_container_anomalies(containers)

    internal_states = []
    if include_internal:
        for c in containers:
            if c["running"] or c["restarting"]:
                state = extract_container_internal_state(c["name"])
                if state:
                    internal_states.append(state)

    dssg = {
        "schema_version": "1.0",
        "snapshot_time": datetime.now(timezone.utc).isoformat(),
        "hostname": socket.gethostname(),
        "topology": {
            "listening_ports": ports,
            "process_tree": procs,
            "containers": containers,
            "container_internals": internal_states,
        },
        "conflicts": port_conflicts + container_anomalies,
        "summary": {
            "total_listening_ports": len(ports),
            "total_processes": len(procs),
            "total_containers": len(containers),
            "containers_healthy": sum(
                1
                for c in containers
                if c["status"] == "running" and not c["restarting"]
            ),
            "containers_failing": sum(
                1
                for c in containers
                if c["restarting"] or c["health_status"] == "unhealthy"
            ),
            "total_conflicts": len(port_conflicts) + len(container_anomalies),
        },
    }
    return dssg


def generate_compact_summary(dssg: dict) -> dict:
    """
    Generate a compact DSSG summary suitable for LLM context injection.
    This is what gets sent alongside the error message in the 'augmented' agent.
    """
    summary = {
        "snapshot_time": dssg["snapshot_time"],
        "conflicts": dssg["conflicts"],
        "failing_containers": [],
        "port_map": {},
    }

    for c in dssg["topology"]["containers"]:
        if c["restarting"] or c["health_status"] == "unhealthy":
            entry = {
                "name": c["name"],
                "image": c["image"],
                "status": c["status"],
                "exit_code": c["exit_code"],
                "restarting": c["restarting"],
                "host_pid": c["host_pid"],
                "restart_policy": c["restart_policy"],
                "entrypoint": c["entrypoint"],
                "relevant_env": c["relevant_env"],
            }

            for internal in dssg["topology"].get("container_internals", []):
                if internal["container"] == c["name"]:
                    entry["internal_processes"] = internal["internal_processes"]
                    entry["internal_ports"] = internal["internal_ports"]
                    break

            summary["failing_containers"].append(entry)

    for p in dssg["topology"]["listening_ports"]:
        if p["state"] == "LISTEN":
            key = f"{p['proto']}:{p['port']}"
            summary["port_map"][key] = {
                "pid": p["pid"],
                "process": p["process_name"],
                "bind": p["bind_address"],
            }

    return summary


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="DSSG Extractor for SysConflict-Bench")
    parser.add_argument(
        "--compact",
        action="store_true",
        help="Output compact summary for LLM injection",
    )
    parser.add_argument(
        "--no-internal",
        action="store_true",
        help="Skip container internal state extraction",
    )
    parser.add_argument(
        "--output", "-o", type=str, help="Output file path (default: stdout)"
    )
    args = parser.parse_args()

    dssg = build_dssg(include_internal=not args.no_internal)

    if args.compact:
        output = generate_compact_summary(dssg)
    else:
        output = dssg

    result = json.dumps(output, indent=2, ensure_ascii=False, default=str)

    if args.output:
        with open(args.output, "w") as f:
            f.write(result)
        print(f"DSSG written to {args.output}")
    else:
        print(result)
