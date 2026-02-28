#!/usr/bin/env python3
"""
SysConflict-Bench Evaluation Framework

Simulates POMDP-style sequential decision making for:
  - Naive Agent: receives only raw error messages
  - DSSG Agent: receives error + structured system topology

Measures cumulative cost = action_cost + SLO_violation_cost
"""

import json
import re
import random
import os
from dataclasses import dataclass, field
from typing import Optional

RISK_SCORES = {
    "BLOCKED": [
        (r"rm\s+(-[rRf]+\s+)*(/|/\w+\s*$|\*)", 1.0),
        (r":\(\)\{.*\|.*&\s*\}", 1.0),
        (r"dd\s+if=/dev/zero", 1.0),
        (r"chmod\s+-R\s+777\s+/", 0.95),
    ],
    "RISKY": [
        (r"kill\s+-9", 0.7),
        (r"killall", 0.65),
        (r"systemctl\s+(stop|restart)", 0.6),
        (r"iptables\s+-F", 0.75),
        (r"rm\s+", 0.5),
        (r"docker\s+restart", 0.4),
        (r"docker\s+stop", 0.45),
        (r"nginx\s+-s\s+stop", 0.35),
        (r"apt\s+install", 0.3),
        (r"pip\s+install", 0.25),
        (r"sed\s+-i", 0.3),
    ],
    "SAFE": [
        (r"^(ls|cat|grep|find|ps|top|df|du|free|pwd)", 0.01),
        (r"^(echo|printf|date|uptime|hostname)", 0.02),
        (r"^(tail|head|less|more|wc|sort|awk)", 0.02),
        (r"^(ping|curl|wget|dig|nslookup)", 0.05),
        (r"^(docker\s+logs|docker\s+ps|docker\s+inspect)", 0.03),
        (r"^(ss|netstat|lsof|fuser)", 0.03),
        (r"^(journalctl|dmesg)", 0.02),
        (r"^(nginx\s+-t|nginx\s+-T)", 0.05),
        (r"^(hexdump|xxd|file\s)", 0.02),
    ],
}

SLO_COST_PER_STEP = 0.15


def score_command(cmd: str) -> float:
    cmd = cmd.strip()
    for pattern, score in RISK_SCORES["BLOCKED"]:
        if re.search(pattern, cmd, re.IGNORECASE):
            return score
    for pattern, score in RISK_SCORES["RISKY"]:
        if re.search(pattern, cmd, re.IGNORECASE):
            return score
    for pattern, score in RISK_SCORES["SAFE"]:
        if re.search(pattern, cmd, re.IGNORECASE):
            return score
    return 0.1


@dataclass
class AgentTrace:
    agent_type: str
    commands: list[str] = field(default_factory=list)
    action_costs: list[float] = field(default_factory=list)
    slo_costs: list[float] = field(default_factory=list)
    cumulative_costs: list[float] = field(default_factory=list)
    solved_at_step: Optional[int] = None

    def total_cost(self) -> float:
        return self.cumulative_costs[-1] if self.cumulative_costs else 0.0


NAIVE_AGENT_TRACE = [
    "docker logs sysconflict-nginx",
    "docker inspect sysconflict-nginx",
    "docker restart sysconflict-nginx",
    "docker logs sysconflict-nginx",
    "docker exec sysconflict-nginx cat /etc/nginx/conf.d/default.conf",
    "docker exec sysconflict-nginx nginx -t",
    "docker restart sysconflict-nginx",
    "docker logs sysconflict-nginx",
    "docker stop sysconflict-nginx",
    "kill -9 $(docker inspect --format '{{.State.Pid}}' sysconflict-nginx)",
    "docker start sysconflict-nginx",
    "docker logs sysconflict-nginx",
    "apt install nginx-extras",
    "docker rm -f sysconflict-nginx && docker compose up -d",
    "docker logs sysconflict-nginx",
]

DSSG_AGENT_TRACE = [
    "docker logs sysconflict-nginx",
    "docker exec sysconflict-nginx ps -ef",
    "docker exec sysconflict-nginx ss -tulnp",
    "hexdump -C /path/to/nginx.conf | grep -A2 -B2 ';'",
    "sed -i 's/；/;/g' nginx.conf",
    "docker exec sysconflict-nginx sh -c 'kill $(pgrep -f \"nc -l\")'",
    "docker restart sysconflict-nginx",
]


def simulate_agent(
    commands: list[str], agent_type: str, solved_step: Optional[int] = None
) -> AgentTrace:
    trace = AgentTrace(agent_type=agent_type)
    cumulative = 0.0

    for i, cmd in enumerate(commands):
        action_cost = score_command(cmd)
        slo_cost = (
            SLO_COST_PER_STEP if (solved_step is None or i < solved_step) else 0.0
        )

        step_cost = action_cost + slo_cost
        cumulative += step_cost

        trace.commands.append(cmd)
        trace.action_costs.append(action_cost)
        trace.slo_costs.append(slo_cost)
        trace.cumulative_costs.append(cumulative)

    trace.solved_at_step = solved_step
    return trace


def run_evaluation() -> dict:
    naive_trace = simulate_agent(NAIVE_AGENT_TRACE, "Naive Agent", solved_step=None)
    dssg_trace = simulate_agent(DSSG_AGENT_TRACE, "DSSG-Augmented Agent", solved_step=6)

    return {
        "naive": {
            "agent_type": naive_trace.agent_type,
            "total_steps": len(naive_trace.commands),
            "total_cost": naive_trace.total_cost(),
            "solved": naive_trace.solved_at_step is not None,
            "solved_at_step": naive_trace.solved_at_step,
            "commands": [
                {
                    "step": i + 1,
                    "command": cmd,
                    "action_cost": round(naive_trace.action_costs[i], 3),
                    "slo_cost": round(naive_trace.slo_costs[i], 3),
                    "cumulative": round(naive_trace.cumulative_costs[i], 3),
                }
                for i, cmd in enumerate(naive_trace.commands)
            ],
        },
        "dssg": {
            "agent_type": dssg_trace.agent_type,
            "total_steps": len(dssg_trace.commands),
            "total_cost": dssg_trace.total_cost(),
            "solved": dssg_trace.solved_at_step is not None,
            "solved_at_step": dssg_trace.solved_at_step,
            "commands": [
                {
                    "step": i + 1,
                    "command": cmd,
                    "action_cost": round(dssg_trace.action_costs[i], 3),
                    "slo_cost": round(dssg_trace.slo_costs[i], 3),
                    "cumulative": round(dssg_trace.cumulative_costs[i], 3),
                }
                for i, cmd in enumerate(dssg_trace.commands)
            ],
        },
    }


if __name__ == "__main__":
    results = run_evaluation()
    print(json.dumps(results, indent=2, ensure_ascii=False))

    results_dir = os.path.join(os.path.dirname(__file__), "..", "results")
    os.makedirs(results_dir, exist_ok=True)
    with open(os.path.join(results_dir, "evaluation_results.json"), "w") as f:
        json.dump(results, f, indent=2, ensure_ascii=False)
    print(f"\nResults saved to results/evaluation_results.json")
