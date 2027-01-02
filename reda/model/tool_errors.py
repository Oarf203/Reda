"""Recovery decisions use local exception types, never model or file text."""
import errno
from .contract_errors import Failure, HINTS, STOP

from reda.core import security
from reda.core.expression import CalculationError
from reda.core.locks import Busy
from reda.model import tool_registry
from reda.pipeline.shared import RecordExists
from reda.ops.edit_journal import PendingEdit
from reda.ops.workspace import SnapshotChanged, UnknownBoard


def classify(name,exc):
    if isinstance(exc,PendingEdit):
        return Failure('reconcile_pending','副本操作待核对',operation_id=exc.operation_id)
    if isinstance(exc,SnapshotChanged):
        return Failure('snapshot_changed',str(exc))
    if isinstance(exc,security.ApprovalRequired):
        failure = Failure('approval_required',str(exc))
        # Not part of model-visible JSON. Only a local denial can pause a run.
        failure.approval_id = getattr(exc,'approval_id',None)
        return failure
    if isinstance(exc,security.AccessDenied):
        return Failure('access_denied',str(exc))
    if isinstance(exc,RecordExists):
        return Failure('record_exists',str(exc))
    if isinstance(exc,CalculationError) and name in ('python_calc','engineering_sweep'):
        return Failure(exc.code,str(exc))
    if isinstance(exc,tool_registry.InvalidArguments):
        return Failure('invalid_arguments',str(exc))
    if isinstance(exc,UnknownBoard):
        return Failure('unknown_board',str(exc))
    if isinstance(exc,Busy):
        return Failure('busy',str(exc))
    if name in tool_registry.TOOLS and tool_registry.TOOLS[name].retry_read:
        if isinstance(exc,TimeoutError) or (isinstance(exc,OSError) and (
                exc.errno in (errno.EAGAIN,errno.EBUSY) or getattr(exc,'winerror',None) in (32,33))):
            return Failure('transient_read','文件暂时不可读')
    if security.classify(name) in ('copy','note','project','check','dispatch','share','restore'):
        message = str(exc) if isinstance(exc,ValueError) and name!='move_candidate' else '操作未能确认完成'
        return Failure('write_failed',message)
    if isinstance(exc,FileNotFoundError):
        return Failure('missing_input','找不到所需输入文件')
    if isinstance(exc,PermissionError):
        return Failure('access_denied','文件访问被拒绝')
    return Failure('tool_failed',str(exc) if isinstance(exc,ValueError) else '本地工具读取失败')
