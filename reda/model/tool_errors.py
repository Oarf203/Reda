"""Recovery decisions use local exception types, never model or file text."""
import errno

from reda.core import security
from reda.core.locks import Busy
from reda.model import tool_registry
from reda.ops.edit_journal import PendingEdit
from reda.ops.workspace import SnapshotChanged, UnknownBoard


HINTS = {
    'invalid_arguments':'按工具声明修正参数，不要重复原请求。',
    'unknown_board':'先列出板文件，再用返回的相对路径指定 board_file。',
    'missing_input':'请先补齐工序输入，再重新检查。',
    'approval_required':'请在安全中心核对操作并审批，批准后重新发起。',
    'access_denied':'请检查工序权限和插件设置，不要改用其他工具绕过限制。',
    'transient_read':'读取暂时失败。请检查文件占用情况，稍后重新查询。',
    'busy':'工程正被占用，请等待当前操作结束。',
    'snapshot_changed':'请重新查询，勿沿用本轮结论。',
    'reconcile_pending':'请在工程与时间线中核对副本和备份，确认前禁止重发。',
    'write_failed':'写入未确认。请先核对操作记录与目标文件，不要自动重发。',
    'dispatch_failed':'请查看目标工序回执，核实执行状态后再派工。',
    'unverified':'请补充有效证据后重新核验，不得视为通过。',
    'tool_failed':'请核对工具输入和工程状态。',
}
STOP = {'approval_required','reconcile_pending','write_failed','snapshot_changed','dispatch_failed'}


class Failure(dict):
    """Only locally classified failures may influence retry and stop decisions."""
    def __init__(self,code,message,**details):
        super().__init__(error=message[:500],code=code,hint=HINTS[code],**details)


def classify(name,exc):
    if isinstance(exc,PendingEdit):
        return Failure('reconcile_pending','副本操作待核对',operation_id=exc.operation_id)
    if isinstance(exc,SnapshotChanged):
        return Failure('snapshot_changed',str(exc))
    if isinstance(exc,security.ApprovalRequired):
        return Failure('approval_required',str(exc))
    if isinstance(exc,security.AccessDenied):
        return Failure('access_denied',str(exc))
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
    if security.classify(name) in ('copy','note','project','check','dispatch','share'):
        message = str(exc) if isinstance(exc,ValueError) and name!='move_candidate' else '操作未能确认完成'
        return Failure('write_failed',message)
    if isinstance(exc,FileNotFoundError):
        return Failure('missing_input','找不到所需输入文件')
    if isinstance(exc,PermissionError):
        return Failure('access_denied','文件访问被拒绝')
    return Failure('tool_failed',str(exc) if isinstance(exc,ValueError) else '本地工具读取失败')
