from __future__ import annotations

from concurrent import futures
from uuid import UUID

import grpc

from app import ticket_pb2, ticket_pb2_grpc
from app.config import settings
from app.grpc_service import TicketService


def test_issue_ticket_via_grpc_returns_uuid():
    """End-to-end check: gRPC service receives participant names and returns UUID."""
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=2))
    ticket_pb2_grpc.add_TicketServiceServicer_to_server(TicketService(), server)
    port = server.add_insecure_port("127.0.0.1:0")
    server.start()
    original_target = settings.grpc_target
    settings.grpc_target = f"127.0.0.1:{port}"
    try:
        from app.integrations import issue_ticket_via_grpc

        result = issue_ticket_via_grpc(
            event_id="event-1",
            event_title="Test",
            participants=["Anna", "Bob"],
            email="guest@example.com",
        )
        assert isinstance(result, UUID)
    finally:
        settings.grpc_target = original_target
        server.stop(0).wait()
