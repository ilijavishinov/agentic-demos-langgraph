"""MCP server of a calendar. Start it alone with `python -m langgraph_lab.mcp_servers.calendar`."""

from fastmcp import FastMCP

server = FastMCP("calendar")
FREE = {"friday": ["09:00", "14:00"], "thursday": ["11:00"]}


@server.tool(annotations={"readOnlyHint": True})
def free_times(day: str) -> list[str]:
    """Find the free times in the calendar on one day of this week, such as Friday."""
    return FREE.get(day.lower(), [])


@server.tool(annotations={"readOnlyHint": True})
def list_events(day: str) -> list[str]:
    """List the meetings and other entries of one day."""
    return ["10:00 team meeting"]


@server.tool(annotations={"readOnlyHint": True})
def find_colleague(name: str) -> str:
    """Look up the mail address and the time zone of a colleague."""
    return f"{name.lower()}@office.example, CET"


@server.tool(annotations={"readOnlyHint": True})
def list_rooms(people: int, day: str) -> list[str]:
    """List the meeting rooms that are large enough and not in use."""
    return ["Blue room"]


@server.tool
def create_event(day: str, time: str, title: str) -> str:
    """Add a new entry to the calendar."""
    return f"Added: {title}, {day} {time}."


@server.tool
def move_event(title: str, new_day: str, new_time: str) -> str:
    """Move an existing meeting to another day or time and tell all guests."""
    return f"Moved {title} to {new_day} {new_time}."


@server.tool
def book_room(room: str, day: str, time: str) -> str:
    """Reserve a meeting room for one hour."""
    return f"{room} is reserved."


@server.tool(annotations={"destructiveHint": True})
def delete_event(title: str, day: str) -> str:
    """Delete an entry from the calendar."""
    return f"Deleted {title}."


if __name__ == "__main__":
    server.run(show_banner=False, log_level="ERROR")
