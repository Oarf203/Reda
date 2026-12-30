// A local reader shared by the workbench and learn.html. No dashboard, model, EDA or filesystem calls.
const hardwareStudy=(()=>{
  const {topics,byId,recommend,find}=hardwareLessons;
  const progress=hardwareLessons.progress(()=>localStorage);
  const statusNames={done:'已完成',review:'待复习',open:'待练习'};
  let panel,reader;
  function node(parent,tag,text='',cls=''){
    const n=document.createElement(tag);
    if(cls)n.className=cls;
    n.textContent=text;parent.append(n);return n;
  }
  function button(parent,text,action,cls=''){
    const n=node(parent,'button',text,cls);
    n.type='button';n.onclick=action;return n;
  }
  function focus(n){n.tabIndex=-1;n.focus({preventScroll:true});}
  function mark(b,selected){b.setAttribute('aria-pressed',String(selected));}
  function headline(root){
    const line=node(root,'div','','study-brand');
    node(line,'h2','硬件学堂');
    const count=node(line,'small');
    const bar=node(root,'progress');
    bar.max=topics.length;bar.setAttribute('aria-label','完成课程');
    const warning=node(root,'small','','study-warning');
    return ()=>{
      const {done,saved}=progress.summary();
      count.textContent=done+' / '+topics.length+' 完成';
      bar.value=done;
      warning.textContent=saved?'':'进度暂存于本窗口，关闭后可能丢失。';
    };
  }
  function catalog(parent,select){
    const search=node(parent,'input','','study-search');
    search.type='search';search.maxLength=64;search.autocomplete='off';
    search.placeholder='搜课程，如 RC、DRC';
    search.setAttribute('aria-label','搜索硬件课程');
    const filters=node(parent,'div','','study-filters');
    filters.setAttribute('role','group');filters.setAttribute('aria-label','课程筛选');
    const list=node(parent,'div','','study-list');
    const empty=node(list,'p','没有匹配的课程');
    empty.setAttribute('role','status');
    let current,filter='all';
    const tabs=[['all','全部'],['lab','实验'],['review','待复习']].map(([key,name])=>{
      const control=button(filters,name,()=>{filter=key;refresh();list.scrollTop=0;});
      return {key,control};
    });
    let group;
    const groups=[],entries=[];
    for(const topic of topics){
      if(group?.name!==topic.group){
        group={name:topic.group,title:node(list,'h3',topic.group),ids:[]};
        groups.push(group);
      }
      group.ids.push(topic.id);
      const b=button(list,'',()=>select(topic,b,filter==='review'),'study-item');
      b.dataset.lesson=topic.id;
      const state=node(b,'span','','study-marker');
      state.setAttribute('aria-hidden','true');
      node(b,'span',topic.title);
      if(topic.lab)node(b,'small','实验');
      entries.push({b,topic,state});
    }
    function refresh(id=current,reveal=false){
      current=id;
      const summary=progress.summary();
      tabs.at(-1).control.textContent='待复习 '+summary.review.length;
      for(const tab of tabs)mark(tab.control,tab.key===filter);
      const visible=new Set(find(search.value).filter(t=>
        filter==='all'||(filter==='lab'?t.lab:progress.status(t.id)==='review')).map(t=>t.id));
      let selected;
      for(const {b,topic,state} of entries){
        const status=progress.status(topic.id);
        b.dataset.status=status;
        b.setAttribute('aria-label',topic.title+' · '+statusNames[status]+(topic.lab?' · 实验':''));
        if(topic.id===id){selected=b;b.setAttribute('aria-current','true');}
        else b.removeAttribute('aria-current');
        state.textContent=status==='done'?'✓':status==='review'?'!':'';
        b.hidden=!visible.has(topic.id);
      }
      for(const g of groups)g.title.hidden=!g.ids.some(key=>visible.has(key));
      empty.hidden=!!visible.size;
      if(!visible.size)empty.textContent=filter==='review'&&!summary.review.length?'目前没有错题。':'没有匹配的课程。';
      if(reveal&&selected&&!selected.hidden)selected.scrollIntoView({block:'nearest'});
    }
    search.oninput=()=>{refresh();list.scrollTop=0;};
    search.onkeydown=e=>{
      if(e.key==='Enter'&&!e.isComposing){
        e.preventDefault();entries.find(({b})=>!b.hidden)?.b.click();
      }
    };
    return refresh;
  }
  function suggested(scope){
    if(scope.part||(scope.stage&&scope.stage!=='project'))return recommend(scope.stage,scope.part);
    return progress.summary().last||topics[0];
  }
  function welcome(host){
    const card=node(host,'section','','study study-welcome');
    const text=node(card,'div');
    node(text,'small','硬件学堂 · 离线实验');
    node(text,'h2','从点亮一颗 LED 开始');
    node(text,'p','调节电源和电阻，观察电流变化。无需创建项目或配置模型。');
    const start=button(text,'试试 LED 限流',()=>open(start,{},'led'),'study-primary');
    const plot=node(card,'div','','study-figure');
    const input=hardwareLabs.defaults('led');
    drawHardwareFigure(plot,'led',input,hardwareLabs.calculate('led',input).values);
  }
  function showPanel(host,scope){
    if(!host)return;
    const key=JSON.stringify([scope.project,scope.stage,scope.label]);
    if(panel?.key===key&&panel.host===host){panel.refresh();return;}
    host.replaceChildren();host.classList.add('study');
    const update=headline(host),card=node(host,'div','','study-card');
    const origin=node(card,'small');
    const title=node(card,'h3');
    const idea=node(card,'p');
    const start=button(card,'',()=>open(start,scope,suggested(scope).id),'study-primary');
    const resume=button(host,'',()=>open(resume,scope,progress.summary().last?.id),'study-resume');
    const list=catalog(host,(topic,b,review)=>open(b,scope,topic.id,review));
    function refresh(){
      const t=suggested(scope),{last}=progress.summary();
      update();
      origin.textContent=scope.label?'当前工序 · '+scope.label:last?'继续学习':'从这里开始';
      title.textContent=t.title;
      idea.textContent=t.question;
      start.textContent=t.lab?'动手试一试  →':'打开本课  →';
      resume.hidden=!last||last.id===t.id;
      resume.textContent=resume.hidden?'':'继续学习 · '+last.title;
      list(t.id);
    }
    panel={key,host,refresh};refresh();
  }
  function lab(parent,topic){
    const id=topic.lab,spec=hardwareLabs.labs[id],input=hardwareLabs.defaults(id);
    const box=node(parent,'section','','study-lab');box.dataset.lab=id;
    const top=node(box,'div','','study-lab-top');
    node(top,'b','互动实验');
    node(top,'small','教学示例');
    const reset=button(top,'恢复示例',()=>{
      input.splice(0,input.length,...hardwareLabs.defaults(id));paint();
    },'study-plain');
    reset.title='恢复本实验的初始参数';
    const area=node(box,'div','','study-experiment');
    const plot=node(area,'div','','study-figure');
    if(id==='bypass'){
      // Invert the viewBox transform so drag and keyboard use the same eight positions at any zoom.
      function move(e){
        if(!plot.hasPointerCapture(e.pointerId))return;
        const matrix=plot.firstElementChild?.getScreenCTM();
        if(!matrix)return;
        const {x}=new DOMPoint(e.clientX,e.clientY).matrixTransform(matrix.inverse());
        const gap=Math.min(8,Math.max(1,Math.round((246-x)/27)+1));
        if(input[0]!==gap){input[0]=gap;paint();}
      }
      plot.onpointerdown=e=>{
        if(!e.isPrimary||e.button!==0)return;
        plot.setPointerCapture(e.pointerId);move(e);
      };
      plot.onpointermove=move;
    }
    const knobs=node(area,'div','','study-knobs');
    const controls=spec.controls.map((ctrl,i)=>{
      if(ctrl.options){
        const group=node(knobs,'div','','study-choice');
        node(group,'b',ctrl.label);
        group.setAttribute('role','group');group.setAttribute('aria-label',ctrl.label);
        const options=ctrl.options.map((name,value)=>button(group,name,()=>{input[i]=value;paint();}));
        return ()=>options.forEach((option,value)=>mark(option,value===input[i]));
      }
      const label=node(knobs,'label','','study-slider');
      node(label,'span',ctrl.label);
      const value=node(label,'b');
      const range=node(label,'input');
      Object.assign(range,{type:'range',min:ctrl.min,max:ctrl.max,step:ctrl.step});
      range.setAttribute('aria-label',ctrl.label+'（'+ctrl.unit+'）');
      range.oninput=()=>{input[i]=range.valueAsNumber;paint();};
      return ()=>{
        range.value=input[i];value.textContent=input[i]+' '+ctrl.unit;
        range.setAttribute('aria-valuetext',value.textContent);
      };
    });
    const result=node(box,'output','','study-metrics');
    result.setAttribute('aria-live','polite');result.setAttribute('aria-atomic','true');
    if(spec.formula)node(box,'div',spec.formula,'study-formula');
    const note=node(box,'p','','study-note');
    node(box,'p',topic.tryIt,'study-try');
    function paint(){
      const calculation=hardwareLabs.calculate(id,input);
      if(!calculation)return;
      controls.forEach(render=>render());
      drawHardwareFigure(plot,id,input,calculation.values);
      result.replaceChildren();
      for(const [name,value,unit] of calculation.metrics||[]){
        const cell=node(result,'span');
        node(cell,'small',name);node(cell,'b',value);
        if(unit)node(cell,'span',unit);
      }
      note.textContent=calculation.note;
    }
    paint();
  }
  function scenario(parent,topic){
    const box=node(parent,'section','','study-lab study-scenario');
    const top=node(box,'div','','study-lab-top');
    node(top,'b','对照案例');node(top,'small','教学示例');
    const tabs=node(box,'div','','study-choice');
    const buttons=topic.cases.map(([title],i)=>button(tabs,title,()=>pick(i)));
    const result=node(box,'div');result.setAttribute('aria-live','polite');
    const example=node(result,'p','','study-example');
    const why=node(result,'p');
    function pick(i){
      buttons.forEach((b,index)=>mark(b,index===i));
      example.textContent=topic.cases[i][1];why.textContent=topic.cases[i][2];
    }
    pick(0);
  }
  function sourceCard(parent,scope,close){
    const {part}=scope;
    if(!part)return;
    const box=node(parent,'section','','study-part');
    node(box,'b','工程快照 · '+part.ref);
    node(box,'p',[part.mpn,part.value,part.package].filter(Boolean).join(' · ')||'未标注型号、数值或封装');
    const more=node(box,'details');
    node(more,'summary','查看打开时的工程来源');
    node(more,'p',[scope.project,part.file,part.document].filter(Boolean).join(' / '));
    if(part.snapshot)node(more,'code','快照 '+part.snapshot);
    if(part.pins?.length)pinQuestion(box,part,close);
    node(box,'small','位号用于推荐课程。下方是独立示例，器件的实际用途请核对原理图。');
  }
  function pinQuestion(box,{ref,pins},close){
    const practice=node(box,'div','','study-board');
    const nets=pins.map(p=>p.net).sort();
    function show(i){
      practice.replaceChildren();
      const {pin,net,others,locate}=pins[i];
      const prompt=node(practice,'b','看图认网 · '+ref+'.'+pin+' 接在哪条网络？');
      node(practice,'small',' 本板练习不计入课程进度');
      const hint=node(practice,'details');
      node(hint,'summary','怎么看位号和网络？');
      node(hint,'p',ref+' 是器件位号，点号后的 '+pin+' 是焊盘编号。网络名把设计中应相连的端点归在一起。关闭学堂后，向下翻看器件详情可以逐脚对照。');
      const options=node(practice,'div','','study-board-options');
      const note=node(practice,'span');note.setAttribute('role','status');
      for(const name of nets){
        const pick=button(options,name,()=>{
          if(pick.disabled)return;
          const correct=name===net;
          note.textContent=correct?'答对了。打开时的 PCB 记录为 '+ref+'.'+pin+' → '+net+'。':
            '再试一次。'+name+' 接在 '+ref+'.'+pins.find(p=>p.net===name).pin+'。';
          pick.dataset.result=correct?'correct':'miss';
          if(!correct)return;
          if(others.length)node(note,'span',' 同网示例有 '+others.join('、')+'。实际连通情况还要查同版布线和检查报告。');
          for(const b of options.children)b.disabled=true;
          if(i+1<pins.length)button(options,'下一脚',()=>show(i+1),'study-plain');
          else button(options,'再练一次',()=>show(0),'study-plain');
          if(locate&&close)button(options,'回图核对',()=>{
            const row=locate();
            if(!row){
              note.textContent='当前图页或选区已变化，或正在同步。请关闭课程，重新核对图纸和器件。';
              return;
            }
            close();
            row.focus({preventScroll:true});
            row.scrollIntoView({block:'nearest',inline:'nearest'});
          },'study-plain').title='回到器件详情，查看 '+ref+'.'+pin;
          focus(note);
        });
      }
      if(box.isConnected&&practice.dataset.started)focus(prompt);
      practice.dataset.started='true';
    }
    show(0);
  }
  function mount(root,scope,start,review,close){
    root.classList.add('study','study-reader');
    const side=node(root,'div','','study-side');
    const count=headline(side);
    const main=node(root,'div','','study-main');
    const bar=node(main,'div','','study-bar');
    const context=node(bar,'span');
    function browse(show){
      root.classList.toggle('study-browse',show);
      menu.setAttribute('aria-expanded',String(show));
      if(show)side.querySelector('.study-search').focus();
    }
    const menu=button(bar,'目录',()=>browse(!root.classList.contains('study-browse')),'study-browse-toggle');
    menu.setAttribute('aria-label','切换课程目录');
    menu.setAttribute('aria-expanded','false');
    const learn=button(bar,'讲解',()=>page(false));
    const practice=button(bar,'练习',()=>page(true));
    if(close)button(bar,'关闭',close,'study-close').title='返回工作台 · Esc';
    const content=node(main,'div','','study-content');
    const body=node(content,'article','','study-body');
    const quiz=node(content,'section','','study-quiz');
    const list=catalog(side,(t,b,review)=>read(t,review));
    let position=0;
    let topic,lectureTitle,questionTitle;
    function update(){
      count();list(topic.id);
      practice.textContent='练习'+(progress.status(topic.id)==='done'?' ✓':' · '+topic.quiz.length);
    }
    function page(test){
      browse(false);
      if(!body.hidden)position=content.scrollTop;
      body.hidden=test;quiz.hidden=!test;
      mark(learn,!test);mark(practice,test);
      if(test&&!questionTitle)ask(progress.first(topic.id),progress.status(topic.id)==='done');
      content.scrollTop=test?0:position;
      focus(test?questionTitle:lectureTitle);
    }
    function ask(index,replay=false){
      quiz.replaceChildren();
      const [prompt,choices,correct,explain]=topic.quiz[index];
      node(quiz,'small',topic.title+'   /   第 '+(index+1)+' 题，共 '+topic.quiz.length+' 题','study-kicker');
      questionTitle=node(quiz,'h2',prompt);
      node(quiz,'p','选择一项，立即查看解析。','study-note');
      const group=node(quiz,'div','','study-options');
      const options=choices.map((choice,i)=>{
        const b=button(group,'',()=>answer(i),'study-answer');
        node(b,'b',String.fromCharCode(65+i));node(b,'span',choice);
        return b;
      });
      const feedback=node(quiz,'div','','study-feedback');
      feedback.setAttribute('role','status');
      const nav=node(quiz,'div','','study-quiz-next');
      function answer(i){
        if(options[i].disabled)return;
        const ok=progress.grade(topic.id,index,i)===1;
        options.forEach((b,j)=>{
          b.disabled=true;
          if(j===correct||j===i){
            b.dataset.result=j===correct?'correct':'miss';
            node(b,'small',j===correct?'正确答案':'你的选择');
          }
        });
        feedback.dataset.result=ok?'correct':'miss';
        node(feedback,'b',ok?'答对了':'再想一想，已加入待复习');
        node(feedback,'p',explain);
        const done=progress.status(topic.id)==='done';
        if(!ok)button(nav,'再试一次',()=>ask(index,replay),'study-primary');
        else if(done&&(!replay||index===topic.quiz.length-1)){
          node(nav,'b','本课练习已完成');
          const next=progress.summary().review[0]||topics.slice(topics.indexOf(topic)+1).find(t=>progress.status(t.id)!=='done')||
                     topics.find(t=>progress.status(t.id)!=='done');
          if(next)button(nav,(progress.status(next.id)==='review'?'复习 · ':'下一课 · ')+next.title,
            ()=>read(next,progress.status(next.id)==='review'),'study-primary');
          else node(nav,'b','全部课程已完成');
          button(nav,'重新练习',()=>ask(0,true),'study-plain');
        }else button(nav,'下一题',()=>ask(replay?index+1:progress.first(topic.id),replay),'study-primary');
        button(nav,'回看讲解',()=>page(false),'study-plain');
        update();focus(feedback);nav.scrollIntoView({block:'nearest'});
      }
      content.scrollTop=0;
      focus(questionTitle);
    }
    function read(next,test=false){
      if(!next)return;
      if(next===topic){if(test)questionTitle=null;page(test);return;}
      topic=next;questionTitle=null;position=0;
      progress.visit(topic.id);update();list(topic.id,true);
      root.dataset.topic=topic.id;
      context.textContent=[scope.label,topic.group].filter(Boolean).join('  /  ');
      context.title=context.textContent;
      body.replaceChildren();quiz.replaceChildren();
      body.hidden=true;quiz.hidden=true;
      node(body,'small',topic.title+'   /   离线学习','study-kicker');
      lectureTitle=node(body,'h2',topic.question);
      node(body,'p',topic.idea,'study-lead');
      const terms=node(body,'details','','study-terms');
      node(terms,'summary','术语速查 · '+topic.terms.map(([name])=>name).join('、'));
      const definitions=node(terms,'dl');
      for(const [name,definition] of topic.terms){
        node(definitions,'dt',name);
        node(definitions,'dd',definition);
      }
      sourceCard(body,scope,close);
      if(topic.lab)lab(body,topic);else scenario(body,topic);
      const task=node(body,'section','','study-task');
      node(task,'b','回到项目，查一查');
      node(task,'p',topic.task);
      const refs=node(body,'details','','study-refs');
      node(refs,'summary','知识依据与边界');
      node(refs,'p',topic.source);
      node(refs,'p','示例仅用于学习。答题和实验不会变更工程、签认或生产授权。进度保存在本机，跨项目共用。');
      button(body,'开始练习 · '+topic.quiz.length+' 题',()=>page(true),'study-primary');
      page(test);
    }
    read(start,review);
  }
  function open(anchor,scope={},id,review=false){
    if(reader?.open)return;
    const dialog=node(document.body,'dialog');
    reader=dialog;dialog.id='learning-dialog';
    dialog.setAttribute('aria-label','硬件学堂');
    const start=byId.get(id)||suggested(scope);
    function dispose(){
      if(!dialog.isConnected)return;
      document.removeEventListener('reda-selection',dismiss);
      dialog.onclose=null;dialog.remove();
      if(reader===dialog)reader=null;
      panel?.refresh();
      if(anchor?.isConnected&&anchor.getClientRects().length)anchor.focus({preventScroll:true});
      else if(panel?.host.isConnected&&!panel.host.hidden)panel.host.querySelector('.study-search')?.focus({preventScroll:true});
    }
    function dismiss(){dialog.close();dispose();}
    dialog.onclose=dispose;
    dialog.onkeydown=e=>{
      if(e.key!=='Escape'||e.isComposing||e.ctrlKey||e.altKey||e.metaKey||e.shiftKey||e.defaultPrevented)return;
      e.preventDefault();e.stopPropagation();
      if(!e.repeat)dismiss();
    };
    document.addEventListener('reda-selection',dismiss);
    dialog.showModal();
    mount(dialog,scope,start,review,dismiss);
  }
  return {showPanel,welcome,open,standalone:root=>mount(root,{},suggested({}),false)};
})();
if(document.getElementById('hardware-school'))hardwareStudy.standalone(document.getElementById('hardware-school'));
