"""Typed tool failure results and permitted recovery hints."""


HINTS = {
    'invalid_arguments':'按工具声明修正参数，不要重复原请求。',
    'unknown_board':'先列出板文件，再用返回的相对路径指定 board_file。',
    'missing_input':'请先补齐工序输入，再重新检查。',
    'approval_required':'请在安全中心核对操作，批准后选择继续；没有续跑入口时请先核对回执。',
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
