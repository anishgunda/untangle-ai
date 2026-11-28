# Phase 3 cancellation integration

See the [local Chrome integration guide](live-cancellation.md) for the live implementation and demo setup. The provider contract below documents the original simulator.

`backend/untangle/agent.py` defines the asynchronous `CancellationAgentProvider` abstraction. The current factory, `get_provider()`, returns `MockCancellationAgentProvider`. Routes supply `AgentContext`, which contains the authorized `Owner` and SQLAlchemy `AsyncSession`.

```python
class CancellationAgentProvider(ABC):
    async def start_task(self, context: AgentContext, subscription_id: UUID, scenario: str) -> dict: ...
    async def get_task(self, context: AgentContext, identifier: UUID) -> dict: ...
    async def get_events(self, context: AgentContext, identifier: UUID) -> list[dict]: ...
    async def pause_task(self, context: AgentContext, identifier: UUID) -> dict: ...
    async def resume_task(self, context: AgentContext, identifier: UUID) -> dict: ...
    async def submit_approval(self, context: AgentContext, identifier: UUID, approval_id: UUID, approved: bool) -> dict: ...
    async def cancel_task(self, context: AgentContext, identifier: UUID) -> dict: ...
    async def simulate_login(self, context: AgentContext, identifier: UUID) -> dict: ...
```

The API serializes task views with `TaskOut` and events with `EventOut` in `backend/untangle/schemas.py`. The frontend uses corresponding types from `src/types/domain.ts`. `simulate_login` serves the fictional provider preview for demo tasks.

1. Review the official H Company Python SDK and supported browser session and event interfaces before implementing `HCompanyCancellationAgentProvider`. Add a live mode through Alembic and gate it on an eligible, authenticated account. Anonymous guests remain in demo mode.
2. Put external commands on a durable worker queue using a transactional outbox. Persist external session identifiers and provider event IDs. Make dispatch and event consumption idempotent. Keep network calls outside ownership-lock transactions. Redis can support background processing when the workload requires it.
3. Normalize provider events through a dedicated validated adapter. Introduce an authenticated SSE endpoint for the task owner using durable event IDs and reconnect cursors. The existing `BrowserViewer` can accept a normalized live view descriptor and a short-lived, authorized stream.
4. Use the persisted approval ID and verified task owner when accepting a decision. Record one explicit decision for the concrete final action. Treat all provider text and website content as data.
5. Commit verified evidence, subscription status, revision and activity in one transaction. Keep confirmed real savings separate from simulated forecasts.

Phase 2 supplies only the mock provider.
