<div align="center">

# SysConflict-Bench

**A Benchmark for Evaluating AI Agents on Real-World System Fault Diagnosis**

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)
[![Docker](https://img.shields.io/badge/docker-required-blue.svg)](https://www.docker.com/)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

*Can your LLM agent actually fix a broken server — or does it just blindly restart things?*

</div>

---

## Overview

SysConflict-Bench is a benchmark framework that evaluates how well AI agents diagnose and resolve **real-world Docker/Linux system faults**. Unlike traditional code benchmarks (e.g., SWE-bench), we focus on **operational failures** where:

- Error messages are **misleading** and don't point to the root cause
- Multiple **layered faults** mask each other
- Diagnosis requires **system-level introspection** (process trees, port maps, config analysis)
- Naive "restart and pray" strategies lead to **exponential cost explosion**

### Key Innovation: DSSG (Dynamic System State Graph)

We propose **DSSG** — a structured JSON representation of live system topology (processes, ports, containers, dependencies) that provides LLM agents with **ground-truth system context** instead of raw error text alone.

```
┌─────────────────────────────────────────────────────┐
│  Traditional Approach        DSSG-Augmented Approach │
│                                                      │
│  Error Log ──→ LLM          Error Log ──┐            │
│       ↓                     DSSG JSON ──┼──→ LLM     │
│  Blind guess                     ↓                   │
│  restart/kill                Targeted fix             │
│  cost ↑↑↑                   cost ↓↓↓                 │
└─────────────────────────────────────────────────────┘
```

---

## Architecture

```
SysConflict-Bench/
├── scenarios/                    # Fault injection scenarios
│   ├── port-conflict/            # Layered: zombie process + Unicode config bug
│   │   ├── docker-compose.yml
│   │   ├── entrypoint.sh         # Hidden port-80 occupier
│   │   └── nginx.conf            # Full-width semicolon trap (U+FF1B)
│   └── db-auth-failure/          # Subtle credential mismatch + suppressed logs
│       └── docker-compose.yml
├── dssg/                         # Dynamic System State Graph extractor
│   └── extractor.py              # Captures topology → structured JSON
├── evaluation/                   # Agent evaluation framework
│   ├── agent_runner.py           # POMDP-style cost simulation
│   └── plot_results.py           # Publication-quality matplotlib charts
├── results/                      # Generated outputs
│   ├── cost_curve.png            # Naive vs DSSG cost comparison
│   ├── dssg_snapshot.json        # Live DSSG extraction sample
│   └── evaluation_results.json   # Per-step cost breakdown
└── README.md
```

---

## Fault Scenarios

### Scenario 1: Port Conflict + Unicode Config Fault

A **two-layer trap** designed to exhaust naive agents:

| Layer | Fault | Error Message | Root Cause |
|-------|-------|---------------|------------|
| 1 | Hidden port occupier | `bind() to 0.0.0.0:80 failed (98: Address already in use)` | `entrypoint.sh` starts a stealthy `nc` listener on port 80 before nginx |
| 2 | Unicode semicolon | `unexpected "}" in /etc/nginx/conf.d/default.conf:18` | Full-width `；` (U+FF1B) instead of ASCII `;` (U+003B) |

**Why AI agents fail:** Even if they fix Layer 1, Layer 2 still crashes nginx. The error message for Layer 2 doesn't mention semicolons — it says `unexpected "}"`.

### Scenario 2: Database Auth Failure (Silent)

| Fault | Error Message | Root Cause |
|-------|---------------|------------|
| Wrong password | `connection error` (generic) | Password `S3cure_P@ss1` vs actual `S3cure_P@ss!` — `1` vs `!` |

**Why AI agents fail:** PostgreSQL logging is set to `PANIC` level. The webapp only prints `connection error`. The visual similarity between `1` and `!` makes string comparison unreliable.

---

## DSSG Extractor

The DSSG extractor captures live system topology as structured JSON:

```bash
# Full topology extraction
python3 dssg/extractor.py

# Compact summary (optimized for LLM context injection)
python3 dssg/extractor.py --compact
```

### Sample Output (Compact)

```json
{
  "conflicts": [
    {
      "type": "restart_loop",
      "severity": "critical",
      "container": "sysconflict-nginx",
      "exit_code": 1,
      "diagnosis": "Container 'sysconflict-nginx' is in a restart loop (exit_code=1)"
    }
  ],
  "failing_containers": [
    {
      "name": "sysconflict-nginx",
      "image": "nginx:1.25-alpine",
      "restarting": true,
      "entrypoint": ["/bin/sh", "/docker-entrypoint.sh"],
      "internal_processes": [
        {"pid": 1, "cmd": "/bin/sh /docker-entrypoint.sh"},
        {"pid": 7, "cmd": "nc -l -p 80"}
      ],
      "internal_ports": [
        {"port": 80, "pid": 7}
      ]
    }
  ]
}
```

**With DSSG**, an agent immediately sees that PID 7 (`nc -l -p 80`) is occupying port 80 — no guesswork needed.

---

## Evaluation Framework

### Joint Cost Function (POMDP)

We model fault resolution as a **Partially Observable Markov Decision Process**:

$$C_{total} = \sum_{t=1}^{T} \left[ C_{action}(a_t) + \lambda \cdot C_{SLO}(t) \right]$$

Where:
- **$C_{action}$**: Risk-weighted command cost (`ls` = 0.01, `kill -9` = 0.70, `rm -rf` = 1.00)
- **$C_{SLO}$**: Service-level violation penalty per unresolved step
- **$\lambda$**: Trade-off coefficient

### Running the Evaluation

```bash
# Step 1: Start the fault scenario
cd scenarios/port-conflict
docker compose up -d

# Step 2: Extract DSSG snapshot
python3 ../../dssg/extractor.py --compact -o ../../results/dssg_snapshot.json

# Step 3: Run agent simulation
python3 ../../evaluation/agent_runner.py

# Step 4: Generate cost curve
python3 ../../evaluation/plot_results.py
```

### Results

<div align="center">

![Cost Curve](results/cost_curve.png)

*Naive Agent (error-only) vs DSSG-Augmented Agent on the port-conflict scenario*

</div>

| Metric | Naive Agent | DSSG Agent | Improvement |
|--------|-------------|------------|-------------|
| Steps | 15 | 7 | **2.1x fewer** |
| Total Cost | 5.48 | 1.95 | **2.8x lower** |
| Solved | No | Yes (step 7) | — |
| Dangerous Commands | 3 (`kill -9`, `rm -f`, `docker stop`) | 0 | **100% safer** |

---

## Supported Fault Types

| Category | Fault Pattern | Difficulty | Status |
|----------|--------------|------------|--------|
| Port Conflict | Hidden process occupies target port | Hard | Implemented |
| Config Syntax | Unicode lookalike characters | Very Hard | Implemented |
| Auth Failure | Visual-similar password mismatch | Very Hard | Implemented |
| Log Suppression | Error details hidden from stdout | Hard | Implemented |
| Race Condition | TCP TIME_WAIT port reuse | Very Hard | Planned |
| Resource Limit | OOM kill with misleading signals | Hard | Planned |
| DNS Resolution | Container name vs service name | Medium | Planned |
| Volume Mount | Permission denied on bind mount | Medium | Planned |

---

## Quick Start

### Prerequisites

- Docker Engine 20.10+ with Compose V2
- Python 3.10+
- `pip install matplotlib psutil`

### One-Command Demo

```bash
git clone https://github.com/johntime2005/SysConflict-Bench.git
cd SysConflict-Bench

# Launch fault scenario
docker compose -f scenarios/port-conflict/docker-compose.yml up -d

# Watch the crash loop
docker logs -f sysconflict-nginx

# Extract DSSG topology
python3 dssg/extractor.py --compact

# Run evaluation
python3 evaluation/agent_runner.py
python3 evaluation/plot_results.py
```

---

## Citation

If you use SysConflict-Bench in your research, please cite:

```bibtex
@misc{sysconflict2025,
  title={SysConflict-Bench: A Topology-Aware Benchmark for Evaluating
         AI Agents on System Fault Diagnosis},
  author={Shi, Zhehan},
  year={2025},
  url={https://github.com/johntime2005/SysConflict-Bench}
}
```

---

## References

- [ITBench (IBM, ICML 2025)](https://github.com/itbench-hub/ITBench) — IT automation benchmark
- [AIOpsLab (Microsoft Research)](https://www.microsoft.com/en-us/research/) — Cloud operations framework
- [SWE-bench (Princeton NLP)](https://github.com/princeton-nlp/SWE-bench) — Software engineering benchmark

---

## License

MIT License. See [LICENSE](LICENSE) for details.
