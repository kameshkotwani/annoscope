"""Fixtures for tests that drive the real app in a browser."""

from __future__ import annotations

import threading
import time

import pytest
import uvicorn


@pytest.fixture()
def second_dataset(test_client):
    """Add other_ds, which has the same files as test_ds."""
    from app.config import config

    config.datasets.append(
        config.datasets[0].model_copy(update={"name": "Other Dataset", "slug": "other_ds"})
    )


# second_dataset comes first: app.main reads the config when real_app imports it
@pytest.fixture()
def live_server(second_dataset, real_app):
    """Serve the real app on a free local port and return its address."""
    server = uvicorn.Server(
        uvicorn.Config(
            real_app, port=0, ws="none", log_level="warning", timeout_graceful_shutdown=1
        )
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    deadline = time.monotonic() + 10
    while not server.started:
        if not thread.is_alive() or time.monotonic() > deadline:
            pytest.fail("The test server did not start")
        time.sleep(0.01)

    port = server.servers[0].sockets[0].getsockname()[1]
    yield f"http://127.0.0.1:{port}"

    server.should_exit = True
    thread.join(timeout=10)
