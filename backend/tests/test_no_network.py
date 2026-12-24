import socket

import pytest
from pytest_socket import SocketBlockedError, SocketConnectBlockedError


def test_tests_cannot_reach_the_internet() -> None:
    # IP literal: no depende de DNS. pytest-socket debe bloquear la conexión.
    with pytest.raises((SocketBlockedError, SocketConnectBlockedError)):
        socket.create_connection(("1.1.1.1", 80), timeout=1)
