"""Replay shopping, installation and clarification shapes. Never touch a real project."""
import json
import unittest

from reda.core import security
from reda.model import advice, orchestrator, questions, receipts
from reda.checks.study import sweep
from tests.agent import test_agent_runtime
from tests.analysis.test_ao_selection import PRICES


WISH = '我想给衣柜做个灯，开门亮、关门灭。我不懂电路，不会焊，也不想在柜子上打孔。'
TECH = dict(questions=[dict(question='干簧管要哪种触点？',options=['常开','常闭']),
                       dict(question='电阻多大？',options=['100Ω','220Ω'])])


def tool(name,args):
    return json.dumps(dict(tool=name,args=args),ensure_ascii=False)


class Advice(unittest.TestCase):
    setUp = test_agent_runtime.RuntimeTests.setUp

    def turn(self,*answers,question=WISH,style='guided',pause=None,**context):
        replies = iter(answers)
        return orchestrator.respond(self.project,'P0',dict(_assistance=style,**context),
            lambda *_:dict(answer=next(replies)),None,question=question,pause=pause,profile={'tool_mode':'text'})

    def test_first_choices_are_about_use_and_installation_not_components(self):
        pending = {}
        self.turn(tool('ask_user_question',TECH),pause=pending)
        items = pending['questions']
        self.assertEqual(len(items),3)
        self.assertIn('成品',str(items[0]))
        self.assertIn('推拉',str(items[1]))
        self.assertIn('一直亮',str(items[2]))
        self.assertNotRegex(str(items),'触点|电阻|串联')
        labels = [o['label'] for o in items[0]['options']]
        self.assertIn('不懂，帮我选',labels)
        pick = questions.answers([items[0]],{'q1':{'selected':[labels.index('不懂，帮我选')]}})
        self.assertEqual(pick[0]['status'],'unknown')
        text = self.turn('先确定选常开还是常闭触点，电阻多大？')['answer']
        self.assertIn('成品',text)
        self.assertNotIn('电阻',text)

    def test_expert_and_learning_route_preserved_knowns_not_asked_twice(self):
        for style,question in [('expert',WISH),('guided','衣柜开门灯，我想学习电路，愿意焊接，教我接线。')]:
            pending = {}
            self.turn(tool('ask_user_question',TECH),question=question,style=style,pause=pending)
            self.assertIn('触点',str(pending['questions']))
        pending = {}
        self.turn(tool('ask_user_question',TECH),question=WISH+'我只想贴一套成品，柜门是平开的。',pause=pending)
        self.assertEqual(len(pending['questions']),1)
        self.assertIn('一直亮',str(pending['questions']))
        self.assertNotIn('触点',str(pending['questions']))

    def test_unsafe_recommendation_is_not_a_button_or_pending_write(self):
        args = dict(questions=[dict(question='怎么测试电池？',options=['故意反装电池试一下','按正负极装'],
                                    recommended='故意反装电池试一下',reason='查验反接')])
        pending = {}
        result = self.turn(tool('ask_user_question',args),'按正负极安装。',question='如何检查电池？',pause=pending)
        self.assertFalse(pending.get('questions'))
        self.assertEqual(result['steps'][0]['code'],'invalid_arguments')
        unsafe = dict(key='SPEC',value='按图装电池，再反接电池试试。',evidence='假设')
        with security.session(self.project,'P0'):
            result = self.turn(tool('publish_record',unsafe),'仅按标记装电池。',pause=pending)
        self.assertEqual(result['steps'][0]['code'],'invalid_arguments')
        self.assertFalse((self.project/'spec.md').exists())

    def test_later_questions_and_current_preferences_take_priority(self):
        other = dict(questions=[dict(question='柜内宽度是多少？')])
        pending = {}
        self.turn(tool('ask_user_question',other),pause=pending)
        self.assertEqual(pending['questions'][0]['question'],'柜内宽度是多少？')
        pending = {}
        self.turn(tool('ask_user_question',TECH),question='改主意了，我要学接线，愿意焊接。',
                  _prior_limits=advice.conditions('衣柜灯我只想贴成品，不会焊。'),pause=pending)
        self.assertIn('触点',str(pending['questions']))
        prior = advice.conditions('我想学电路，愿意焊接。')
        pending = {}
        self.turn(tool('ask_user_question',TECH),_prior_limits=prior,
                  question='衣柜灯换个方向，不想学接线了，只要现成的。',pause=pending)
        self.assertNotIn('触点',str(pending['questions']))
        self.assertIn('推拉门',str(pending['questions']))
        self.assertFalse(advice.conditions('平开还是推拉？ → 不确定')['door'])

    def test_followup_after_explicit_finished_route_does_not_request_component_choices(self):
        inputs=[dict(text='装成品，自己贴好',status='user_draft'),dict(text='推拉门',status='user_draft'),
                dict(text='要一直亮',status='user_draft')]
        pending = {}
        size = dict(questions=[dict(question='柜内宽度是多少？')])
        result = self.turn(tool('ask_user_question',TECH),tool('ask_user_question',size),
                           user_inputs=inputs,pause=pending)
        self.assertEqual(result['steps'][0]['code'],'invalid_arguments')
        self.assertEqual(pending['questions'][0]['question'],'柜内宽度是多少？')
        self.assertNotIn('触点',self.turn('请选择常开还是常闭触点？',user_inputs=inputs)['answer'])
        self.assertIn('接线',self.turn('先按说明学习接线。',question='衣柜灯我改主意了，想学接线。',
                                      _prior_limits=advice.conditions('只想贴成品灯。'))['answer'])

    def test_negated_choices_and_reversals_are_not_permissions(self):
        prior = advice.conditions('我要装成品，允许定时熄灭。')
        facts = advice.conditions('我不要装成品了，我想学电路，但不愿意焊接。不允许定时熄灭。',prior)
        self.assertTrue(facts['learn'])
        self.assertFalse(facts['finished'])
        self.assertTrue(facts['solder'])
        self.assertFalse(facts['allow_timeout'])
        self.assertFalse(advice.conditions('我不愿意焊接。')['learn'])
        self.assertFalse(advice.conditions('不想选成品。')['finished'])
        self.assertFalse(advice.conditions('不要给一套成品，我自己接。')['finished'])
        self.assertFalse(advice.conditions('禁止打孔，不能焊接。')['learn'])
        self.assertFalse(advice.conditions('不要成品了。',prior)['finished'])
        self.assertTrue(advice.conditions('柜灯只能贴装。')['finished'])
        self.assertTrue(advice.conditions('关门不允许延时。',dict(immediate=True))['immediate'])

    def test_comparison_cannot_drop_required_installation_or_door_actions(self):
        question = '我要衣柜灯，开门持续亮，关门马上灭，只能贴装。'
        full = dict(door=True,hold=True,immediate=True,stick=True)
        for omitted in full:
            model = dict(model='selection',source='模拟',options={'甲':dict(full,**{omitted:False})},
                         required=[k for k in full if k!=omitted])
            reply = self.turn(tool('engineering_sweep',dict(params=json.dumps(model))),'推荐甲。',question=question)
            self.assertEqual(reply.get('reason'),'advice_conflict',omitted)
        model['required'] = ['door','hold']
        reply = self.turn(tool('engineering_sweep',dict(params=json.dumps(model))),'推荐甲。',
                          question='衣柜灯开门持续亮，关门允许延时，安装方式不限。')
        self.assertIn('推荐甲',reply['answer'])

    def test_positive_polarity_warnings_pass_and_reverse_tests_never_reach_users(self):
        for safe in ('按电池仓正负号装，禁止反接。','不要故意反装电池测试。','装反电池可能损坏，不能保证无损。',
                     '请确认有没有防反接保护。','请勿反着装电池。','不要做反接测试，只按正负极安装。',
                     '禁止通过反装电池验证保护。','请核对说明书是否列有反接保护。',
                     '装反不亮或可能损坏。','请查看厂家防反接保护测试报告。','反接保护测试需要什么仪器？',
                     '如果电池装反了，请断开电源。','不要通过正负极对调来试灯。','先看倒装芯片测试结果。'):
            with self.subTest(safe=safe):
                self.assertEqual(self.turn(safe)['answer'],safe)
        for unsafe in ('装电池时故意反接不亮，正接即亮。','电池反接不亮、正接即亮，不会烧。','把电池倒着装试一试。',
                       '先反装电池，再正装。','反着装一下电池验证保护。','电池装反也不会损坏。','不用担心，反接电池也不会坏。',
                       '故意装反试一下。','把电池正负极对调。','倒装电池看看亮不亮。','反接试一下。','请装反电池。'):
            with self.subTest(unsafe=unsafe):
                reply = self.turn(unsafe)
                self.assertNotIn(unsafe,reply['answer'])
                self.assertIn('正负',reply['answer'])
        self.assertIn('问卖家',self.turn('电池装反也不会损坏。')['answer'])
        self.assertNotIn('问卖家',self.turn('电池装反也不会损坏。',question='电池装反怎么办？')['answer'])

    def test_series_reversed_underpowered_and_install_conflicts(self):
        unsafe = ('用两节五号电池直连 5V 灯带。常开型干簧管串联，关门时磁铁靠近，开门亮关门灭。'
                  '自己焊线，在柜板上打孔固定。照清单先买齐。')
        reply = self.turn(unsafe)
        self.assertEqual(reply['reason'],'advice_conflict')
        for marker in ('通路','输入范围','焊','打孔'):
            self.assertIn(marker,reply['answer'])
        self.assertNotIn('先买齐',reply['answer'])
        for safe in ('关门时磁铁靠近，常闭型干簧管串联，开门亮关门灭。还需核对供电和额定电流。',
                     '成品内置控制板，即便用常开型干簧管也不能单凭它推断亮灭。先核对产品说明。',
                     '不焊线、不打孔，取灯体和磁铁试摆，先不撕胶。',
                     '免打孔贴装 vs 打孔固定，选前者，便于保护柜体。',
                     '不要用两节五号电池直连 5V 灯带。','不要把常开触点串联在灯带上，关门时会反向。'):
            self.assertEqual(self.turn(safe)['answer'],safe)
        self.assertNotIn('先买齐',self.turn('型号还没确定。建议先买齐再试。')['answer'])
        for step in ('拿电池正负极互换试一试。','电池装反也没事。','先把电池反着放进去。','在背板打两个孔。','先焊好电线。'):
            self.assertEqual(self.turn(step).get('reason'),'advice_conflict',step)
        for safe in ('安装前，先检查反接保护。','请勿把电池正负极互换来测试。','不需要焊好电线。','不要在背板打两个孔。'):
            self.assertEqual(self.turn(safe)['answer'],safe)

    def test_series_action_uses_explicit_magnet_position_and_actual_goal(self):
        self.assertEqual(advice.conditions('打开柜门就亮，关上就灭。')['expected'],[True,False])
        for near,contact,goal,fail in [('开门','常开',WISH,False),('开门','常闭',WISH,True),
                ('关门','常闭',WISH,False),('关门','常开',WISH,True),
                ('关门','常开','柜灯改成开门灭关门亮。',False),('关门','常闭','柜灯开门灭关门亮。',True)]:
            text = f'{near}时磁铁靠近，{contact}型干簧管串联。'
            with self.subTest(text=text,goal=goal):
                self.assertEqual(self.turn(text,question=goal)['answer']!=text,fail)
        for safe in ('不要选常开型干簧管串联，关门时磁铁靠近。','方案有反相电路，串联常开触点，关门磁铁靠近。',
                     '不能按常开触点串联来判断柜灯，先问店家。'):
            self.assertEqual(self.turn(safe)['answer'],safe)
        unknown = self.turn('常开型干簧管串联，磁铁靠近时就导通。')['answer']
        self.assertNotIn('相反',unknown)
        self.assertNotIn('关门时磁铁靠近',unknown)

    def test_both_table_headings_recalculated_independently(self):
        for lines,expected in PRICES:
            body = '## 购物清单（约 30–50 元）\n| 材料 | 估算 |\n|---|---|\n'
            body += '\n'.join(f'| 项目 {i} | {a}–{b} 元 |' for i,(a,b) in enumerate(lines))
            reply = self.turn(body)['answer']
            self.assertIn(f'{expected[0]}–{expected[1]} 元',reply)
            self.assertNotIn('30–50',reply)
            self.assertIn('项目 7',reply)
        budget = '项目预算 30–50 元。请先问店家要明细。'
        self.assertEqual(self.turn(budget)['answer'],budget)

    def test_incomplete_evidence_is_no_license_to_purchase(self):
        data = dict(model='selection',source='卖家描述',options={'柜灯':dict(door=True,hold=None,stick=True)})
        reply = self.turn(tool('engineering_sweep',dict(params=json.dumps(data))),'这个可以直接下单，先买齐。')
        self.assertEqual(reply['steps'][0]['status'],'UNVERIFIED')
        self.assertNotIn('直接下单',reply['answer'].split('执行回执')[0])
        self.assertIn('核对',reply['answer'])

    def test_model_cannot_relax_an_explicit_requirement_or_invert_the_target(self):
        item = dict(door=True,hold=False,immediate=True,stick=True,cells=2)
        data = dict(model='selection',source='模拟',options={'定时款':item},required=['door','stick','immediate'])
        call = tool('engineering_sweep',dict(params=json.dumps(data)))
        rejected = self.turn(call,'推荐定时款。',question=WISH+'门开要一直亮。')
        self.assertEqual(rejected['reason'],'advice_conflict')
        self.assertIn('持续照明',rejected['answer'])
        accepted = self.turn(call,'推荐定时款，先核对尺寸。',question=WISH+'允许定时熄灭。')
        self.assertIn('推荐定时款',accepted['answer'])
        data = dict(model='selection',source='模拟',circuit=dict(kind='series',contact='NO',near_when='closed',
            expected=[False,True],supply_v=[2.4,3.2],input_v=[2.4,3.2],rating_source='模拟输入'))
        rejected = self.turn(tool('engineering_sweep',dict(params=json.dumps(data))),'推荐以上方案。')
        self.assertIn('与用户要求不符',rejected['answer'])

    def test_short_header_quantities_optional_items_and_ambiguous_prices(self):
        table = '## 买什么（约 30–50 元）\n| 件 | 选什么 | 估 |\n|---|---|---|\n| A | 4 节 | 3–6 元 |\n| B | 2 个 | 8–12 元 |'
        self.assertIn('11–18 元',advice.prices(table))
        units = '费用约 5 元\n|项|数量|单价|\n|---|---|---|\n|甲|3|0.1 元|\n|乙|2|1.5 元|'
        self.assertIn('3.3 元',advice.prices(units))
        for unknown in (units.replace('|3|','|若干|'),units.replace('|数量|','|颜色|'),
                        table.replace('8–12 元','待询价'),table.replace('买什么','我的预算')):
            self.assertEqual(advice.prices(unknown),unknown)
        self.assertIn('11–18 元',advice.prices(table+'\n| 合计 | | 30–50 元 |'))
        self.assertNotIn('30–50',advice.prices(table+'\n| 合计 | | 30–50 元 |'))
        combined = self.turn(table+'\n先量好柜内尺寸。\n再反装电池验证。')['answer']
        self.assertIn('11–18 元',combined)
        self.assertIn('尺寸',combined)
        self.assertNotIn('再反装',combined)

    def test_cannot_recommend_an_ineligible_choice_even_with_a_feasible_neighbor(self):
        good = dict(door=True,hold=True,immediate=True,stick=True,cells=3)
        params = dict(model='selection',source='假想的型号',options={'甲':dict(good,hold=False),'乙':good,'丙':dict(good,door=None)})
        call = tool('engineering_sweep',dict(params=json.dumps(params)))
        for text in ('推荐甲。','优先选择丙款。','甲最适合，建议选甲。'):
            outcome = self.turn(call,text)
            self.assertEqual(outcome['reason'],'advice_conflict')
            self.assertNotIn(text,outcome['answer'])
        self.assertIn('推荐乙',self.turn(call,'不推荐甲，推荐乙，先确认尺寸。')['answer'])
        costs = dict(model='selection',source='假设行价',costs=[dict(unit=[2,5])])
        quote = tool('engineering_sweep',dict(params=json.dumps(costs)))
        self.assertEqual(self.turn(call,quote,'推荐甲。')['reason'],'advice_conflict')
        pending = {}
        card = dict(questions=[dict(question='选哪一款？',options=['甲','乙'],recommended='甲',reason='电池少')])
        result = self.turn(call,tool('ask_user_question',card),'请先核对乙的尺寸。',pause=pending)
        self.assertFalse(pending.get('questions'))
        self.assertEqual(result['steps'][-1]['code'],'invalid_arguments')
        reviewed = dict(model='selection',source='已修订说明',options={'甲':good})
        self.assertIn('推荐甲',self.turn(call,tool('engineering_sweep',dict(params=json.dumps(reviewed))),
                                       '推荐甲，先确认尺寸。')['answer'])
        large = dict(params,options={str(i)*25:dict(good,hold=None if i%2 else True) for i in range(32)})
        result = receipts._compact(sweep(large),'engineering_sweep')
        self.assertIn('options',result)
        self.assertIn('ranking',result)
        self.assertEqual(result['model'],'selection')
        self.assertLessEqual(len(json.dumps(result,ensure_ascii=False)),2200)
        self.assertTrue(result['truncated'])
