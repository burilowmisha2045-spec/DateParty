"""Reference implementation of the already existing ticket gRPC service.

Run: python -m app.grpc_service
Listens on GRPC_TARGET (default localhost:50051).
"""
from __future__ import annotations

import logging
from concurrent import futures
from uuid import uuid4

import grpc

from app import ticket_pb2, ticket_pb2_grpc
from app.config import settings

log = logging.getLogger("dateparty.ticket_grpc")


class TicketService(ticket_pb2_grpc.TicketServiceServicer):
    def IssueTicket(self, request: ticket_pb2.IssueTicketRequest, context):
        # The real service has its own storage; here we just issue a UUID.
        participants = list(request.participants)
        ticket_uuid = uuid4()
        log.info(
            "IssueTicket: event=%s participants=%s -> %s",
            request.event_id,
            participants,
            ticket_uuid,
        )
        return ticket_pb2.IssueTicketResponse(uuid=str(ticket_uuid), status="issued")


def serve() -> None:
    server = grpc.server(futures.ThreadPoolExecutor(max_workers=10))
    ticket_pb2_grpc.add_TicketServiceServicer_to_server(TicketService(), server)
    port = settings.grpc_target.rsplit(":", 1)[-1] or "50051"
    server.add_insecure_port(f"[::]:{port}")
    server.start()
    log.info("Ticket gRPC service listening on %s", settings.grpc_target)
    server.wait_for_termination()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    serve()
