"""Application-wide event filters that stay off while the first window is built.

Building a window emits tens of thousands of style, font and palette events.
Passing each one through Python filters dominated the startup time, and none of
them matters before the window is shown.
"""

_deferred = None


def defer_app_filters():
    """Hold back filters registered from now until start_app_filters()."""
    global _deferred
    if _deferred is None:
        _deferred = []


def install_app_filter(app, event_filter):
    if _deferred is None:
        app.installEventFilter(event_filter)
    else:
        _deferred.append((app, event_filter))


def start_app_filters():
    """Turn the held filters on, in the order they were registered."""
    global _deferred
    held, _deferred = _deferred or (), None
    for app, event_filter in held:
        app.installEventFilter(event_filter)
