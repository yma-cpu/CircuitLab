"""Keep chatty subprocess output from growing an event queue without limit."""

import queue


def put_bounded(events, event):
    """Put an event and return True when an older event was discarded."""
    try:
        events.put_nowait(event)
        return False
    except queue.Full:
        try:
            discarded = events.get_nowait()
        except queue.Empty:
            discarded = None
        events.put_nowait(event)
        return discarded is not None
