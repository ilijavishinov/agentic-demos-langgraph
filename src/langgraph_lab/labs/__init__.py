"""All labs, in the order of the page."""

from langgraph_lab.core import Lab
from langgraph_lab.labs import (
    agent_loop,
    agentic_rag,
    code_mode,
    cost_router,
    email_assistant,
    evals,
    fault_tolerance,
    functional_api,
    handoffs,
    human_in_the_loop,
    incident,
    injection,
    mcp,
    memory,
    middleware,
    nl2sql,
    planner,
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
        email_assistant,
        incident,
        planner,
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
        mcp,
        code_mode,
        evals,
        injection,
        cost_router,
    )
}
