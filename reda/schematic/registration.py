"""Read the desktop check state and validate a bound request under the stage writer lock."""
def describe(directory,state,*,proof=None):
    """Describe a possible next check, without entering the editor or writing a stage."""
    from reda.core import security
    from reda.core.preferences import preferences
    from reda.schematic import draft, workflow
    revision = state['current_revision']
    if state['status']=='skipped' or security.denied_actions(directory,'P4',{'read'},include_approval=True):
        return dict(state='disabled')
    if (state['status']=='passed' and state.get('native_revision')==revision
            and state.get('scope')=='engineering_schematic'):
        return dict(state='registered',revision=revision)
    if ('check_netlist' in preferences(directory,'P4')['disabled']
            or security.denied_actions(directory,'P4',{'check'})):
        return dict(state='disabled')
    if state['status'] in ('running','checking'):
        return dict(state='checking')
    try:
        if proof is None:
            proof = workflow.inspect(directory)
        if (proof['level']=='L3' and proof['status']=='pass'
                and proof['artifacts'][workflow.POINTER]==revision):
            return dict(state='ready',revision=revision,**{k:proof[k] for k in ('pages','parts','nets','pins')})
    except draft.ERRORS:
        pass
    return dict(state='stale')


def require(project,stage,tool,expected_native_revision):
    from reda.core import security
    from reda.schematic import workflow, draft
    from reda.pipeline.progress import reviewed_states
    if (stage!='P4' or tool!='check_netlist' or not expected_native_revision
            or security.denied_actions(project,stage,{'read'},include_approval=True)):
        raise ValueError('请在原理图工序核对当前版本和读取权限')
    current = reviewed_states(project,through=stage)[-1]
    if current['status'] in ('skipped','running','checking'):
        raise ValueError('工序已停用或正在检查')
    if current['status']=='passed' and current.get('native_revision')==expected_native_revision:
        raise ValueError('同版网表已登记，请刷新工序')
    try:
        proof = workflow.inspect(project)
        if (proof['artifacts'][workflow.POINTER]!=expected_native_revision
                or proof['level']!='L3' or proof['status']!='pass'):
            raise ValueError('需要当前版本的原生图')
    except draft.ERRORS as exc:
        raise ValueError('原理图或上游版本已变化，请刷新后再核对网表') from exc
