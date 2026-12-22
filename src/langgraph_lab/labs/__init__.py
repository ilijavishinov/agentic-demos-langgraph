"""All labs, in the order of the page."""

from langgraph_lab.core import Lab
from langgraph_lab.labs import (
    agent_loop,
    agentic_rag,
    fault_tolerance,
    functional_api,
    handoffs,
    human_in_the_loop,
    memory,
    middleware,
    nl2sql,
    research,
    state_reducers,
    subgraphs,
    supervisor,
    time_travel,
    workflows,
)

LABS: dict[str, Lab] = {
    module.LAB.id: module.LAB
    for module in (
        research,
        nl2sql,
        agentic_rag,
        state_reducers,
        agent_loop,
        workflows,
        memory,
        human_in_the_loop,
        time_travel,
        fault_tolerance,
        subgraphs,
        functional_api,
        middleware,
        supervisor,
        handoffs,
    )
}
