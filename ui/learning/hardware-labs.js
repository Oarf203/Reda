// Inputs use the units printed beside each control. All values describe teaching examples.
const hardwareLabs=(()=>{
  const slider=(label,unit,min,max,step,value)=>({label,unit,min,max,step,value});
  const choice=(label,options)=>({label,options,value:0,min:0,max:options.length-1,step:1});
  const fixed=(value,places=2)=>Number(value.toFixed(places)).toString();
  const metric=(label,value,unit='',places=2)=>[label,typeof value==='number'?fixed(value,places):value,unit];
  const voltage=(label,value)=>metric(label,value,'V',3);
  const labs={
    led:{
      controls:[slider('电源','V',1.5,5.5,.1,3.3),slider('正向压降','V',1.5,3.6,.1,2),slider('串联电阻','Ω',100,2200,10,330)],
      formula:'I ≈ max(0, V电源 − VF) / R　·　PR = I²R',
      run([supply,vf,r]){
        const drop=Math.max(0,supply-vf),ma=1000*drop/r,loss=ma*drop;
        return {values:{ma,loss,drop},metrics:[metric('LED 电流',ma,'mA',3),voltage('电阻压降',drop),metric('电阻耗散',loss,'mW',3)],
          note:drop?'按恒定正向压降估算，未检查 LED、驱动脚或电阻的额定值。':'供电未超过设定的正向压降。简化模型把电流按零处理，实际 LED 没有突变的导通门限。'};
      }
    },
    divider:{
      controls:[slider('电源','V',1,5.5,.1,3.3),slider('上臂 R1','kΩ',1,100,1,10),slider('下臂 R2','kΩ',1,100,1,10),
        choice('负载 RL',['不接','10 kΩ','100 kΩ'])],
      formula:'Vout = Vin × R下 / (R1 + R下)　·　接入负载时 R下 = R2 ∥ RL',
      run([vin,r1,r2,mode]){
        const rl=[null,10,100][mode],lower=rl?r2*rl/(r2+rl):r2;
        const open=vin*r2/(r1+r2),out=vin*lower/(r1+lower);
        return {values:{open,out,lower},metrics:[voltage('空载电压',open),metric('下臂等效',lower,'kΩ'),voltage('当前输出',out)],
          note:rl?'负载与下臂并联，输出下降 '+fixed(open-out,3)+' V。这里把负载简化成电阻。':'此时没有负载分走电流。试着接入右侧的负载，观察等效阻值。'};
      }
    },
    rc:{
      controls:[slider('电阻 R','kΩ',1,50,1,10),slider('电容 C','nF',10,500,10,100),slider('观察时刻','ms',0,25,.1,1)],
      formula:'τ = RC　·　fc = 1 / (2πRC)　·　V(t) = 3.3 × (1 − e⁻ᵗ⁄τ)',
      run([r,c,t]){
        const tau=r*c/1000,hz=1000/(2*Math.PI*tau),out=-3.3*Math.expm1(-t/tau);
        return {values:{tau,hz,out},metrics:[metric('时间常数',tau,'ms'),metric('截止频率',hz,'Hz'),voltage('电容电压',out)],
          note:'假设电容从 0 V 开始充电，输入阶跃为 3.3 V，输出空载。当前约为终值的 '+fixed(out*100/3.3,1)+'%。'};
      }
    },
    budget:{
      controls:[slider('工作电流','mA',10,500,10,100),slider('休眠电流','mA',0,5,.1,1),slider('工作占比','%',1,99,1,10)],
      formula:'I平均 = I工作 × D + I休眠 × (1 − D)',
      run([on,off,duty]){
        const avg=(on*duty+off*(100-duty))/100;
        return {values:{avg},metrics:[metric('平均电流',avg,'mA',3),metric('工作电流',on,'mA'),metric('工作占比',duty,'%')],
          note:'仅考虑两种稳定状态。启动冲击、转换损耗和额外负载需要单独估算。'};
      }
    },
    levels:{
      controls:[slider('发送 VOH 下限','V',1,5,.1,2.4),slider('接收 VIH 下限','V',1,5,.1,2),slider('发送 VOL 上限','V',0,1,.1,.4),slider('接收 VIL 上限','V',0,1,.1,.8)],
      formula:'高电平余量 = VOH(min) − VIH(min)　·　低电平余量 = VIL(max) − VOL(max)',
      run([oh,ih,ol,il]){
        const high=oh-ih,low=il-ol;
        const min=Math.min(high,low);
        return {values:{high,low},metrics:[voltage('高电平余量',high),voltage('低电平余量',low)],
          note:(min<0?'出现负余量，对应电平缺少保证。':min===0?'存在零余量，未留直流噪声裕度。':'两项都有正余量。')+'仅比较静态电平，仍要检查输入耐压与时序。'};
      }
    },
    ldo:{
      controls:[slider('输入','V',2.5,12,.1,5),slider('目标输出','V',1.8,5,.1,3.3),slider('负载电流','mA',10,500,10,100),slider('所需压差','V',.1,1,.1,.2)],
      formula:'可用压差 = Vin − Vout　·　稳压时 P损耗 ≈ (Vin − Vout) × Iout',
      run([vi,vo,ma,req]){
        // Work in tenths so equality at a slider step cannot flip due to floating-point subtraction.
        const drop=Math.round(10*(vi-vo))/10,room=Math.round(10*(drop-req))/10;
        const loss=room<0?null:ma*drop;
        return {values:{drop,room,loss},metrics:[voltage('可用压差',drop),voltage('额外余量',room),loss===null?metric('目标工况损耗','无法估算'):metric('估算损耗',loss,'mW')],
          note:room<0?'可用压差不足，不能按目标输出估算稳压损耗。':(room===0?'刚好达到示例要求，额外余量为零。':'')+'假设维持稳压并忽略静态电流。热设计还需环境温度、封装和散热条件。'};
      }
    },
    dfm:{
      controls:[slider('实测间距','mm',.05,.4,.01,.18),slider('示例最小值','mm',.05,.4,.01,.15)],
      formula:'几何余量 = 实测间距 − 要求下限',
      run([gap,limit]){
        const room=Math.round((gap-limit)*100)/100;
        return {values:{room},metrics:[metric('间距',gap,'mm'),metric('余量',room,'mm'),metric('单项比较',room>0?'有余量':room===0?'刚好相等':'小于要求')],
          note:'只对照教学示例的一个截面。两侧铜皮的距离按边缘计算，实际要求以目标工艺为准。'};
      }
    },
    pinout:{
      controls:[choice('观察方向',['顶视图','底视图'])],
      run([bottom]){
        return {values:{bottom},note:bottom?'绕竖直轴翻转后，一脚在画面右上方，编号随引脚一起翻转。':'示例封装的一脚位于左上方，缺口朝上。真实封装请以对应型号的引脚图为准。'};
      }
    },
    bypass:{
      controls:[slider('电容与芯片的图示间距','格',1,8,1,2)],
      run([gap]){
        return {values:{gap},note:'两条路径之间的距离固定。间距增加时，阴影所示的回路面积也增加。示意图没有计算实际电感或噪声。'};
      }
    },
    return:{
      controls:[choice('参考平面',['完整平面','平面开槽'])],
      run([split]){
        return {values:{split},note:split?'示意的回流沿开槽边缘绕行。重新选择信号路径时，可以先寻找有连续参考平面的区域。':'实线代表信号，虚线代表邻层上的一条示意回流路径。为了便于观察，两条线略微错开。'};
      }
    }
  };
  function calculate(id,inputs){
    const spec=Object.hasOwn(labs,id)&&labs[id];
    if(!spec||!Array.isArray(inputs)||inputs.length!==spec.controls.length)return null;
    if(spec.controls.some(({min,max,step},i)=>{
      const v=inputs[i];
      if(!Number.isFinite(v)||v<min||v>max)return true;
      const ticks=(v-min)/step;
      return Math.abs(ticks-Math.round(ticks))>1e-6;
    }))return null;
    return spec.run(inputs);
  }
  return {labs,calculate,defaults:id=>labs[id].controls.map(c=>c.value)};
})();
