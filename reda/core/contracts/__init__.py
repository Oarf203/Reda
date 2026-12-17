"""Application boundaries. Keep v1 payloads as ordinary dicts on the wire."""
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, TypedDict, NotRequired


@dataclass(frozen=True)
class ToolSpec:
    description: str
    fields: str = ''
    group: str = 'stage'
    batch: bool = False
    full_only: bool = False
    retry_read: bool = False
    action: str = 'unknown'
    handler: str = 'stage'
    stages: tuple[str, ...] = ()
    master: bool = False

    def supports(self, stage):
        return self.group in ('stage', 'shared', stage) or '*' in self.stages or stage in self.stages


@dataclass(frozen=True)
class ProjectContext:
    project: Path


@dataclass(frozen=True)
class AgentContext(ProjectContext):
    stage: str


@dataclass(frozen=True)
class ExecutionContext(AgentContext):
    readonly: bool
    deadline: float


class Evidence(TypedDict):
    snapshot: str
    files: dict[str, str]


class VerificationResult(TypedDict):
    status: Literal['PASS', 'FAIL', 'UNVERIFIED', 'BLOCKED']
    snapshot: str
    reason: NotRequired[str]


class ChangeSet(TypedDict):
    before: str
    after: str
    delta: dict


class ToolResult(TypedDict, total=False):
    status: str
    evidence_id: str
    reason: str
