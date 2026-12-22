"""A supervisor that uses two other agents as tools."""

import re

from langchain.agents import create_agent
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool

from langgraph_lab.core import Built, Lab, Setup, Try, teach, work
from langgraph_lab.models import call

FLIGHTS = {"lisbon": "09:40 to 12:55, 210 EUR", "oslo": "07:15 to 11:20, 180 EUR"}
HOTELS = {"lisbon": "Casa Azul, 95 EUR a night", "oslo": "Fjord Inn, 140 EUR a night"}


@tool
async def search_flights(city: str) -> str:
    """Flights from Skopje to a city."""
    await work(0.9)
    return f"Skopje to {city}: {FLIGHTS.get(city.lower(), 'no direct flight')}"


@tool
async def search_hotels(city: str) -> str:
    """Hotels in a city."""
    await work(1.2)
    return f"{city}: {HOTELS.get(city.lower(), 'nothing free')}"


def build(setup: Setup) -> Built:
    flight_agent = create_agent(
        setup.model(play_flights),
        [search_flights],
        system_prompt="You find flights from Skopje. Answer in one sentence with time and price.",
        name="flight_agent",
    )
    hotel_agent = create_agent(
        setup.model(play_hotels),
        [search_hotels],
        system_prompt="You find hotels. Answer in one sentence with name and price.",
        name="hotel_agent",
    )

    @tool
    async def ask_flight_expert(task: str) -> str:
        """Ask the flight expert. It knows nothing of this conversation: write a complete task."""
        teach(f"The flight agent gets only this: “{task}”", "context-isolation")
        result = await flight_agent.ainvoke({"messages": [HumanMessage(task)]})
        # Only the last message goes back. The inner tool calls stay in the subagent.
        return result["messages"][-1].text

    @tool
    async def ask_hotel_expert(task: str) -> str:
        """Ask the hotel expert. It knows nothing of this conversation: write a complete task."""
        teach(f"The hotel agent gets only this: “{task}”", "context-isolation")
        result = await hotel_agent.ainvoke({"messages": [HumanMessage(task)]})
        return result["messages"][-1].text

    supervisor = create_agent(
        setup.model(play_supervisor),
        [ask_flight_expert, ask_hotel_expert],
        system_prompt=(
            "You plan trips from Skopje. Known cities: Lisbon and Oslo. Use the experts for facts, "
            "both at once when you need both. Then answer briefly with the total for the stay."
        ),
        checkpointer=setup.checkpointer,
    )
    return Built(supervisor, {"ask_flight_expert": flight_agent, "ask_hotel_expert": hotel_agent})


def _city(text: str) -> str:
    return next((c.title() for c in FLIGHTS if c in text.lower()), "Lisbon")


def play_supervisor(messages: list) -> AIMessage:
    start = max(i for i, m in enumerate(messages) if isinstance(m, HumanMessage))
    question = messages[start].text
    results = [m.text for m in messages[start + 1 :] if isinstance(m, ToolMessage)]
    if results:
        return AIMessage("Here is the plan. " + " ".join(results))
    city = _city(question)
    nights = (re.findall(r"(\d+) night", question) or ["2"])[0]
    calls = []
    if "only a hotel" not in question.lower():
        calls.append(call("ask_flight_expert", task=f"Find a flight from Skopje to {city}."))
    if "only a flight" not in question.lower():
        calls.append(call("ask_hotel_expert", task=f"Find a hotel in {city} for {nights} nights."))
    return AIMessage("", tool_calls=calls)


def play_flights(messages: list) -> AIMessage:
    if isinstance(messages[-1], ToolMessage):
        return AIMessage(f"Flight: {messages[-1].text}.")
    return AIMessage("", tool_calls=[call("search_flights", city=_city(messages[-1].text))])


def play_hotels(messages: list) -> AIMessage:
    if isinstance(messages[-1], ToolMessage):
        return AIMessage(f"Hotel: {messages[-1].text}.")
    return AIMessage("", tool_calls=[call("search_hotels", city=_city(messages[-1].text))])


LAB = Lab(
    id="supervisor",
    title="Supervisor and subagents",
    group="Agents and orchestration",
    summary="One agent talks to you and calls two specialists as tools, at the same time.",
    concepts=["supervisor", "context-isolation", "tool-calling", "subgraph-in-node", "parallel"],
    build=build,
    to_input=lambda text: {"messages": [HumanMessage(text)]},
    answer=lambda values: values["messages"][-1].text,
    placeholder="Plan a trip to Lisbon or Oslo",
    tries=[
        Try(
            "Both experts",
            "Plan 3 nights in Lisbon",
            "Two inner graphs run side by side. Each expert sees one sentence, not the conversation.",
        ),
        Try(
            "One expert",
            "I need only a hotel in Oslo for 2 nights",
            "The supervisor decides who is needed.",
        ),
    ],
)
